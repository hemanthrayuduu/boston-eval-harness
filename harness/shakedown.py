"""The shakedown: run the plan in ``experiments/shakedown.toml``, score it, report on it.

    python -m harness.shakedown run experiments/shakedown.toml [--only NAME ...] [--limit N]
    python -m harness.shakedown score [RUN_DIR ...]
    python -m harness.shakedown show RUN_DIR [--claim ID]
    python -m harness.shakedown report [--out PATH]
    python -m harness.shakedown budget

Every run here is ``purpose = "shakedown"``: its numbers are harness diagnostics,
never results (spec §1). A run lands in ``runs/shakedown/<name>/<run_id[:16]>/``;
the response cache is shared across runs in ``runs/cache/responses.sqlite``, and
daily quota counts live in ``runs/quota/``. Paid runs (``experiments/shakedown-claude.toml``)
also share one dollar ledger, ``runs/budget/``, and stop before passing the cap in
``provider_limits.toml``.

``run`` exits 0 when every run is complete, 3 when a run stopped early (a quota
ran out or the provider looks down: run the same command again later), and 1
when claims were given up or left incomplete for another reason.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from claims.corpus import CORPUS_VERSION, load_corpus
from claims.split import claims_in, load_split
from env.claude import ClaudeModel
from env.limitations import LimitationDoc, load_limitations
from env.loop import ReactScaffold, SingleShotScaffold, Task
from env.models import OllamaModel, OpenAICompatibleModel
from env.tools import Environment, ToolSpec
from harness.budget import SpendLedger, SpendMeter
from harness.cache import CachedModel, ResponseCache
from harness.config import RunConfig, RunIdentity, canonical_json, sha256_of
from harness.ground_truth import load_ground_truth
from harness.quota import QuotaGate, load_limits
from harness.runlog import JsonlLog, duplicate_fetches, instrument
from harness.runner import RunOutcome, run
from harness.score import METRICS, SCORER_VERSION, GroundTruth, score, scores_to_jsonl, summarize
from harness.trace import read_trajectories

__all__ = ["PlannedRun", "load_plan", "ollama_digest", "report", "main"]

ROOT = Path("runs")
SCAFFOLDS = {"react": ReactScaffold, "single_shot": SingleShotScaffold}
_KEYS = frozenset({"name", "provider", "model", "model_digest", "context_window", "scaffold", "step_budget",
                   "claims", "take", "tools", "replicates", "cache", "concurrency", "max_seconds",
                   "max_attempts", "max_tokens", "effort"})


@dataclass(frozen=True)
class PlannedRun:
    name: str
    identity: RunIdentity
    claim_ids: tuple[str, ...]
    cache_mode: str
    concurrency: int
    max_seconds: float
    max_attempts: int

    @property
    def out_dir(self) -> Path:
        return ROOT / "shakedown" / self.name / self.identity.run_id[:16]


# -- the plan ------------------------------------------------------------------


def load_plan(
    path: str | Path,
    *,
    split: Mapping[str, Any],
    snapshot_sha256: str,
    git_sha: str,
    git_dirty: bool,
    digest_for: Callable[[str], str] | None = None,
    only: set[str] | None = None,
) -> list[PlannedRun]:
    plan = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    defaults = plan.get("defaults", {})
    planned: list[PlannedRun] = []
    names: set[str] = set()
    for raw in plan.get("run", []):
        entry = {**defaults, **raw}
        name = entry.get("name")
        if not name or name in names:
            raise ValueError(f"every run needs a unique name; got {name!r} twice or not at all")
        names.add(name)
        unknown = sorted(set(entry) - _KEYS)
        if unknown:
            raise ValueError(f"run {name!r}: unknown keys {unknown}")
        if only is not None and name not in only:
            continue
        provider = entry.get("provider")
        if not provider:
            raise ValueError(f"run {name!r}: provider is required")
        selection = entry.get("claims", "dev")
        if selection in ("test", "all"):
            raise ValueError(f"run {name!r}: LLM runs use dev claims only (spec §2.1), not {selection!r}")
        replicates = int(entry.get("replicates", 1))
        cache_mode = entry.get("cache", "use")
        if cache_mode not in ("use", "bypass"):
            raise ValueError(f"run {name!r}: cache must be \"use\" or \"bypass\", not {cache_mode!r}")
        if replicates > 1 and cache_mode != "bypass":
            raise ValueError(f"run {name!r}: {replicates} replicates with the cache on would all replay the first "
                             "and report a standard deviation of 0; set cache = \"bypass\"")
        scaffold = entry.get("scaffold", "react")
        if scaffold not in SCAFFOLDS:
            raise ValueError(f"run {name!r}: scaffold {scaffold!r} is not built; have {sorted(SCAFFOLDS)}")
        digest = entry.get("model_digest")
        if digest is None and provider == "ollama" and digest_for is not None:
            digest = digest_for(entry["model"])
        fields: dict[str, Any] = dict(
            model=entry["model"], model_digest=digest, provider=provider, context_window=entry.get("context_window"),
            scaffold=scaffold, step_budget=int(entry.get("step_budget", 12)),
            max_tokens=int(entry.get("max_tokens", 8192)), purpose="shakedown", effort=entry.get("effort"),
        )
        if provider == "anthropic":
            fields["temperature"] = None  # Claude rejects it
        if "tools" in entry:
            fields["tools_enabled"] = tuple(entry["tools"])
        config = RunConfig(**fields)
        ids = claims_in(selection, split)
        if "take" in entry:
            start, stop = entry["take"]
            ids = ids[start:stop]
        for replicate in range(replicates):
            identity = RunIdentity(config=config, snapshot_sha256=snapshot_sha256, git_sha=git_sha,
                                   git_dirty=git_dirty, scorer_version=SCORER_VERSION,
                                   corpus_version=CORPUS_VERSION, replicate_index=replicate)
            planned.append(PlannedRun(name, identity, tuple(ids), cache_mode, int(entry.get("concurrency", 1)),
                                      float(entry.get("max_seconds", 900)), int(entry.get("max_attempts", 3))))
    if only is not None and only - names:
        raise ValueError(f"no such run(s) in {path}: {sorted(only - names)}")
    return planned


def git_state(repo: Path = Path(".")) -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()

    return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))


def ollama_digest(model: str, base_url: str = "http://localhost:11434",
                  fetch: Callable[[], dict[str, Any]] | None = None) -> str:
    """The digest behind an Ollama tag: what pins a local model, since tags are repointed."""
    if fetch is None:
        import requests

        def fetch() -> dict[str, Any]:
            return requests.get(f"{base_url}/api/tags", timeout=10).json()

    for item in fetch().get("models", []):
        if model in (item.get("name"), item.get("model")):
            return item["digest"]
    raise ValueError(f"{model!r} is not pulled in Ollama; run: ollama pull {model}")


def _quota_file(provider: str, model: str, shared: bool) -> Path:
    name = provider if shared else f"{provider}__{model}"
    return ROOT / "quota" / (name.replace("/", "_").replace(":", "_") + ".json")


def open_ledger(provider: str, model: str) -> SpendLedger | None:
    """The dollar ledger of a paid provider; None for one that costs nothing."""
    cap = load_limits(provider, model).max_usd
    return SpendLedger(ROOT / "budget" / f"{provider}.sqlite", cap_usd=cap) if cap is not None else None


def claude_stack(config: RunConfig, cache: ResponseCache, toolset: Sequence[ToolSpec], *, log: JsonlLog,
                 ledger: SpendLedger, label: str, replicate_index: int | None) -> CachedModel:
    """Claude, with every request logged, charged to the ledger under ``label``, and kept.
    ``replicate_index`` is None unless the run must not replay an earlier one's replies."""
    claude = ClaudeModel(config.model, effort=config.effort or "", max_tokens=config.max_tokens, toolset=tuple(toolset))
    claude.post_message = instrument(claude.post_message, log=log, provider="anthropic", model=config.model,
                                     spend=SpendMeter(ledger, config.model, label))
    key = {"provider": "anthropic", "model": config.model, "effort": config.effort, "max_tokens": config.max_tokens,
           "toolset": sha256_of(canonical_json([t.as_function() for t in toolset]))}
    return CachedModel(claude, cache, key, replicate_index=replicate_index)


def build_model(planned: PlannedRun, cache: ResponseCache, toolset: Sequence[ToolSpec] = ()) -> CachedModel:
    """``toolset`` is every tool the scaffold can offer: Claude declares all of them on
    every request, even when the loop narrows the offer (see ``env.claude``)."""
    config = planned.identity.config
    log = JsonlLog(planned.out_dir / "requests.jsonl")
    replicate = planned.identity.replicate_index if planned.cache_mode == "bypass" else None
    if config.provider == "anthropic":
        ledger = open_ledger(config.provider, config.model)
        if ledger is None:
            raise ValueError("no max_usd for anthropic in provider_limits.toml: a paid provider needs a cap")
        return claude_stack(config, cache, toolset, log=log, ledger=ledger,
                            label=f"{planned.name}/{planned.identity.short_run_id}", replicate_index=replicate)
    if config.provider == "ollama":
        adapter: Any = OllamaModel(config.model, temperature=config.temperature, num_ctx=config.context_window)
        adapter.post_json = instrument(adapter.post_json, log=log, provider="ollama", model=config.model)
        return CachedModel(adapter, cache, _asked(config), replicate_index=replicate)
    sent = sum(1 for r in log.read() if r.get("outcome") != "not_sent")
    return hosted_stack(config, cache, log=log, gate=open_gate(config.provider or "", config.model, sent), replicate_index=replicate)


def _asked(config: RunConfig) -> dict[str, Any]:
    """What a kept reply is filed under, for any model but Claude."""
    return {"provider": config.provider, "model": config.model, "model_digest": config.model_digest,
            "temperature": config.temperature, "max_tokens": config.max_tokens,
            "context_window": config.context_window, "seed": 0}


def open_gate(provider: str, model: str, run_requests: int = 0) -> QuotaGate:
    """The provider's limits, with what today has used of them. Whatever runs at the same
    time must share one: each gate counts only what it has let through itself."""
    limits = load_limits(provider, model)
    return QuotaGate(limits, _quota_file(provider, model, limits.shared), run_requests=run_requests)


def hosted_stack(config: RunConfig, cache: ResponseCache, *, log: JsonlLog, gate: QuotaGate, replicate_index: int | None = None) -> CachedModel:
    """A hosted model that isn't Claude: every request counted and logged, every reply kept."""
    adapter = OpenAICompatibleModel(config.model, provider=config.provider or "", temperature=config.temperature, max_tokens=config.max_tokens)
    adapter.post_chat = instrument(adapter.post_chat, log=log, provider=config.provider or "", model=config.model, gate=gate)
    return CachedModel(adapter, cache, _asked(config), replicate_index=replicate_index)


def _outcome_line(planned: PlannedRun, n: int, outcome: RunOutcome, model: CachedModel) -> str:
    line = (f"{planned.name} r{planned.identity.replicate_index}: {outcome.scorable}/{n} scorable, "
            f"{len(outcome.incomplete)} incomplete, {len(outcome.gave_up)} given up; "
            f"cache {model.hits} hits, {model.misses} misses -> {planned.out_dir}")
    ledger = open_ledger(planned.identity.config.provider or "", planned.identity.config.model)
    if ledger is not None:
        line += f"\n  cost: ${_cost(JsonlLog(planned.out_dir / 'requests.jsonl').read()):.4f} for this run; " + _budget_line(ledger)
        ledger.close()
    return line + (f"\n  STOPPED: {outcome.stopped}" if outcome.stopped else "")


def _cost(requests: Iterable[Mapping[str, Any]]) -> float:
    return sum(r.get("cost_usd") or 0.0 for r in requests)


def _budget_line(ledger: SpendLedger) -> str:
    spent = ledger.spent()
    return f"${spent:.4f} of ${ledger.cap_usd:.2f} spent in all, ${ledger.cap_usd - spent:.4f} left"


def cmd_budget(args: argparse.Namespace) -> int:
    ledger = open_ledger("anthropic", "")
    if ledger is None:
        print("anthropic has no max_usd in provider_limits.toml")
        return 1
    print("anthropic: " + _budget_line(ledger))
    for model, (n, settled, held) in ledger.by_model().items():
        unsettled = f", plus ${held:.4f} held for requests that never reported back" if held else ""
        print(f"  {model}: {n} requests, ${settled:.4f}{unsettled}")
    ledger.close()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from ingest.manifest import Manifest
    from specs.compute import SnapshotEvaluator

    corpus = load_corpus()
    manifest = Manifest.read(args.manifest)
    SnapshotEvaluator.open(args.db, args.manifest, corpus)  # refuses a snapshot that does not match its manifest
    sha, dirty = git_state()
    planned = load_plan(args.plan, split=load_split(), snapshot_sha256=manifest.content_sha256 or "",
                        git_sha=sha, git_dirty=dirty, digest_for=ollama_digest,
                        only=set(args.only) if args.only else None)
    docs = load_limitations()
    snapshot_date = date.fromisoformat(manifest.snapshot_date)
    cache = ResponseCache(ROOT / "cache" / "responses.sqlite")
    codes = []
    try:
        for p in planned:
            ids = p.claim_ids[: args.limit] if args.limit else p.claim_ids
            tasks = [Task.from_claim(corpus[i], snapshot_date) for i in ids]
            env = Environment(args.db, docs, enabled=p.identity.config.tools_enabled)
            scaffold = SCAFFOLDS[p.identity.config.scaffold]()
            toolset = env.specs(scaffold.tools_for_step(0, p.identity.config.step_budget, env))
            model = build_model(p, cache, toolset)
            outcome = run(p.identity, tasks, model=model, env=env, scaffold=scaffold,
                          out_dir=p.out_dir, concurrency=p.concurrency, max_attempts=p.max_attempts,
                          max_seconds=p.max_seconds)
            print(_outcome_line(p, len(ids), outcome, model), flush=True)
            codes.append(0 if outcome.complete else 3 if outcome.stopped else 1)
    finally:
        cache.close()
    return 1 if 1 in codes else 3 if 3 in codes else 0


# -- scoring and inspection ------------------------------------------------------


def run_dirs(root: Path | None = None, *, latest_only: bool = True) -> list[Path]:
    """Every run directory under ``root`` (default ``runs/shakedown``).

    A run ID (``git_sha``, ``git_dirty``, and any config change) forks a fresh
    directory under the same run name, so the shakedown's normal "fix a bug,
    commit, re-run" loop leaves stale directories behind. ``latest_only`` (the
    default) keeps just the newest directory per (run name, replicate index);
    pass ``latest_only=False`` to see every directory ever written.
    """
    paths = sorted((root or ROOT / "shakedown").glob("*/*/run.json"))
    if not latest_only:
        return [p.parent for p in paths]
    latest: dict[tuple[str, int], tuple[float, Path]] = {}
    for p in paths:
        identity = json.loads(p.read_text(encoding="utf-8"))["identity"]
        key = (p.parent.parent.name, identity["replicate_index"])
        mtime = p.stat().st_mtime
        if key not in latest or mtime > latest[key][0]:
            latest[key] = (mtime, p.parent)
    return sorted(d for _, d in latest.values())


def score_dir(run_dir: Path, truths: Mapping[str, GroundTruth]) -> dict[str, Any]:
    trajectories = list(read_trajectories(run_dir / "trajectories.jsonl"))
    records = score(trajectories, truths)
    (run_dir / "scores.jsonl").write_text(scores_to_jsonl(records) + ("\n" if records else ""), encoding="utf-8")
    attempts = list(JsonlLog(run_dir / "attempts.jsonl").read())
    done = {t.claim_id for t in trajectories}
    summary = {
        "run_id": json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["run_id"],
        "summary": summarize(records).as_dict(),
        "attempts": {"total": len(attempts),
                     "by_class": dict(sorted(Counter(a["error_class"] for a in attempts).items())),
                     "claims_without_trajectory": sorted({a["claim_id"] for a in attempts} - done)},
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def cmd_score(args: argparse.Namespace) -> int:
    truths = load_ground_truth(load_limitations())
    for run_dir in args.run_dirs or run_dirs(latest_only=not args.all):
        summary = score_dir(Path(run_dir), truths)
        print(f"{run_dir}: {summary['summary']['n_claims']} scored, terminations "
              f"{summary['summary']['terminations']}, attempts {summary['attempts']['by_class']}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    for t in read_trajectories(run_dir / "trajectories.jsonl"):
        if args.claim and t.claim_id != args.claim:
            continue
        print(f"== {t.claim_id}  {t.termination.value}  steps={t.n_steps}  tokens={t.total_tokens:,}  "
              f"cost=${t.total_cost_usd:.4f}  seconds={t.total_latency_ms / 1000:.0f}")
        for c in t.tool_calls:
            print(f"  {c.step:>2} {c.tool:<20} {'ok ' if c.ok else 'ERR'} {json.dumps(c.args)[:140]}")
            if not c.ok:
                print(f"       -> {c.error_class}: {(c.result_summary or '')[:200]}")
        print(f"  finish reasons: {dict(Counter(c.finish_reason for c in t.llm_calls))}")
        if t.verdict:
            v = t.verdict
            print(f"  verdict: {v.verdict} spec_sensitive={v.spec_sensitive} value={v.computed_value} "
                  f"cites={list(v.limitation_ids)}\n  reasoning: {v.reasoning[:400]}")
    for a in JsonlLog(run_dir / "attempts.jsonl").read():
        if not args.claim or a["claim_id"] == args.claim:
            print(f"!! {a['claim_id']} attempt: {a['error_class']}: {(a['error'] or '')[:300]}")
    return 0


# -- the report ------------------------------------------------------------------


def _load_run(run_dir: Path) -> dict[str, Any]:
    return {
        "dir": run_dir,
        "run": json.loads((run_dir / "run.json").read_text(encoding="utf-8")),
        "trajectories": list(read_trajectories(run_dir / "trajectories.jsonl")),
        "attempts": list(JsonlLog(run_dir / "attempts.jsonl").read()),
        "requests": list(JsonlLog(run_dir / "requests.jsonl").read()),
    }


def _label(r: Mapping[str, Any]) -> str:
    identity = r["run"]["identity"]
    return f"{r['dir'].parent.name} r{identity['replicate_index']} {r['dir'].name[:8]}@{identity['git_sha'][:7]}"


def report(dirs: Sequence[Path], *, truths: Mapping[str, GroundTruth], docs: Mapping[str, LimitationDoc]) -> str:
    runs = [_load_run(Path(d)) for d in dirs]
    out = ["# Shakedown tables", "",
           "_Harness diagnostics from unpinned and small models. They are not results, and there are "
           "deliberately no accuracy tables here._", ""]

    out += ["## Runs", "",
            "| run | provider / model | scorable | attempts | cache hit rate | requests sent | tokens in / out | cost | duplicate fetches |",
            "|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        config = r["run"]["identity"]["config"]
        calls = [c for t in r["trajectories"] for c in t.llm_calls]
        hit_rate = f"{sum(c.cached for c in calls) / len(calls):.2f}" if calls else "-"
        sent = [q for q in r["requests"] if q["outcome"] != "not_sent"]
        by_class = Counter(a["error_class"] for a in r["attempts"])
        attempts = ", ".join(f"{k} x{n}" for k, n in sorted(by_class.items())) or "none"
        dups = sum(n - 1 for n in duplicate_fetches(r["dir"] / "requests.jsonl").values())
        tokens = f"{sum(q['tokens_in'] for q in sent):,} / {sum(q['tokens_out'] for q in sent):,}"
        out.append(f"| {_label(r)} | {config['provider']} / {config['model']} | {len(r['trajectories'])} | {attempts} "
                   f"| {hit_rate} | {len(sent)} | {tokens} | ${_cost(sent):.4f} | {dups} |")

    classes: Counter[tuple[str, str, str]] = Counter()
    for r in runs:
        provider = r["run"]["identity"]["config"]["provider"]
        for q in r["requests"]:
            if q.get("error_class"):
                classes[(provider, "request", q["error_class"])] += 1
        for a in r["attempts"]:
            classes[(provider, "episode", a["error_class"])] += 1
        for t in r["trajectories"]:
            for c in t.tool_calls:
                if c.error_class:
                    classes[(provider, "agent", c.error_class)] += 1
            for c in t.llm_calls:
                if c.finish_reason == "length":
                    classes[(provider, "agent", "output_truncated")] += 1
            if t.termination.value != "submitted":
                classes[(provider, "agent", t.termination.value)] += 1
    out += ["", "## Error classes", "", "| provider | where | class | count |", "|---|---|---|---|"]
    out += [f"| {p} | {w} | {c} | {n} |" for (p, w, c), n in sorted(classes.items())] or ["| - | - | none | 0 |"]
    unexplained = sum(n for (_, w, c), n in classes.items() if w != "agent" and c.startswith(("unknown:", "harness:")))
    out += ["", f"**Unexplained (unknown or harness classes): {unexplained}.** The exit bar is 0.", ""]

    names = [m.name for m in METRICS]
    out += ["## Metric applicability", "", "How many claims each metric applied to. Means are left out on purpose.", "",
            "| run | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for r in runs:
        scored = [t for t in r["trajectories"] if t.claim_id in truths]
        summary = summarize(score(scored, truths)) if scored else None
        cells = [str(summary.metrics[n].n_applicable) if summary and n in summary.metrics else "0" for n in names]
        missing = len(r["trajectories"]) - len(scored)
        note = f" ({missing} without ground truth)" if missing else ""
        out.append(f"| {_label(r)}{note} | " + " | ".join(cells) + " |")

    out += ["", "## Retrieval path (read_limitation_doc)", "",
            "| run | episodes that read a doc | unknown_limitation errors | cited IDs that exist |", "|---|---|---|---|"]
    for r in runs:
        ts = r["trajectories"]
        read = sum(any(c.tool == "read_limitation_doc" for c in t.tool_calls) for t in ts)
        unknown = sum(c.error_class == "unknown_limitation" for t in ts for c in t.tool_calls)
        cited = [i for t in ts if t.verdict for i in t.verdict.limitation_ids]
        valid = f"{sum(i in docs for i in cited)}/{len(cited)}" if cited else "-"
        out.append(f"| {_label(r)} | {read}/{len(ts)} | {unknown} | {valid} |")

    ratios: dict[str, list[float]] = defaultdict(list)
    for r in runs:
        for q in r["requests"]:
            if q["outcome"] == "ok" and q["tokens_in"]:
                ratios[q["provider"]].append(q["est_tokens"] / q["tokens_in"])
    out += ["", "## Token estimate vs the provider's count", "",
            "Ollama's prompt_eval_count leaves out tokens already in its KV cache, so its ratio runs high.", "",
            "| provider | ok requests | estimate / reported prompt tokens |", "|---|---|---|"]
    out += [f"| {p} | {len(v)} | {sum(v) / len(v):.2f} |" for p, v in sorted(ratios.items())] or ["| - | 0 | - |"]

    guard = sorted((_label(r), t.claim_id, c.step, str(c.args.get("sql", "")), c.result_summary or "")
                   for r in runs for t in r["trajectories"] for c in t.tool_calls
                   if (c.error_class or "").startswith("guard:"))
    out += ["", f"## Guard rejections: {len(guard)} in all, the first 20 for the hand audit", "",
            "For each: could an analyst legitimately need this SQL? A yes is a guard bug.", ""]
    out += [f"- `{label}` {claim} step {step}: `{' '.join(sql.split())[:200]}` -> {why[:160]}"
            for label, claim, step, sql, why in guard[:20]] or ["- none"]
    return "\n".join(out) + "\n"


def cmd_report(args: argparse.Namespace) -> int:
    dirs = run_dirs(latest_only=not args.all)
    if not dirs:
        print("no runs under runs/shakedown", file=sys.stderr)
        return 1
    docs = load_limitations()
    text = report(dirs, truths=load_ground_truth(docs), docs=docs)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run, score and report on the harness shakedown.")
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run", help="run the plan; resumes whatever is incomplete")
    p_run.add_argument("plan", type=Path)
    p_run.add_argument("--only", nargs="+", metavar="NAME")
    p_run.add_argument("--limit", type=int, help="only the first N claims of each run")
    p_run.add_argument("--db", type=Path, default=Path("data/boston.duckdb"))
    p_run.add_argument("--manifest", type=Path, default=Path("data/manifest.json"))
    p_score = sub.add_parser("score", help="write scores.jsonl and summary.json into each run directory")
    p_score.add_argument("run_dirs", nargs="*", type=Path)
    p_score.add_argument("--all", action="store_true",
                         help="every run directory ever written, not just each run's latest (ignored with explicit run_dirs)")
    p_show = sub.add_parser("show", help="print a run's trajectories step by step")
    p_show.add_argument("run_dir", type=Path)
    p_show.add_argument("--claim")
    p_report = sub.add_parser("report", help="the diagnostic tables across every shakedown run")
    p_report.add_argument("--out", type=Path)
    p_report.add_argument("--all", action="store_true",
                          help="every run directory ever written, not just each run's latest")
    sub.add_parser("budget", help="what the paid runs have cost, against the cap")
    args = parser.parse_args(argv)
    return {"run": cmd_run, "score": cmd_score, "show": cmd_show, "report": cmd_report, "budget": cmd_budget}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
