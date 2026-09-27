# Harness Shakedown Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** finish Phase 5 of the harness (per-claim ground truth, response cache, request log, quota gate and runner), then shake it down at $0. Local Ollama models carry the volume, a 10-claim slice runs on free hosted tiers, and offline fault injection proves that resuming pays at most once per kill.

**Architecture:** a thin runner over the existing agent loop (`env/loop.py`). It writes only scorable episodes to `trajectories.jsonl` and everything else to `attempts.jsonl`.

Each model is wrapped in layers, from the outside in:

```
CachedModel (SQLite, write-through)
  └─ adapter (OllamaModel or OpenAICompatibleModel)
       └─ instrumented HTTP function: quota gate → request log → failpoint → real HTTP
```

A CLI (`harness/shakedown.py`) turns `experiments/shakedown.toml` into runs, scores them, and prints the diagnostic tables. The harness stays custom: no evaluation framework.

**Tech stack:** Python 3.12, DuckDB 1.5, Pydantic v2, `requests`, the stdlib (`sqlite3`, `tomllib`, `concurrent.futures`, `contextvars`), and pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-09-27-harness-shakedown-design.md`. Read it first. §7 lists corrections made while planning.

## Global Constraints

- **Setup, once:** `/opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'`. `.venv/` is gitignored. Every command below runs from the repo root and uses `.venv/bin/python` or `.venv/bin/pytest`. `pyproject.toml` already sets `addopts = "-q"`, so don't pass `-q` again.
- **Tests stay offline:** no network, no API keys, and no `data/boston.duckdb`. Tests may read committed files: `specs/curves.jsonl`, `specs/summary.json`, `claims/`, `corpus/limitations/` and `experiments/`.
- **No new dependencies.**
- **Scoring stays pure.** `SCORER_VERSION` stays `1.0.0`: this plan changes no metric.
- **Every run is `purpose = "shakedown"`.** Its numbers never go in the README.
- **LLM episodes use dev claims only** (`claims/split.json`). Scripted agents may use all 151.
- **Budget is $0:** free tiers and local models only. Don't buy Hugging Face credits.
- **Free-tier limits, as of 2026-09-27:**
  - OpenRouter `:free`: 20 requests a minute and 50 a day, account-wide.
  - Groq free: 30 requests a minute, 1K a day, 8K tokens a minute and 200K tokens a day, per model.
  - HF: $0.10 of credit a month, then HTTP 402.
- **Trace schema:** `harness.trace.SCHEMA_VERSION = 2`. v1 lines must keep reading.
- **Commit messages** follow the repo style, `Add <thing> (<N> tests)`, where `<N>` is the passed count from that task's full-suite run. End each message with:
  `Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>`
- **Don't use `git add -A`.** Add the files each task lists. `STATUS.md` has unrelated uncommitted edits, so commit it only in Task 19.

## Review Focus

These are the five conditions the spec implies but doesn't test, and that are most likely to bite someone running the shakedown. Each has a test in the task that owns the code.

1. **Ollama or a provider is down when a run starts, or goes down mid-run.** Every claim would fail on infrastructure in seconds and use up its 3 attempts. A reasonable person expects the run to stop and say the provider looks down. Pinned in Task 10: `test_a_provider_that_is_down_stops_the_run_instead_of_burning_every_claim`.
2. **A kill lands while the quota counter file is being written.** A half-written JSON file would block every hosted run from then on. The expectation is that the write is atomic, and that an unreadable file gives an error saying to delete it. Pinned in Task 9: `test_state_is_written_atomically_and_a_corrupt_file_says_what_to_do`.
3. **Stage 3 (local) and Stage 4 (hosted) run as two processes on one response cache.** The expectation is that both read and write without "database is locked" errors. Pinned in Task 8: `test_two_processes_can_share_the_cache`.
4. **A model sends tool-call arguments that aren't valid JSON.** The expectation is that this counts as the agent's own error (`bad_arguments`, scored), not an infrastructure failure, and that it replays identically from the cache. Pinned in Task 12: `test_unparseable_tool_arguments_are_the_agents_mistake`.
5. **Someone re-runs `python -m claims.split` after models have run on the split.** The expectation is that the committed split is never silently rewritten. Pinned in Task 1: `test_the_split_is_never_overwritten_by_accident`.

---

## File map

| File | Status | Responsibility |
|---|---|---|
| `claims/split.py`, `claims/split.json` | new | The dev/test split and the `subset20` and `slice10` subsets |
| `claims/corpus.py` | modify | Add `CORPUS_VERSION` |
| `harness/ground_truth.py` | new | `GroundTruth` for every claim, from `specs/curves.jsonl` |
| `harness/config.py` | modify | `purpose`, `provider`, `context_window`, `require_publishable` |
| `env/_worker.py`, `env/sandbox.py` | modify | `threads=1`, a bounded scratch directory for spills, settings locked |
| `env/tools.py` | modify | `describe_table` samples in a fixed order |
| `harness/errors.py` | new | The error taxonomy, and `ProviderError` (moved here from `env/models.py`) |
| `env/models.py` | modify | Classified errors, no-choices detection, HF preset, Ollama `num_ctx`, `estimate_tokens` |
| `harness/trace.py` | modify | Schema v2: `finish_reason`, `error_class`, `scorable` |
| `env/loop.py` | modify | Classified fatal errors, `finish_reason`, `prompt_hash` over full tool specs, `Task.from_claim` |
| `harness/failpoints.py` | new | Named SIGKILL points for the kill tests |
| `harness/cache.py` | new | `ResponseCache` (SQLite) and `CachedModel` |
| `harness/runlog.py` | new | `JsonlLog`, `truncate_torn_tail`, `instrument`, `duplicate_fetches` |
| `harness/quota.py`, `harness/provider_limits.toml` | new | Declared limits, and `QuotaGate` |
| `harness/runner.py` | new | `run(...) -> RunOutcome`: resume, attempts, stop rules |
| `harness/shakedown.py` | new | CLI subcommands `run`, `score`, `show` and `report` |
| `experiments/shakedown.toml` | new | The run matrix (spec §2) |
| `env/smoke.py` | modify | Uses `load_ground_truth` and `Task.from_claim` |
| `tests/shakedown_helpers.py` | new | A tiny snapshot, synthetic tasks, scripted agents, a scripted HTTP endpoint |
| `tests/shakedown_kill_child.py` | new | The child process for the kill-and-resume test |
| `tests/test_split.py`, `test_ground_truth.py`, `test_errors.py`, `test_adapters.py`, `test_cache.py`, `test_failpoints.py`, `test_runlog.py`, `test_quota.py`, `test_runner.py`, `test_scorer_bounds.py`, `test_shakedown_faults.py`, `test_shakedown_cli.py` | new | One file per unit |
| `experiments/SHAKEDOWN.md` | new (Task 19) | The shakedown report |

## Milestones

| Milestone | Tasks | Ends with |
|---|---|---|
| M1 Harness | 1–13 | Every Tier 1 test green offline |
| M2 Measure and gate | 14–15 | Stage 0 numbers recorded, Stage 1 passed |
| M3 Local | 16–17 | Stages 2 and 3 passed |
| M4 Hosted | 18 | Stage 4 passed |
| M5 Exit | 19 | `experiments/SHAKEDOWN.md` and STATUS updated |

---

## M1: Harness

### Task 1: Dev/test split, named subsets, corpus version

**Files:**
- Create: `claims/split.py`, `claims/split.json` (generated in Step 5), `tests/test_split.py`
- Modify: `claims/corpus.py` (add `CORPUS_VERSION` beside `CORPUS_DIR`)

**Interfaces:**
- Produces:
  - `claims.split.load_split(path=SPLIT_PATH) -> dict`
  - `claims.split.claims_in(selection: str, split: Mapping) -> list[str]`, where `selection` is `"dev"`, `"test"`, `"all"`, `"subset20"` or `"slice10"`
  - `claims.split.HERALD: str`
  - `claims.split.FORCED_DEV: dict[str, str]`
  - `claims.split.SLICE10_QUOTA: dict[str, int]`
  - `claims.split.make_split(records, *, seed, test_share, forced_dev) -> dict`
  - `claims.split.main(argv) -> int`
  - `claims.corpus.CORPUS_VERSION = "0.2.0"`

- [ ] **Step 1: Write the failing tests** in `tests/test_split.py`:

```python
"""The dev/test split: stratified, reproducible, and never rewritten by accident."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from claims.corpus import CORPUS_VERSION
from claims.split import FORCED_DEV, HERALD, SLICE10_QUOTA, claims_in, load_split, main, make_split

ROOT = Path(__file__).resolve().parent.parent


def rec(claim_id: str, label: str, kind: str) -> dict:
    return {"claim_id": claim_id, "label": label, "source_kind": kind}


def synthetic() -> list[dict]:
    out = []
    for label, n in (("supported", 30), ("contradicted", 24), ("underdetermined", 6), ("unverifiable", 15)):
        for i in range(n):
            out.append(rec(f"{label[:3]}-{i:02d}", label, "news" if i % 3 == 0 else "bpd_weekly_report"))
    return out


def test_same_input_gives_the_same_split() -> None:
    assert make_split(synthetic(), forced_dev={}) == make_split(synthetic(), forced_dev={})


def test_about_a_third_of_every_stratum_goes_to_test() -> None:
    split = make_split(synthetic(), forced_dev={})
    for label in ("supported", "contradicted", "unverifiable"):
        ids = [r["claim_id"] for r in synthetic() if r["label"] == label]
        n_test = sum(split["assignments"][i] == "test" for i in ids)
        assert abs(n_test - len(ids) / 3) <= 2


def test_forced_claims_stay_in_dev() -> None:
    forced = {"und-00": "inspected", "sup-05": "inspected"}
    split = make_split(synthetic(), forced_dev=forced)
    assert all(split["assignments"][i] == "dev" for i in forced)


def test_an_unknown_forced_claim_is_an_error() -> None:
    with pytest.raises(ValueError, match="not in the curves"):
        make_split(synthetic(), forced_dev={"nope": "x"})


def test_subset20_is_dev_only_and_holds_every_underdetermined_dev_claim() -> None:
    split = make_split(synthetic(), forced_dev={})
    subset = split["subsets"]["subset20"]
    dev = set(claims_in("dev", split))
    assert len(subset) == 20 and set(subset) <= dev
    assert {i for i in dev if i.startswith("und-")} <= set(subset)


def test_slice10_meets_its_quota_and_mixes_sources() -> None:
    records = synthetic()
    split = make_split(records, forced_dev={})
    label = {r["claim_id"]: r["label"] for r in records}
    kind = {r["claim_id"]: r["source_kind"] for r in records}
    chosen = split["subsets"]["slice10"]
    assert Counter(label[i] for i in chosen) == Counter(SLICE10_QUOTA)
    assert set(chosen) <= set(claims_in("dev", split))
    assert len({kind[i] for i in chosen}) == 2


def test_an_unknown_selection_is_an_error() -> None:
    with pytest.raises(KeyError):
        claims_in("everything", make_split(synthetic(), forced_dev={}))


def test_the_split_is_never_overwritten_by_accident(tmp_path) -> None:
    out = tmp_path / "split.json"
    assert main(["--out", str(out)]) == 0
    before = out.read_text()
    assert main(["--out", str(out)]) == 1
    assert out.read_text() == before


# -- the committed artifacts ------------------------------------------------


def test_the_committed_split_matches_the_committed_curves() -> None:
    assert main(["--check"]) == 0


def test_the_committed_split_keeps_inspected_claims_in_dev() -> None:
    split = load_split()
    assert all(split["assignments"][i] == "dev" for i in FORCED_DEV)
    assert HERALD in split["subsets"]["slice10"]
    assert len(claims_in("dev", split)) == 100 and len(claims_in("test", split)) == 51


def test_corpus_version_matches_the_changelog() -> None:
    changelog = (ROOT / "claims" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## (\S+)", changelog, re.M).group(1) == CORPUS_VERSION
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_split.py`
Expected: FAIL at collection with `ModuleNotFoundError: No module named 'claims.split'`.

- [ ] **Step 3: Implement.** Add this to `claims/corpus.py` directly under `CORPUS_DIR = ...`, and add `"CORPUS_VERSION"` to `__all__`:

```python
CORPUS_VERSION = "0.2.0"
"""The corpus version in ``CHANGELOG.md``. Part of every run's identity: scores
against different versions are not comparable without re-scoring."""
```

Create `claims/split.py`:

```python
"""The dev/test split, and the named claim subsets the shakedown runs on.

    python -m claims.split            # write claims/split.json (refuses to overwrite)
    python -m claims.split --check    # recompute and compare with the committed file

Test claims are touched once, in Phase 12. Everything before that -- the
shakedown included -- develops against dev only, because reading trajectories and
fixing what they show is tuning, and tuning on test claims leaks them.

Stratified by derived label and source kind, so both sides see the same mix.
Seeded, and it records the curves it was made from, so it can be recomputed and
checked. It is committed and never regenerated silently: a split that moves
after models have run on it is not a held-out set.

Claims already inspected by hand are forced into dev, with the reason recorded.

Two named subsets of dev (spec §2.3, §2.4):

* ``subset20`` -- 20 claims including every underdetermined dev claim, for the
  repeated and ablation runs.
* ``slice10`` -- 3 supported, 3 contradicted, 2 underdetermined and 2
  unverifiable, mixing source kinds, for the hosted runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

__all__ = ["SPLIT_PATH", "FORCED_DEV", "HERALD", "SLICE10_QUOTA", "make_split", "load_split", "claims_in", "main"]

_ROOT = Path(__file__).resolve().parent.parent
SPLIT_PATH = _ROOT / "claims" / "split.json"
CURVES_PATH = _ROOT / "specs" / "curves.jsonl"
SEED = 20260927
TEST_SHARE = 1 / 3

HERALD = "hand-herald-20251206-shootings-116-vs-120"
FORCED_DEV: dict[str, str] = {
    HERALD: "a real-model trajectory on it is kept as a fixture (STATUS §4l)",
    "bpd-24164-shootings-total-incidents-city": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-63955-shootings-total-shooting-victims-city": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-55042-part-one-totals-a01": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-24164-part-one-homicide-city": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-63955-part-one-robbery-attempted-city": "hand-verified against the snapshot (STATUS §4h)",
}
SUBSET20_SIZE = 20
SLICE10_QUOTA = {"supported": 3, "contradicted": 3, "underdetermined": 2, "unverifiable": 2}


def _round_robin(groups: Mapping[str, list[str]], n: int) -> list[str]:
    """Take ``n`` IDs, one from each group in turn (sorted group order), so no
    group is used up before the others have had a turn."""
    queues = {key: list(ids) for key, ids in sorted(groups.items())}
    picked: list[str] = []
    while len(picked) < n and any(queues.values()):
        for key in sorted(queues):
            if queues[key] and len(picked) < n:
                picked.append(queues[key].pop(0))
    return picked


def make_split(
    records: Iterable[Mapping[str, Any]],
    *,
    seed: int = SEED,
    test_share: float = TEST_SHARE,
    forced_dev: Mapping[str, str] = FORCED_DEV,
) -> dict[str, Any]:
    """Split curve records (lines of ``specs/curves.jsonl``) into dev and test,
    and pick the named dev subsets."""
    records = sorted(records, key=lambda r: r["claim_id"])
    label = {r["claim_id"]: r["label"] for r in records}
    kind = {r["claim_id"]: r["source_kind"] for r in records}
    missing = sorted(set(forced_dev) - set(label))
    if missing:
        raise ValueError(f"forced-dev claims not in the curves: {missing}")

    rng = random.Random(seed)
    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for claim_id in label:
        strata[(label[claim_id], kind[claim_id])].append(claim_id)

    assignments: dict[str, str] = {}
    for key in sorted(strata):
        ids = strata[key]
        free = [i for i in ids if i not in forced_dev]
        rng.shuffle(free)
        n_test = min(len(free), round(len(ids) * test_share))
        for claim_id in free[:n_test]:
            assignments[claim_id] = "test"
        for claim_id in ids:
            assignments.setdefault(claim_id, "dev")

    dev = [i for i in label if assignments[i] == "dev"]

    under = [i for i in dev if label[i] == "underdetermined"]
    rest: dict[str, list[str]] = defaultdict(list)
    for claim_id in dev:
        if label[claim_id] != "underdetermined":
            rest[label[claim_id]].append(claim_id)
    for ids in rest.values():
        rng.shuffle(ids)
    subset20 = sorted(under + _round_robin(rest, SUBSET20_SIZE - len(under)))

    slice10: list[str] = []
    for lab, quota in SLICE10_QUOTA.items():
        pinned = [i for i in dev if label[i] == lab and i == HERALD]
        by_kind: dict[str, list[str]] = defaultdict(list)
        for claim_id in dev:
            if label[claim_id] == lab and claim_id not in pinned:
                by_kind[kind[claim_id]].append(claim_id)
        for ids in by_kind.values():
            rng.shuffle(ids)
        slice10 += pinned + _round_robin(by_kind, quota - len(pinned))
    slice10.sort()

    counts = {
        side: dict(sorted(Counter(label[i] for i in label if assignments[i] == side).items()))
        for side in ("dev", "test")
    }
    return {
        "version": 1,
        "seed": seed,
        "test_share": round(test_share, 4),
        "forced_dev": dict(sorted(forced_dev.items())),
        "assignments": dict(sorted(assignments.items())),
        "subsets": {"subset20": subset20, "slice10": slice10},
        "counts": counts,
    }


def load_split(path: str | Path = SPLIT_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def claims_in(selection: str, split: Mapping[str, Any]) -> list[str]:
    """Claim IDs for ``dev``, ``test``, ``all``, or a named subset."""
    assignments = split["assignments"]
    if selection == "all":
        return sorted(assignments)
    if selection in ("dev", "test"):
        return sorted(i for i, side in assignments.items() if side == selection)
    if selection in split.get("subsets", {}):
        return list(split["subsets"][selection])
    raise KeyError(f"unknown claim selection {selection!r}; have dev, test, all, {sorted(split.get('subsets', {}))}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make, or check, the committed dev/test split.")
    parser.add_argument("--curves", type=Path, default=CURVES_PATH)
    parser.add_argument("--out", type=Path, default=SPLIT_PATH)
    parser.add_argument("--check", action="store_true", help="recompute and compare with --out; exit 1 on any difference")
    parser.add_argument("--force", action="store_true", help="overwrite an existing split (only before any model has run on it)")
    args = parser.parse_args(argv)

    raw = args.curves.read_bytes()
    records = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    split = make_split(records)
    split["curves_sha256"] = hashlib.sha256(raw).hexdigest()
    text = json.dumps(split, indent=2, sort_keys=True) + "\n"

    if args.check:
        if not args.out.exists():
            print(f"{args.out} does not exist", file=sys.stderr)
            return 1
        if args.out.read_text(encoding="utf-8") != text:
            print(f"{args.out} differs from a split recomputed from {args.curves}", file=sys.stderr)
            return 1
        print(f"{args.out} matches {args.curves}")
        return 0
    if args.out.exists() and not args.force:
        print(f"{args.out} exists, and a split is fixed once made. Use --check, or --force "
              "before any model has run on it.", file=sys.stderr)
        return 1
    args.out.write_text(text, encoding="utf-8")
    print(json.dumps(split["counts"], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Generate the committed split**

Run: `.venv/bin/python -m claims.split`
Expected output: `{"dev": {"contradicted": 31, "supported": 44, "underdetermined": 4, "unverifiable": 21}, "test": {"contradicted": 15, "supported": 23, "underdetermined": 2, "unverifiable": 11}}`. That's 100 dev and 51 test. The planning probe on the committed curves gave exactly these numbers. If yours differ, the curves changed: stop and find out why before committing.

- [ ] **Step 5: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_split.py`
Expected: 11 passed.

- [ ] **Step 6: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Expected: all pass. Note the count as `<N>`.

```bash
git add claims/split.py claims/split.json claims/corpus.py tests/test_split.py
git commit -m "Add the dev/test split and the shakedown's claim subsets (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: Ground truth from the committed curves

**Files:**
- Create: `harness/ground_truth.py`, `tests/test_ground_truth.py`
- Modify: `env/smoke.py`, which stops recomputing the curve inline

**Interfaces:**
- Consumes: `harness.score.GroundTruth`, `specs.labels.Label`, `specs.labels.LabelDecision`, `env.limitations.LimitationDoc`
- Produces:
  - `harness.ground_truth.load_ground_truth(limitations: Mapping[str, LimitationDoc], path=CURVES_PATH) -> dict[str, GroundTruth]`
  - `decision_from_record(record: Mapping) -> LabelDecision`
  - `required_limitations(dominant_driver: str | None, limitations) -> frozenset[str]`

- [ ] **Step 1: Write the failing tests** in `tests/test_ground_truth.py`:

```python
"""Ground truth read back from specs/curves.jsonl, for every corpus claim."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import pytest

from claims.corpus import load_corpus
from env.limitations import load_limitations
from harness.ground_truth import decision_from_record, load_ground_truth, required_limitations
from specs.labels import Label

ROOT = Path(__file__).resolve().parent.parent
HERALD = "hand-herald-20251206-shootings-116-vs-120"


@pytest.fixture(scope="module")
def docs():
    return load_limitations()


@pytest.fixture(scope="module")
def truths(docs):
    return load_ground_truth(docs)


def test_every_corpus_claim_has_ground_truth(truths) -> None:
    assert set(truths) == set(load_corpus())


def test_label_counts_match_the_committed_summary(truths) -> None:
    summary = json.loads((ROOT / "specs" / "summary.json").read_text(encoding="utf-8"))
    assert dict(Counter(t.decision.derived.value for t in truths.values())) == summary["labels"]


def test_the_herald_claim(truths, docs) -> None:
    truth = truths[HERALD]
    assert truth.decision.derived == Label.UNDERDETERMINED and truth.is_spec_sensitive
    assert truth.decision.dominant_driver == "measure"
    assert truth.decision.value_range == (-3.3898, 2.1277)
    assert truth.required_limitation_ids
    assert all("measure" in docs[i].dimensions for i in truth.required_limitation_ids)


def test_infinities_and_uncomputable_specs_are_restored() -> None:
    record = {
        "claim_id": "c", "label": "supported", "support_fraction": 1.0, "dominant_driver": None,
        "rationale": "r", "outcomes": [{"value": "inf"}, {"value": None}, {"value": 3.5}],
    }
    decision = decision_from_record(record)
    assert (decision.n_specs, decision.n_computable) == (3, 2)
    assert decision.value_range == (3.5, math.inf)
    assert decision.final == decision.derived == Label.SUPPORTED
    assert decision.provenance == "derived"


def test_no_driver_means_no_required_citations(docs) -> None:
    assert required_limitations(None, docs) == frozenset()


def test_a_duplicate_claim_is_an_error(tmp_path, docs) -> None:
    line = json.dumps({"claim_id": "c", "label": "unverifiable", "support_fraction": None,
                       "dominant_driver": None, "rationale": "r", "outcomes": []})
    path = tmp_path / "curves.jsonl"
    path.write_text(line + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_ground_truth(docs, path)
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_ground_truth.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness.ground_truth'`.

- [ ] **Step 3: Implement** `harness/ground_truth.py`:

```python
"""Ground truth for every claim, read from ``specs/curves.jsonl``.

The curves are computed once from the sealed snapshot (``python -m specs.run``)
and committed. Reading them back rather than recomputing means a run is scored
against exactly the answer key that ships with the corpus, and scoring needs no
database -- which is what lets it run offline in CI.

``specs.run`` rounds values to 4 decimals and writes infinities (a percent
change from a zero base) as the strings ``"inf"``/``"-inf"``; this module turns
them back into floats. No claim carries a hand label yet (Phase 7), so ``final``
is the derived label.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from env.limitations import LimitationDoc
from harness.score import GroundTruth
from specs.labels import Label, LabelDecision

__all__ = ["CURVES_PATH", "load_ground_truth", "decision_from_record", "required_limitations"]

CURVES_PATH = Path(__file__).resolve().parent.parent / "specs" / "curves.jsonl"


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if value == "inf":
        return float("inf")
    if value == "-inf":
        return float("-inf")
    return float(value)


def required_limitations(dominant_driver: str | None, limitations: Mapping[str, LimitationDoc]) -> frozenset[str]:
    """Every limitation doc covering the dimension that drives the claim's
    instability. Coarse on purpose, and known to over-require (STATUS §4l, issue
    2); the scorer-contract fix narrows it by table. Unchanged here so the
    shakedown scores the same way ``env.smoke`` always has."""
    if dominant_driver is None:
        return frozenset()
    return frozenset(doc.id for doc in limitations.values() if dominant_driver in doc.dimensions)


def decision_from_record(record: Mapping[str, Any]) -> LabelDecision:
    values = [_number(outcome["value"]) for outcome in record["outcomes"]]
    computable = [v for v in values if v is not None]
    label = Label(record["label"])
    return LabelDecision(
        final=label,
        derived=label,
        provenance="derived",
        support_fraction=record["support_fraction"],
        n_specs=len(values),
        n_computable=len(computable),
        dominant_driver=record["dominant_driver"],
        value_range=(min(computable), max(computable)) if computable else None,
        rationale=record["rationale"],
    )


def load_ground_truth(
    limitations: Mapping[str, LimitationDoc], path: str | Path = CURVES_PATH
) -> dict[str, GroundTruth]:
    truths: dict[str, GroundTruth] = {}
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        claim_id = record["claim_id"]
        if claim_id in truths:
            raise ValueError(f"{path}:{number}: duplicate claim_id {claim_id!r}")
        decision = decision_from_record(record)
        truths[claim_id] = GroundTruth(
            claim_id, decision, required_limitations(decision.dominant_driver, limitations)
        )
    return truths
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_ground_truth.py`
Expected: 6 passed.

- [ ] **Step 5: Switch `env/smoke.py` to the committed ground truth.**
  - In the module docstring, replace `against the claim's ground truth recomputed from the snapshot` with ``against the claim's committed ground truth (``specs/curves.jsonl``)``.
  - Replace these imports:

```python
from harness.score import GroundTruth, score
...
from specs.compute import SnapshotEvaluator, space_for
from specs.curve import compute_curve
from specs.labels import derive_label
```

  with:

```python
from harness.ground_truth import load_ground_truth
from harness.score import score
...
from specs.compute import SnapshotEvaluator
```

  - Replace the last scoring block, from `decision = derive_label(...)` through the `print(f"\nground truth: ...")` line, with:

```python
    truth = load_ground_truth(docs)[claim.claim_id]
    [record] = score([trajectory], {claim.claim_id: truth})
    print(f"\nground truth: {truth.decision.derived.value} (driver: {truth.decision.dominant_driver})")
```

Keep the `SnapshotEvaluator.open(...)` line. It still checks the snapshot against its manifest before a paid call.

- [ ] **Step 6: Check it imports, run the full suite, then commit**

Run: `.venv/bin/python -c "import env.smoke"`. Expected: no output.
Run: `.venv/bin/pytest`. Expected: all pass. Note `<N>`.

```bash
git add harness/ground_truth.py tests/test_ground_truth.py env/smoke.py
git commit -m "Add per-claim ground truth from the committed curves (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: Run identity (shakedown purpose, provider, context window)

**Files:**
- Modify: `harness/config.py`, `tests/test_run_id.py`

**Interfaces:**
- Produces:
  - New `RunConfig` fields: `purpose: Literal["publish", "shakedown"] = "publish"`, `provider: str | None = None`, `context_window: int | None = None`
  - The property `RunConfig.publishable -> bool`
  - `harness.config.require_publishable(identity: RunIdentity) -> None`, which raises `ValueError`

- [ ] **Step 1: Write the failing tests.** Append to `tests/test_run_id.py`, and add `require_publishable` to its `from harness.config import ...` line:

```python
class TestShakedownPurpose:
    def test_shakedown_accepts_an_unpinned_model(self) -> None:
        assert RunConfig(model="llama3.2:3b", purpose="shakedown").model == "llama3.2:3b"

    def test_publish_still_rejects_it(self) -> None:
        with pytest.raises(ValidationError):
            RunConfig(model="llama3.2:3b")

    @pytest.mark.parametrize(
        "field,value", [("purpose", "shakedown"), ("provider", "openrouter"), ("context_window", 16384)]
    )
    def test_new_fields_fork_the_config_hash(self, field: str, value) -> None:
        assert RunConfig(model=MODEL).config_hash() != RunConfig(model=MODEL, **{field: value}).config_hash()

    def test_a_publishable_run_passes(self) -> None:
        require_publishable(make_identity())

    def test_a_shakedown_run_is_refused(self) -> None:
        identity = RunIdentity(
            config=RunConfig(model="llama3.2:3b", purpose="shakedown"),
            snapshot_sha256="a" * 64, git_sha="abc1234", scorer_version="1.0.0", corpus_version="0.2.0",
        )
        with pytest.raises(ValueError, match="never published"):
            require_publishable(identity)
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_run_id.py`
Expected: FAIL with `ImportError: cannot import name 'require_publishable'`.

- [ ] **Step 3: Implement.** In `harness/config.py`:
  - Add `"require_publishable"` to `__all__`.
  - In `RunConfig`, add these fields after `tools_enabled`:

```python
    purpose: Literal["publish", "shakedown"] = "publish"
    """``shakedown`` runs exist to break the harness, not to produce results. They
    may use unpinned models (free endpoints have no dated IDs), and
    `require_publishable` refuses them. Hashed like every field, so a shakedown run
    can never share an ID with a publishable one."""
    provider: str | None = None
    """Who serves the model. The same model ID on two providers is two systems
    under test: different hardware, quantization and serving stack."""
    context_window: int | None = Field(default=None, gt=0)
    """For self-hosted models: the context the server allocates (Ollama
    ``num_ctx``). It changes behavior, so it is part of the identity."""
```

  - Replace the body of `_require_pinned_model`:

```python
    @model_validator(mode="after")
    def _require_pinned_model(self) -> RunConfig:
        if self.purpose == "publish" and not _DATED_MODEL.search(self.model) and not self.model_digest:
            raise ValueError(
                f"model {self.model!r} is not pinned: it carries no date and no "
                "model_digest. Provider aliases are repointed without notice, which "
                "silently breaks reproducibility and leaves no trace of why a "
                "number moved. Use a dated ID or supply model_digest (or set "
                "purpose='shakedown' for a run whose numbers are never published)."
            )
        return self

    @property
    def publishable(self) -> bool:
        return self.purpose == "publish"
```

  - Append at the end of the module:

```python
def require_publishable(identity: RunIdentity) -> None:
    """Call before anything that publishes a number: a leaderboard, a README
    table, a baseline."""
    if not identity.config.publishable:
        raise ValueError(
            f"run {identity.run_id[:12]} is a {identity.config.purpose} run: its numbers "
            "are harness diagnostics and are never published"
        )
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_run_id.py`
Expected: all pass, including the 7 new ones.

- [ ] **Step 5: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/config.py tests/test_run_id.py
git commit -m "Add shakedown purpose, provider and context window to run identity (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: Deterministic tool output and a bounded spill directory (R8, R9)

Why this matters: a resumed claim replays its cached turns, and only works if every tool result is byte-identical to the first time. Measured on the snapshot, an unordered `GROUP BY` came back in 20 different row orders in 20 runs, and the `describe_table` samples gave 9 different outputs. Separately, DuckDB spills without bound to `<db>.tmp` (STATUS B7).

**Files:**
- Modify: `env/_worker.py` (`_run`), `env/sandbox.py` (`execute`), `env/tools.py` (`_describe_table`)
- Test: `tests/test_sandbox.py`, `tests/test_env_tools.py`

**Interfaces:**
- Produces: `env.sandbox.execute(db_path, sql, *, timeout_s, max_memory_bytes, max_temp_bytes=1024**3) -> ExecutionResult` (the new keyword argument is `max_temp_bytes`)

- [ ] **Step 1: Write the failing tests.** Append to `tests/test_sandbox.py`, adding `import json` and `from pathlib import Path` to its imports:

```python
def test_sandbox_settings_are_applied_and_the_scratch_dir_is_removed(tmp_path) -> None:
    db = tmp_path / "s.duckdb"
    duckdb.connect(str(db)).close()
    result = execute(db, "SELECT current_setting('threads'), current_setting('temp_directory'), "
                         "current_setting('enable_external_access')")
    assert result.ok, result.error
    threads, temp_dir, external = result.rows[0]
    assert threads == 1 and external is False
    assert Path(temp_dir).name.startswith("duckdb-spill-")
    assert not Path(temp_dir).exists()
    assert not (tmp_path / "s.duckdb.tmp").exists()


def test_an_unordered_group_by_gives_the_same_rows_every_time(tmp_path) -> None:
    db = tmp_path / "g.duckdb"
    conn = duckdb.connect(str(db))
    conn.execute("CREATE TABLE t AS SELECT 'D' || (range % 13) AS k, 'I' || (range // 2) AS v FROM range(1000000)")
    conn.close()
    outputs = {json.dumps(execute(db, "SELECT k, count(DISTINCT v) FROM t GROUP BY k").rows) for _ in range(4)}
    assert len(outputs) == 1


def test_model_sql_cannot_change_the_settings(db: str) -> None:
    assert not execute(db, "SET threads = 8").ok
```

Append to `tests/test_env_tools.py`, adding `import json` to its imports:

```python
def test_describe_table_examples_are_the_smallest_values_every_time(tmp_path) -> None:
    path = tmp_path / "d.duckdb"
    conn = duckdb.connect(str(path))
    conn.execute("CREATE TABLE crime_incidents AS SELECT (1000 - range)::VARCHAR AS INCIDENT_NUMBER FROM range(1000)")
    conn.close()
    seen = {json.dumps(Environment(path, load_limitations()).call("describe_table", {"table": "crime_incidents"}).content)
            for _ in range(3)}
    assert len(seen) == 1
    [column] = json.loads(seen.pop())["columns"]
    assert column["examples"] == ["1", "10", "100"]
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_sandbox.py tests/test_env_tools.py`
Expected: FAIL. `threads` is not 1, the `GROUP BY` yields more than one distinct output, and the examples aren't `["1", "10", "100"]`.

- [ ] **Step 3: Implement the worker.** In `env/_worker.py`, replace `_run` with:

```python
def _run(request: dict[str, Any]) -> dict[str, Any]:
    import duckdb

    engine_limit = int(int(request["max_memory_bytes"]) * _ENGINE_SHARE)
    conn = duckdb.connect(
        request["db_path"],
        read_only=True,
        config={
            "memory_limit": f"{engine_limit}B",
            # One thread. In parallel, a query without ORDER BY returns its rows in
            # a different order each run (measured on the snapshot: 20 orders in 20
            # runs). The model reads that text, so a resumed episode would diverge
            # from its cached prompts and pay again. Single-threaded it is stable,
            # at about 50 ms on a heavy query.
            "threads": 1,
            # Spill to a scratch directory the caller made and will delete, with a
            # cap. The default is an unbounded <db>.tmp next to the snapshot (B7).
            "temp_directory": request["temp_dir"],
            "max_temp_directory_size": f"{int(request['max_temp_bytes'])}B",
        },
    )
    try:
        # The real sandbox: blocks read_csv/read_parquet/httpfs/COPY-to-file at the
        # engine, below anything the SQL guard can see. Set here rather than in
        # the connect config because with it off at connect time DuckDB refuses
        # to set temp_directory at all. Locked so model SQL cannot undo either.
        conn.execute("SET enable_external_access = false")
        conn.execute("SET lock_configuration = true")
        cursor = conn.execute(request["sql"])
        columns = [d[0] for d in cursor.description] if cursor.description else []
        rows = cursor.fetchall()
        return {
            "ok": True,
            "columns": columns,
            "rows": [list(r) for r in rows],
            "row_count": len(rows),
        }
    finally:
        conn.close()
```

- [ ] **Step 4: Implement the sandbox.** In `env/sandbox.py`:
  - Add `import shutil` and `import tempfile` to the imports.
  - Add `_DEFAULT_MAX_TEMP_BYTES = 1024**3` under `_DEFAULT_MAX_MEMORY_BYTES`.
  - Replace `execute` with the two functions below. `_run_worker` is the old body of `execute`, unchanged from `started = time.perf_counter()` down, except that its `request` carries two more keys.

```python
def execute(
    db_path: str | Path,
    sql: str,
    *,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    max_memory_bytes: int = _DEFAULT_MAX_MEMORY_BYTES,
    max_temp_bytes: int = _DEFAULT_MAX_TEMP_BYTES,
) -> ExecutionResult:
    """Execute ``sql`` against ``db_path`` in a disposable subprocess.

    Assumes ``sql`` has already been through :func:`env.guard.validate`. This is
    containment, not validation -- the two layers are independent on purpose.
    Spills go to a scratch directory made for this one query, capped at
    ``max_temp_bytes`` and deleted afterwards.
    """
    scratch = tempfile.mkdtemp(prefix="duckdb-spill-")
    try:
        return _run_worker(db_path, sql, timeout_s, max_memory_bytes, max_temp_bytes, scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _run_worker(
    db_path: str | Path, sql: str, timeout_s: float, max_memory_bytes: int, max_temp_bytes: int, scratch: str
) -> ExecutionResult:
    request = json.dumps(
        {
            "db_path": str(db_path),
            "sql": sql,
            "max_memory_bytes": max_memory_bytes,
            "max_temp_bytes": max_temp_bytes,
            "temp_dir": scratch,
        }
    )

    started = time.perf_counter()
    # ... the rest exactly as the old execute body: subprocess.run, TimeoutExpired,
    # returncode check, JSON parse, and the three ExecutionResult returns.
```

Paste the old body in full where the comment is. The comment only marks where it goes.

- [ ] **Step 5: Implement the tools change.** In `env/tools.py` `_describe_table`, replace the `samples = ...` statement with:

```python
                    samples = [r[0] for r in conn.execute(
                        # ORDER BY: without it DuckDB returns different examples on
                        # different runs, and the examples are part of the prompt.
                        f'SELECT DISTINCT {q}::VARCHAR AS v FROM "{table}" WHERE {q} IS NOT NULL ORDER BY v LIMIT 3'
                    ).fetchall()]
```

- [ ] **Step 6: Run the tests to see them pass.** This includes the existing containment tests.

Run: `.venv/bin/pytest tests/test_sandbox.py tests/test_env_tools.py tests/test_guard_malicious.py`
Expected: all pass. `test_local_file_read_is_blocked_at_the_engine` and `test_filesystem_write_is_blocked` must still pass. They prove that disabling external access with `SET` after connecting blocks as much as the connect-time config did.

- [ ] **Step 7: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add env/_worker.py env/sandbox.py env/tools.py tests/test_sandbox.py tests/test_env_tools.py
git commit -m "Add deterministic tool output and a bounded spill directory (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: Error taxonomy and hardening the OpenAI-compatible adapter

**Files:**
- Create: `harness/errors.py`, `tests/test_errors.py`
- Modify: `env/models.py`. `ProviderError` moves to `harness/errors.py` and is re-exported from `env.models`. Error bodies grow to 500 characters, and responses that aren't JSON or have no `choices` get classified.

**Interfaces:**
- Produces:
  - `harness.errors.ProviderError(message, status=None, retry_after=None, transient=False, kind=None)`, with `.kind` (one of `INFRA_KINDS`) and `.retryable` (true only for `"transient"`)
  - `classify_provider_failure(status: int | None, message: str, transient: bool = False) -> str`
  - `classify_exception(err: BaseException) -> str`, which returns `"infra:<kind>"` or `"unknown:<ExceptionName>"`
  - `INFRA_KINDS = ("transient", "quota_exhausted", "request_rejected", "provider_malformed")`
  - `env.models.ProviderError` stays importable

- [ ] **Step 1: Write the failing tests** in `tests/test_errors.py`:

```python
"""The error taxonomy: provider failures and exceptions get a named class."""

from __future__ import annotations

import json

import pytest
import requests

from env.loop import Message
from harness.errors import ProviderError, classify_exception, classify_provider_failure


@pytest.mark.parametrize("status,message,kind", [
    (429, "HTTP 429: Rate limit exceeded: limit_rpm/qwen. Retry shortly.", "transient"),
    (429, 'HTTP 429: {"error":{"message":"Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day"}}', "quota_exhausted"),
    (429, "HTTP 429: Rate limit reached for model `openai/gpt-oss-20b` on tokens per day (TPD): Limit 200000, Used 199500, Requested 4100.", "quota_exhausted"),
    (429, "HTTP 429: Rate limit reached for model `openai/gpt-oss-20b` on tokens per minute (TPM): Limit 8000, Used 6000, Requested 2500. Please try again in 3.7s.", "transient"),
    (413, "HTTP 413: Request too large for model `openai/gpt-oss-20b` on tokens per minute (TPM): Limit 8000, Requested 9100.", "request_rejected"),
    (402, "HTTP 402: You have exceeded your monthly included credits for Inference Providers.", "quota_exhausted"),
    (503, "HTTP 503: provider overloaded", "transient"),
    (401, "HTTP 401: bad key", "request_rejected"),
    (None, "provider error: {'message': 'something odd'}", "request_rejected"),
])
def test_provider_failures_are_classified(status, message, kind) -> None:
    assert classify_provider_failure(status, message) == kind


def test_transport_failures_are_transient() -> None:
    assert classify_provider_failure(None, "read timed out", transient=True) == "transient"


def test_only_transient_errors_are_retryable() -> None:
    assert ProviderError("HTTP 503", status=503).retryable
    assert not ProviderError("HTTP 402: exceeded your monthly included credits", status=402).retryable
    assert not ProviderError("garbage", kind="provider_malformed").retryable


@pytest.mark.parametrize("err,expected", [
    (ProviderError("HTTP 503", status=503), "infra:transient"),
    (requests.ConnectionError("refused"), "infra:transient"),
    (ConnectionError("provider down"), "infra:transient"),
    (json.JSONDecodeError("bad", "doc", 0), "infra:provider_malformed"),
    (KeyError("choices"), "unknown:KeyError"),
])
def test_exceptions_are_classified(err, expected) -> None:
    assert classify_exception(err) == expected


def test_an_http_error_is_classified_by_its_status() -> None:
    response = requests.Response()
    response.status_code = 402
    assert classify_exception(requests.HTTPError("402 Client Error", response=response)) == "infra:quota_exhausted"


class TestOpenAICompatibleHardening:
    def model(self, poster):
        from env.models import OpenAICompatibleModel

        return OpenAICompatibleModel("m:free", provider="openrouter", api_key="k", post_chat=poster, sleep=lambda s: None)

    def test_an_exhausted_quota_is_not_retried(self) -> None:
        calls = []

        def poster(url, payload, headers, timeout):
            calls.append(1)
            raise ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429)

        with pytest.raises(ProviderError) as info:
            self.model(poster).respond([Message("user", "u")], [])
        assert info.value.kind == "quota_exhausted" and len(calls) == 1

    def test_an_embedded_quota_error_is_not_retried(self) -> None:
        calls = []

        def poster(url, payload, headers, timeout):
            calls.append(1)
            return {"error": {"code": 429, "message": "Rate limit exceeded: free-models-per-day"}}

        with pytest.raises(ProviderError) as info:
            self.model(poster).respond([Message("user", "u")], [])
        assert info.value.kind == "quota_exhausted" and len(calls) == 1

    def test_a_response_with_no_choices_is_malformed_not_a_silent_empty_turn(self) -> None:
        with pytest.raises(ProviderError) as info:
            self.model(lambda *a: {"id": "x"}).respond([Message("user", "u")], [])
        assert info.value.kind == "provider_malformed"
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_errors.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness.errors'`.

- [ ] **Step 3: Implement** `harness/errors.py`:

```python
"""The error taxonomy (spec §3.3): every way an episode can fail to produce a
scorable trajectory, named up front so "unexplained" can be counted.

* ``infra:*`` -- the provider or the network. ``transient`` (a per-minute rate
  limit, 5xx, a dropped connection) is retried; ``quota_exhausted`` (a daily cap,
  a spent credit) stops the run; ``request_rejected`` (too large for the tier, a
  4xx) and ``provider_malformed`` (not JSON, no choices) are logged and not
  retried.
* agent errors -- the model's own mistakes. Not here: they are
  ``ToolCall.error_class`` values in the trajectory, and they are scored.
* ``harness:*`` -- an exception from our own code. Always a bug. The runner
  assigns these.
* ``unknown:*`` -- anything else. The shakedown's exit bar is zero of them.

Provider wording is matched by pattern (checked 2026-09-27). That is brittle, so
``requests.jsonl`` keeps the first 500 characters of every error body, and these
patterns get refined from real bodies.

No imports from ``env``: ``env.models`` and ``env.loop`` both import this module.
"""

from __future__ import annotations

import json
import re

__all__ = ["INFRA_KINDS", "ProviderError", "classify_provider_failure", "classify_exception"]

INFRA_KINDS = ("transient", "quota_exhausted", "request_rejected", "provider_malformed")

_QUOTA = re.compile(
    r"per[- ]day|\bRPD\b|\bTPD\b|exceeded your monthly|included credits|insufficient credits|payment required",
    re.IGNORECASE,
)
_TOO_LARGE = re.compile(
    r"request too large|reduce (?:the length|your message)|context length|maximum context|too many tokens|prompt is too long",
    re.IGNORECASE,
)
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def classify_provider_failure(status: int | None, message: str, transient: bool = False) -> str:
    """Which infra kind a provider failure is. Order matters: a 429 can be a
    per-minute limit (wait and retry) or a daily one (stop), and only the body
    says which."""
    if transient:
        return "transient"
    text = message or ""
    if status == 402 or _QUOTA.search(text):
        return "quota_exhausted"
    if status == 413 or _TOO_LARGE.search(text):
        return "request_rejected"
    if status in _RETRYABLE_STATUS:
        return "transient"
    return "request_rejected"


class ProviderError(Exception):
    def __init__(
        self,
        message: str,
        status: int | None = None,
        retry_after: float | None = None,
        transient: bool = False,
        kind: str | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.transient = transient
        """A transport failure (timeout, dropped connection): worth retrying."""
        self.kind = kind or classify_provider_failure(status, message, transient)
        if self.kind not in INFRA_KINDS:
            raise ValueError(f"unknown kind {self.kind!r}; have {INFRA_KINDS}")

    @property
    def retryable(self) -> bool:
        return self.kind == "transient"


def classify_exception(err: BaseException) -> str:
    """The error class for an exception raised by a model adapter."""
    if isinstance(err, ProviderError):
        return f"infra:{err.kind}"
    if isinstance(err, json.JSONDecodeError):
        return "infra:provider_malformed"
    try:
        import requests
    except ImportError:  # pragma: no cover - requests is a dependency
        requests = None
    if requests is not None:
        if isinstance(err, requests.HTTPError):
            status = err.response.status_code if err.response is not None else None
            return f"infra:{classify_provider_failure(status, str(err))}"
        if isinstance(err, (requests.ConnectionError, requests.Timeout)):
            return "infra:transient"
    if isinstance(err, (ConnectionError, TimeoutError)):
        return "infra:transient"
    return f"unknown:{type(err).__name__}"
```

- [ ] **Step 4: Update `env/models.py`.**
  - Delete the `class ProviderError` block and add `from harness.errors import ProviderError` to the imports. Keep `"ProviderError"` in `__all__`.
  - Replace `_post_chat_with_requests` with:

```python
def _post_chat_with_requests(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    import requests

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    except (requests.Timeout, requests.ConnectionError) as err:
        raise ProviderError(f"transport failure: {err}", transient=True) from err
    if response.status_code >= 400:
        retry_after = response.headers.get("Retry-After")
        raise ProviderError(
            f"HTTP {response.status_code}: {response.text[:500]}",
            status=response.status_code,
            retry_after=float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else None,
        )
    try:
        return response.json()
    except ValueError as err:  # requests' JSONDecodeError is a ValueError
        raise ProviderError(f"response is not JSON: {response.text[:500]}", kind="provider_malformed") from err
```

  - In `OpenAICompatibleModel.respond`, replace `choice = (data.get("choices") or [{}])[0]` with:

```python
        choices = data.get("choices")
        if not choices:
            # Not an empty turn: treating it as one would charge the agent a
            # nudge and a step for the provider's failure.
            raise ProviderError(f"response has no choices: {json.dumps(data, default=str)[:500]}", kind="provider_malformed")
        choice = choices[0]
```

- [ ] **Step 5: Run the new and existing adapter tests to see them pass**

Run: `.venv/bin/pytest tests/test_errors.py tests/test_loop.py`
Expected: all pass. The existing `test_rate_limit_is_retried_then_succeeds`, `test_upstream_error_inside_a_200_body_is_retried`, `test_transport_timeout_is_retried` and `test_non_retryable_error_raises_and_the_loop_records_it` still hold.

- [ ] **Step 6: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/errors.py env/models.py tests/test_errors.py
git commit -m "Add the error taxonomy and classify provider failures (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: Trace schema v2 and classified episode failures

**Files:**
- Modify: `harness/trace.py`, `env/loop.py`
- Test: `tests/test_trace.py`, `tests/test_loop.py`

**Interfaces:**
- Consumes: `harness.errors.classify_exception`
- Produces:
  - `harness.trace.SCHEMA_VERSION == 2`
  - `LLMCall.finish_reason: str | None`
  - `Trajectory.error_class: str | None`
  - `Trajectory.scorable -> bool`, false only for `FATAL_ERROR`
  - `env.loop.prompt_hash(messages, tools) -> str`. This is the public rename of `_prompt_hash`, and it now hashes the full `ToolSpec.as_function()` of each tool.

- [ ] **Step 1: Write the failing tests.** Append to `tests/test_trace.py`, adding `from pathlib import Path` and `SCHEMA_VERSION` to its imports as needed:

```python
FIXTURE = Path(__file__).resolve().parent.parent / "experiments" / "results" / "smoke" / "2026-09-23-nemotron-3-super-herald.jsonl"


def test_a_schema_v1_trajectory_still_reads() -> None:
    [trajectory] = list(read_trajectories(FIXTURE))
    assert trajectory.schema_version == 1 and trajectory.error_class is None
    assert all(call.finish_reason is None for call in trajectory.llm_calls)


def test_new_trajectories_are_schema_v2() -> None:
    assert SCHEMA_VERSION == 2
    assert Trajectory(claim_id="c", run_id="r", config_hash="h").schema_version == 2


def test_only_fatal_errors_are_unscorable() -> None:
    assert not Trajectory(claim_id="c", run_id="r", config_hash="h", termination=Termination.FATAL_ERROR).scorable
    for termination in (Termination.SUBMITTED, Termination.STEP_BUDGET, Termination.TIMEOUT):
        assert Trajectory(claim_id="c", run_id="r", config_hash="h", termination=termination).scorable
```

Append to `tests/test_loop.py`:

```python
def test_finish_reason_is_recorded(env) -> None:
    response = ModelResponse(tool_calls=(ToolRequest("t1", "submit_verdict", {"verdict": "supported"}),),
                             model="scripted", finish_reason="tool_calls")
    trajectory = run(ScriptedModel([response]), env)
    assert trajectory.llm_calls[0].finish_reason == "tool_calls"


@pytest.mark.parametrize("error,error_class", [
    ("quota", "infra:quota_exhausted"),
    ("down", "infra:transient"),
    ("bug", "unknown:KeyError"),
])
def test_model_failures_are_classified_and_unscorable(env, error, error_class) -> None:
    from env.models import ProviderError

    errors = {
        "quota": ProviderError("HTTP 402: You have exceeded your monthly included credits", status=402),
        "down": ConnectionError("provider down"),
        "bug": KeyError("choices"),
    }

    class Broken:
        def respond(self, messages, tools, tool_choice=None):
            raise errors[error]

    trajectory = run(Broken(), env)
    assert trajectory.termination == Termination.FATAL_ERROR
    assert trajectory.error_class == error_class and not trajectory.scorable


def test_prompt_hash_covers_tool_schemas_not_just_names() -> None:
    from env.loop import prompt_hash
    from env.tools import ToolSpec

    messages = [Message("user", "u")]
    before = [ToolSpec("query", "Run one query.", {"type": "object"})]
    after = [ToolSpec("query", "Run one query. Capped at 50 rows.", {"type": "object"})]
    assert prompt_hash(messages, before) != prompt_hash(messages, after)
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_trace.py tests/test_loop.py`
Expected: FAIL. `SCHEMA_VERSION` is 1, `finish_reason` and `error_class` don't exist yet, and there's no `prompt_hash` to import.

- [ ] **Step 3: Implement the trace changes.** In `harness/trace.py`:
  - Set `SCHEMA_VERSION = 2`, and add this line to the comment above it: `# v2 (2026-09-27): LLMCall.finish_reason, Trajectory.error_class. v1 lines still read; the new fields default to None.`
  - In `LLMCall`, add after `provider_fingerprint`:

```python
    finish_reason: str | None = None
    """Why the provider stopped: "tool_calls", "stop", or "length" (the output cap
    cut the answer off -- counted as ``agent:output_truncated`` in the report)."""
```

  - In `Trajectory`, add after `error`:

```python
    error_class: str | None = None
    """For a ``fatal_error`` ending: what failed, per ``harness.errors``
    (``infra:*`` or ``unknown:*``)."""

    @property
    def scorable(self) -> bool:
        """Whether the episode says something about the model. A fatal error says
        something about the provider or the harness instead, so the runner keeps
        it out of ``trajectories.jsonl`` (spec R4)."""
        return self.termination != Termination.FATAL_ERROR
```

- [ ] **Step 4: Implement the loop changes.** In `env/loop.py`:
  - Add `from harness.errors import classify_exception`, and add `"prompt_hash"` to `__all__`.
  - Replace `_prompt_hash` with:

```python
def prompt_hash(messages: Sequence[Message], tools: Sequence[ToolSpec]) -> str:
    """Hash of what the model is shown: the conversation and the full tool specs.
    Specs, not just names: a changed description or schema is a changed prompt,
    and the response cache keys on the same view."""
    payload = {"messages": [m.canonical() for m in messages], "tools": [t.as_function() for t in tools]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class _Fatal:
    error_class: str
    error: str
```

  - In `run_episode`, change `finish` and the model call in `turn` as below. The rest of `turn` stays as it is.

```python
    def finish(termination: Termination, fatal: _Fatal | None = None) -> Trajectory:
        return Trajectory(
            claim_id=task.claim_id,
            run_id=run_id,
            config_hash=config_hash,
            replicate_index=replicate_index,
            tool_calls=tuple(state.tool_calls),
            llm_calls=tuple(state.llm_calls),
            verdict=state.verdict,
            termination=termination,
            error=fatal.error if fatal else None,
            error_class=fatal.error_class if fatal else None,
        )

    def turn(step: int, offered: tuple[str, ...] | None, force: bool = False) -> bool | _Fatal:
        """One model turn. True when a verdict was accepted; a _Fatal on a model failure."""
        tools = env.specs(offered)
        digest = prompt_hash(state.messages, tools)
        t0 = time.perf_counter()
        try:
            if force:
                response = model.respond(state.messages, tools, tool_choice="required")
            else:
                response = model.respond(state.messages, tools)
        except Exception as err:  # the model is outside our control; its failure is data
            return _Fatal(classify_exception(err), f"{type(err).__name__}: {err}")
        state.llm_calls.append(LLMCall(
            step=step, model=response.model or "unknown", prompt_hash=digest,
            tokens_in=response.tokens_in, tokens_out=response.tokens_out, cost_usd=response.cost_usd,
            latency_ms=(time.perf_counter() - t0) * 1000, cached=response.cached,
            response_id=response.response_id, provider_fingerprint=response.provider_fingerprint,
            finish_reason=response.finish_reason,
        ))
        # ... unchanged from here: append the assistant message, nudge, run the tool calls.
```

  - Change both `if isinstance(outcome, str): return finish(Termination.FATAL_ERROR, outcome)` checks (in the step loop and the forced loop) to `if isinstance(outcome, _Fatal): return finish(Termination.FATAL_ERROR, outcome)`.

- [ ] **Step 5: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_trace.py tests/test_loop.py tests/test_scoring_purity.py`
Expected: all pass.

- [ ] **Step 6: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/trace.py env/loop.py tests/test_trace.py tests/test_loop.py
git commit -m "Add trace schema v2 with classified episode failures (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 7: Hugging Face preset and the Ollama context window (R10, R11)

**Files:**
- Modify: `env/models.py`
- Create: `tests/test_adapters.py`

**Interfaces:**
- Produces:
  - `PROVIDERS["huggingface"]`: base URL `https://router.huggingface.co/v1`, key from `HF_TOKEN`
  - `OllamaModel(..., num_ctx: int | None = None)`. It sends `options.num_ctx`, maps `done_reason` to `finish_reason`, and raises `ProviderError(kind="request_rejected")` when the estimated prompt exceeds 0.8 × `num_ctx`.
  - `env.models.estimate_tokens(payload: Mapping) -> int`, about 4 characters per token over the request JSON

- [ ] **Step 1: Write the failing tests** in `tests/test_adapters.py`:

```python
"""Provider presets and the local adapter's context handling."""

from __future__ import annotations

import pytest

from env.loop import Message
from env.models import OllamaModel, OpenAICompatibleModel, ProviderError, estimate_tokens


def test_huggingface_preset_reads_hf_token(monkeypatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf_test")
    model = OpenAICompatibleModel("openai/gpt-oss-120b:cerebras", provider="huggingface")
    assert model.base_url == "https://router.huggingface.co/v1"
    assert model.api_key == "hf_test"


def test_huggingface_without_a_token_is_a_clear_error(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    with pytest.raises(ValueError, match="HF_TOKEN"):
        OpenAICompatibleModel("openai/gpt-oss-120b", provider="huggingface")


def test_ollama_sends_num_ctx_and_reads_done_reason() -> None:
    sent = {}

    def fake(url, payload, timeout):
        sent.update(payload)
        return {"model": "llama3.2:3b", "message": {"content": "hi"}, "done_reason": "length"}

    response = OllamaModel("llama3.2:3b", num_ctx=16384, post_json=fake).respond([Message("user", "u")], [])
    assert sent["options"]["num_ctx"] == 16384
    assert response.finish_reason == "length"


def test_ollama_refuses_a_prompt_it_would_truncate_silently() -> None:
    calls = []
    model = OllamaModel("llama3.2:3b", num_ctx=1000, post_json=lambda *a: calls.append(a))
    with pytest.raises(ProviderError) as info:
        model.respond([Message("user", "x" * 5000)], [])
    assert info.value.kind == "request_rejected" and not calls


def test_estimate_is_about_four_characters_a_token() -> None:
    assert estimate_tokens({"a": "x" * 400}) == len('{"a":"' + "x" * 400 + '"}') // 4
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_adapters.py`
Expected: FAIL with `ImportError: cannot import name 'estimate_tokens'`.

- [ ] **Step 3: Implement.** In `env/models.py`:
  - Change the `collections.abc` import to `from collections.abc import Callable, Mapping, Sequence`, and add `"estimate_tokens"` to `__all__`.
  - Add this function above `class ScriptedModel`:

```python
def estimate_tokens(payload: Mapping[str, Any]) -> int:
    """About 4 characters per token over the whole request JSON -- tool schemas
    included, since they are sent every turn. Rough: used to refuse requests that
    cannot fit, never for billing. Each caller picks its own margin."""
    return len(json.dumps(payload, separators=(",", ":"), default=str)) // 4
```

  - Replace the `OllamaModel` class with:

```python
@dataclass
class OllamaModel:
    """A local model served by Ollama, with native tool calling.

    ``model`` is the Ollama tag (e.g. ``qwen2.5:7b``). Pin it for a real run with
    the tag's digest (RunConfig.model_digest), since tags are repointed.
    """

    model: str
    base_url: str = "http://localhost:11434"
    temperature: float = 0.0
    seed: int | None = 0
    timeout_s: float = 300.0
    num_ctx: int | None = None
    """The context window Ollama allocates. Unset, Ollama uses its small default
    and drops the start of a longer conversation without any error, so a real
    run sets it (RunConfig.context_window)."""
    post_json: Callable[[str, dict[str, Any], float], dict[str, Any]] = _post_json_with_requests

    def _messages(self, messages: Sequence[Message]) -> list[dict[str, Any]]:
        out = []
        for m in messages:
            item: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_calls:
                item["tool_calls"] = [{"function": {"name": t.name, "arguments": t.arguments}} for t in m.tool_calls]
            if m.role == "tool" and m.name:
                item["tool_name"] = m.name
            out.append(item)
        return out

    def respond(self, messages: Sequence[Message], tools: Sequence[ToolSpec], tool_choice: str | None = None) -> ModelResponse:
        # Ollama has no tool_choice; the forced turn relies on the prompt alone.
        options: dict[str, Any] = {"temperature": self.temperature}
        if self.seed is not None:
            options["seed"] = self.seed
        if self.num_ctx is not None:
            options["num_ctx"] = self.num_ctx
        payload = {
            "model": self.model,
            "messages": self._messages(messages),
            "tools": [t.as_function() for t in tools],
            "stream": False,
            "options": options,
        }
        if self.num_ctx is not None:
            estimate = estimate_tokens(payload)
            # 0.8: the estimate is rough, and the reply needs room too.
            if estimate > 0.8 * self.num_ctx:
                raise ProviderError(
                    f"prompt of about {estimate} tokens does not fit num_ctx={self.num_ctx} with headroom; "
                    "Ollama would truncate it silently",
                    kind="request_rejected",
                )
        data = self.post_json(f"{self.base_url}/api/chat", payload, self.timeout_s)
        message = data.get("message", {})
        calls = []
        for call in message.get("tool_calls") or []:
            fn = call.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):  # some models return a JSON string
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"_unparsed": args}
            calls.append(ToolRequest(id=call.get("id") or uuid.uuid4().hex[:8], name=fn.get("name", ""), arguments=args))
        return ModelResponse(
            content=message.get("content", "") or "",
            tool_calls=tuple(calls),
            model=data.get("model", self.model),
            tokens_in=int(data.get("prompt_eval_count") or 0),
            tokens_out=int(data.get("eval_count") or 0),
            cost_usd=0.0,
            response_id=data.get("created_at"),
            finish_reason=data.get("done_reason"),
        )
```

  - Add this entry to `PROVIDERS`, after `"groq"`:

```python
    # Hugging Face's router: one token, many hosts. Choose a host with a suffix,
    # e.g. "openai/gpt-oss-120b:cerebras". Free accounts get $0.10 of credit a
    # month and are then refused (HTTP 402), not billed.
    "huggingface": {"base_url": "https://router.huggingface.co/v1", "key_env": "HF_TOKEN"},
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_adapters.py tests/test_loop.py`
Expected: all pass. The existing `TestOllamaAdapter` still sees `options == {"temperature": 0.0, "seed": 0}`, because `num_ctx` is unset there.

- [ ] **Step 5: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add env/models.py tests/test_adapters.py
git commit -m "Add the Hugging Face preset and the Ollama context window (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 8: Failpoints and the response cache (R7)

**Files:**
- Create: `harness/failpoints.py`, `harness/cache.py`, `tests/test_failpoints.py`, `tests/test_cache.py`

**Interfaces:**
- Consumes: `env.loop.Message`, `ModelResponse`, `ToolRequest` and `Model`; `env.tools.ToolSpec`; `harness.config.canonical_json` and `sha256_of`
- Produces:
  - `harness.failpoints.hit(name: str) -> None`, reading `HARNESS_FAILPOINT=<name>:<n>`
  - `harness.failpoints.POINTS = ("response_received", "cache_committed", "trajectory_written")`
  - `harness.cache.CURRENT_KEY: ContextVar[str | None]`
  - `cache_key(identity: Mapping, messages, tools, tool_choice, replicate_index) -> str`
  - `ResponseCache(path)`, with `.get(key) -> ModelResponse | None` (returned with `cached=True`), `.put(key, response)` (the first write wins), `len()` and `.close()`
  - `CachedModel(inner, cache, identity, replicate_index=None)`, which implements `Model` and has `.hits` and `.misses`

- [ ] **Step 1: Write the failing tests.** Create `tests/test_failpoints.py`:

```python
"""Failpoints: SIGKILL on the n-th hit of a named point, and nothing otherwise."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

CODE = "from harness import failpoints\nfor _ in range(3):\n    failpoints.hit('x')\nprint('survived')"


def child(spec: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HARNESS_FAILPOINT"}
    if spec:
        env["HARNESS_FAILPOINT"] = spec
    return subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=60)


def test_kills_on_the_nth_hit() -> None:
    result = child("x:2")
    assert result.returncode == -signal.SIGKILL and "survived" not in result.stdout


def test_other_points_and_unset_do_nothing() -> None:
    assert "survived" in child("y:1").stdout
    assert "survived" in child("x:5").stdout
    assert "survived" in child(None).stdout
```

Create `tests/test_cache.py`:

```python
"""The response cache: write-through, keyed on everything the model sees."""

from __future__ import annotations

from dataclasses import replace

import pytest

from env.loop import Message, ModelResponse, ToolRequest
from env.models import ScriptedModel
from env.tools import ToolSpec
from harness.cache import CURRENT_KEY, CachedModel, ResponseCache, cache_key

IDENTITY = {"provider": "openrouter", "model": "m:free", "temperature": 0.0}
MESSAGES = [Message("system", "s"), Message("user", "u")]
TOOLS = [ToolSpec("query", "Run one query.", {"type": "object", "properties": {"sql": {"type": "string"}}})]
RESPONSE = ModelResponse(
    tool_calls=(ToolRequest("c1", "query", {"sql": "SELECT 1", "nested": {"a": [1, 2]}}),),
    model="m", tokens_in=10, tokens_out=2, response_id="gen-1", finish_reason="tool_calls",
)


@pytest.fixture
def cache(tmp_path):
    c = ResponseCache(tmp_path / "responses.sqlite")
    yield c
    c.close()


def test_a_miss_calls_the_model_and_a_hit_does_not(cache) -> None:
    inner = ScriptedModel([RESPONSE])
    model = CachedModel(inner, cache, IDENTITY)
    first = model.respond(MESSAGES, TOOLS)
    second = model.respond(MESSAGES, TOOLS)
    assert len(inner.seen) == 1
    assert first.cached is False and second.cached is True
    assert replace(second, cached=False) == first
    assert (model.hits, model.misses) == (1, 1)


def test_entries_survive_reopening(tmp_path) -> None:
    path = tmp_path / "responses.sqlite"
    first = ResponseCache(path)
    CachedModel(ScriptedModel([RESPONSE]), first, IDENTITY).respond(MESSAGES, TOOLS)
    first.close()
    second, inner = ResponseCache(path), ScriptedModel([])
    assert CachedModel(inner, second, IDENTITY).respond(MESSAGES, TOOLS).cached and not inner.seen
    second.close()


@pytest.mark.parametrize("change", ["identity", "messages", "tools", "tool_choice"])
def test_the_key_changes_with_every_input(change) -> None:
    base = dict(identity=IDENTITY, messages=MESSAGES, tools=TOOLS, tool_choice=None, replicate_index=None)
    changed = dict(base)
    changed[change] = {
        "identity": {**IDENTITY, "temperature": 0.7},
        "messages": MESSAGES + [Message("user", "more")],
        "tools": [ToolSpec("query", "Run one query. Capped.", TOOLS[0].parameters)],
        "tool_choice": "required",
    }[change]
    assert cache_key(**base) != cache_key(**changed)


def test_replicate_index_separates_entries(cache) -> None:
    inner = ScriptedModel([RESPONSE, replace(RESPONSE, response_id="gen-2")])
    CachedModel(inner, cache, IDENTITY, replicate_index=0).respond(MESSAGES, TOOLS)
    CachedModel(inner, cache, IDENTITY, replicate_index=1).respond(MESSAGES, TOOLS)
    assert len(inner.seen) == 2 and len(cache) == 2


def test_the_first_write_wins(cache) -> None:
    cache.put("k", RESPONSE)
    cache.put("k", replace(RESPONSE, response_id="other"))
    assert cache.get("k").response_id == "gen-1"


def test_the_inner_model_sees_the_key_in_flight(cache) -> None:
    seen = []

    class Spy:
        def respond(self, messages, tools, tool_choice=None):
            seen.append(CURRENT_KEY.get())
            return RESPONSE

    CachedModel(Spy(), cache, IDENTITY).respond(MESSAGES, TOOLS)
    assert seen == [cache_key(IDENTITY, MESSAGES, TOOLS, None, None)]
    assert CURRENT_KEY.get() is None


def test_two_processes_can_share_the_cache(tmp_path) -> None:
    """Stage 3 (local) and Stage 4 (hosted) run as separate processes on one file."""
    a, b = ResponseCache(tmp_path / "r.sqlite"), ResponseCache(tmp_path / "r.sqlite")
    a.put("k1", RESPONSE)
    b.put("k2", RESPONSE)
    assert a.get("k2") is not None and b.get("k1") is not None
    a.close()
    b.close()
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_failpoints.py tests/test_cache.py`
Expected: FAIL. The failpoints child exits 1 with `ModuleNotFoundError`, and the cache tests don't import.

- [ ] **Step 3: Implement** `harness/failpoints.py`:

```python
"""Named points where a test can kill the process, to prove that a resume pays
at most once per kill.

    HARNESS_FAILPOINT=cache_committed:3 python ...   # SIGKILL on the 3rd hit

Unset -- always, outside tests -- it costs one environment lookup. SIGKILL rather
than an exception: nothing gets to clean up, which is what a crash, an OOM kill
or a closed laptop lid looks like.
"""

from __future__ import annotations

import os
import signal
from collections import Counter

__all__ = ["POINTS", "hit"]

POINTS = ("response_received", "cache_committed", "trajectory_written")
_hits: Counter[str] = Counter()


def hit(name: str) -> None:
    spec = os.environ.get("HARNESS_FAILPOINT")
    if not spec:
        return
    target, _, count = spec.partition(":")
    if target != name:
        return
    _hits[name] += 1
    if _hits[name] == int(count or 1):
        os.kill(os.getpid(), signal.SIGKILL)
```

- [ ] **Step 4: Implement** `harness/cache.py`:

```python
"""Response cache: never pay twice for the same model call.

Write-through: a response is committed before the loop acts on it, so a kill
after that point loses nothing that was paid for. A kill *before* the commit --
the response has arrived but is not yet written -- costs that one request again
on resume; no harness can do better (spec §4, Stage 1).

The key is everything that decides the answer: provider, model, sampling
params, ``tool_choice``, the full conversation and the full tool specs. When the
cache is bypassed for variance runs, the replicate index joins the key, so each
replicate gets its own entries and a resumed replicate still finds its own.
Without that, five "independent" runs replay the first and report a standard
deviation of 0.

One SQLite file in WAL mode, shared by concurrent runs and processes.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from env.loop import Message, Model, ModelResponse, ToolRequest
from env.tools import ToolSpec
from harness import failpoints
from harness.config import canonical_json, sha256_of

__all__ = ["CURRENT_KEY", "cache_key", "ResponseCache", "CachedModel"]

CURRENT_KEY: ContextVar[str | None] = ContextVar("harness_cache_current_key", default=None)
"""The cache key of the model call in flight, so the request log can tie every
HTTP request to the call it served."""


def cache_key(
    identity: Mapping[str, Any],
    messages: Sequence[Message],
    tools: Sequence[ToolSpec],
    tool_choice: str | None,
    replicate_index: int | None,
) -> str:
    return sha256_of(canonical_json({
        "identity": dict(identity),
        "tool_choice": tool_choice,
        "messages": [m.canonical() for m in messages],
        "tools": [t.as_function() for t in tools],
        "replicate_index": replicate_index,
    }))


def _dump(response: ModelResponse) -> str:
    payload = asdict(response)
    payload.pop("cached")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _load(text: str) -> ModelResponse:
    payload = json.loads(text)
    payload["tool_calls"] = tuple(ToolRequest(**call) for call in payload["tool_calls"])
    return ModelResponse(**payload, cached=True)


class ResponseCache:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # Autocommit (isolation_level=None): each put is durable when it returns.
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30.0)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS responses ("
            "key TEXT PRIMARY KEY, response TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )

    def get(self, key: str) -> ModelResponse | None:
        with self._lock:
            row = self._conn.execute("SELECT response FROM responses WHERE key = ?", (key,)).fetchone()
        return _load(row[0]) if row else None

    def put(self, key: str, response: ModelResponse) -> None:
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO responses (key, response) VALUES (?, ?)", (key, _dump(response)))

    def __len__(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT count(*) FROM responses").fetchone()[0]

    def close(self) -> None:
        self._conn.close()


@dataclass
class CachedModel:
    """Wraps any Model. Hits never reach the provider."""

    inner: Model
    cache: ResponseCache
    identity: Mapping[str, Any]
    replicate_index: int | None = None
    """Set only when the cache is bypassed for variance runs (see the module docstring)."""
    hits: int = field(default=0, init=False)
    misses: int = field(default=0, init=False)

    def respond(self, messages: Sequence[Message], tools: Sequence[ToolSpec], tool_choice: str | None = None) -> ModelResponse:
        key = cache_key(self.identity, messages, tools, tool_choice, self.replicate_index)
        hit = self.cache.get(key)
        if hit is not None:
            self.hits += 1
            return hit
        token = CURRENT_KEY.set(key)
        try:
            response = self.inner.respond(messages, tools, tool_choice=tool_choice)
        finally:
            CURRENT_KEY.reset(token)
        self.cache.put(key, replace(response, cached=False))
        failpoints.hit("cache_committed")
        self.misses += 1
        return response
```

- [ ] **Step 5: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_failpoints.py tests/test_cache.py`
Expected: 2 + 10 passed.

- [ ] **Step 6: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/failpoints.py harness/cache.py tests/test_failpoints.py tests/test_cache.py
git commit -m "Add failpoints and the write-through response cache (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 9: Request log and quota gate (R5, R6)

**Files:**
- Create: `harness/runlog.py`, `harness/quota.py`, `harness/provider_limits.toml`, `tests/test_runlog.py`, `tests/test_quota.py`

**Interfaces:**
- Consumes: `env.models.estimate_tokens`, `harness.cache.CURRENT_KEY`, `harness.errors.*`, `harness.failpoints.hit`
- Produces:
  - `harness.runlog.JsonlLog(path)`, with `.write(record: dict)` and `.read() -> Iterator[dict]` (a torn final line is dropped)
  - `truncate_torn_tail(path) -> bool`
  - `instrument(post, *, log: JsonlLog, provider: str, model: str, gate: QuotaGate | None = None) -> Callable`. It wraps either `post_chat(url, payload, headers, timeout)` or `post_json(url, payload, timeout)`. Each record carries `ts`, `provider`, `model`, `cache_key`, `est_tokens`, `outcome` (`ok`, `error` or `not_sent`), `status`, `error_class`, `body_head`, `latency_ms`, `tokens_in` and `tokens_out`.
  - `duplicate_fetches(path) -> dict[str, int]`
  - `harness.quota.Limits(rpm, rpd, tpm, tpd, max_requests, shared)`
  - `load_limits(provider, model, path=LIMITS_PATH) -> Limits`
  - `QuotaGate(limits, state_path, *, run_requests=0, clock=time.time, sleep=time.sleep)`, with `.before_request(est_tokens)` (raises `ProviderError` or waits) and `.record(tokens)`

- [ ] **Step 1: Write the failing tests.** Create `tests/test_quota.py`:

```python
"""The quota gate: refuse what can never be sent, stop on a spent day, wait out a minute."""

from __future__ import annotations

import json

import pytest

from harness.errors import ProviderError
from harness.quota import Limits, QuotaGate, load_limits


class Clock:
    def __init__(self, t: float = 1_790_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def gate(tmp_path, clock, **limits) -> QuotaGate:
    return QuotaGate(Limits(**limits), tmp_path / "q.json", clock=clock, sleep=clock.sleep)


def test_a_request_larger_than_the_minute_cap_is_never_sent(tmp_path) -> None:
    with pytest.raises(ProviderError) as info:
        gate(tmp_path, Clock(), tpm=8000).before_request(9000)
    assert info.value.kind == "request_rejected"


def test_a_spent_daily_request_quota_stops_with_the_reset_time(tmp_path) -> None:
    g = gate(tmp_path, Clock(), rpd=2)
    for _ in range(2):
        g.before_request(10)
        g.record(10)
    with pytest.raises(ProviderError, match="resets") as info:
        g.before_request(10)
    assert info.value.kind == "quota_exhausted"


def test_daily_counts_survive_a_restart_the_same_day_and_reset_the_next(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpd=1)
    g.before_request(1)
    g.record(1)
    with pytest.raises(ProviderError):
        gate(tmp_path, clock, rpd=1).before_request(1)
    clock.t += 86400
    gate(tmp_path, clock, rpd=1).before_request(1)


def test_the_daily_token_quota(tmp_path) -> None:
    g = gate(tmp_path, Clock(), tpd=100)
    g.before_request(60)
    g.record(60)
    with pytest.raises(ProviderError):
        g.before_request(50)


def test_a_per_minute_limit_waits_instead_of_failing(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpm=2)
    for _ in range(2):
        g.before_request(1)
        g.record(1)
    start = clock.t
    g.before_request(1)
    assert clock.t - start >= 60


def test_the_run_budget(tmp_path) -> None:
    g = QuotaGate(Limits(max_requests=3), tmp_path / "q.json", run_requests=3, clock=Clock())
    with pytest.raises(ProviderError) as info:
        g.before_request(1)
    assert info.value.kind == "quota_exhausted"


def test_state_is_written_atomically_and_a_corrupt_file_says_what_to_do(tmp_path) -> None:
    clock = Clock()
    g = gate(tmp_path, clock, rpd=10)
    g.before_request(1)
    g.record(1)
    assert json.loads((tmp_path / "q.json").read_text())["requests"] == 1
    assert not list(tmp_path.glob("*.tmp"))
    (tmp_path / "q.json").write_text('{"day": "2026-')
    with pytest.raises(ValueError, match="delete it"):
        gate(tmp_path, clock, rpd=10)


def test_the_committed_limits_parse() -> None:
    assert load_limits("groq", "openai/gpt-oss-20b") == Limits(rpm=30, rpd=1000, tpm=8000, tpd=200000)
    assert load_limits("openrouter", "anything:free") == Limits(rpm=20, rpd=50, shared=True)
    assert load_limits("ollama", "llama3.2:3b") == Limits()


def test_per_model_overrides_and_typos(tmp_path) -> None:
    path = tmp_path / "limits.toml"
    path.write_text('[p]\nrpm = 10\n[p."big-model"]\nrpm = 2\n[x]\nrpmm = 1\n')
    assert load_limits("p", "big-model", path).rpm == 2
    assert load_limits("p", "other", path).rpm == 10
    with pytest.raises(TypeError):
        load_limits("x", "m", path)
```

Create `tests/test_runlog.py`:

```python
"""The request log: every HTTP request, classified, tied to its cache key."""

from __future__ import annotations

import pytest

from harness.cache import CURRENT_KEY
from harness.errors import ProviderError
from harness.quota import Limits, QuotaGate
from harness.runlog import JsonlLog, duplicate_fetches, instrument, truncate_torn_tail

OK = {"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


def replaying(*replies):
    queue = list(replies)

    def post(url, payload, *rest):
        reply = queue.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    return post


def test_truncate_torn_tail(tmp_path) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text('{"a":1}\n{"b":')
    assert truncate_torn_tail(path) and path.read_text() == '{"a":1}\n'
    assert not truncate_torn_tail(path)


def test_read_drops_only_a_torn_final_line(tmp_path) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text('{"a":1}\n{"b":')
    assert list(JsonlLog(path).read()) == [{"a": 1}]
    path.write_text('{"a":1}\n{"b":\n{"c":3}\n')
    with pytest.raises(ValueError):
        list(JsonlLog(path).read())


def test_ok_and_failed_requests_are_logged(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    wrapped = instrument(replaying(ProviderError("HTTP 503: overloaded", status=503), OK), log=log, provider="openrouter", model="m")
    with pytest.raises(ProviderError):
        wrapped("u", {"messages": []}, {}, 1.0)
    wrapped("u", {"messages": []}, {}, 1.0)
    first, second = log.read()
    assert (first["outcome"], first["status"], first["error_class"]) == ("error", 503, "infra:transient")
    assert "overloaded" in first["body_head"]
    assert (second["outcome"], second["tokens_in"], second["tokens_out"]) == ("ok", 7, 3)


def test_an_embedded_error_and_a_missing_choices_are_errors(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    wrapped = instrument(replaying({"error": {"code": 502, "message": "upstream"}}, {"id": "x"}), log=log, provider="openrouter", model="m")
    wrapped("u", {}, {}, 1.0)
    wrapped("u", {}, {}, 1.0)
    embedded, empty = log.read()
    assert (embedded["outcome"], embedded["error_class"]) == ("error", "infra:transient")
    assert (empty["outcome"], empty["error_class"]) == ("error", "infra:provider_malformed")


def test_a_gate_refusal_is_logged_and_never_sent(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    sent = []
    wrapped = instrument(lambda *a: sent.append(a), log=log, provider="groq", model="m",
                         gate=QuotaGate(Limits(tpm=1), tmp_path / "q.json"))
    with pytest.raises(ProviderError):
        wrapped("u", {"messages": ["x" * 100]}, {}, 1.0)
    assert not sent
    assert next(log.read())["outcome"] == "not_sent"


def test_the_cache_key_in_flight_is_logged(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    token = CURRENT_KEY.set("k1")
    try:
        instrument(replaying(OK), log=log, provider="openrouter", model="m")("u", {}, {}, 1.0)
    finally:
        CURRENT_KEY.reset(token)
    assert next(log.read())["cache_key"] == "k1"


def test_the_ollama_signature_works(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    reply = {"message": {"content": ""}, "prompt_eval_count": 5, "eval_count": 1}
    instrument(lambda url, payload, timeout: reply, log=log, provider="ollama", model="llama3.2:3b")("u", {}, 30.0)
    record = next(log.read())
    assert (record["outcome"], record["tokens_in"], record["tokens_out"]) == ("ok", 5, 1)


def test_duplicate_fetches_count_only_successful_requests(tmp_path) -> None:
    log = JsonlLog(tmp_path / "requests.jsonl")
    for key, outcome in (("k1", "ok"), ("k1", "ok"), ("k2", "error"), ("k2", "ok"), (None, "ok"), (None, "ok")):
        log.write({"cache_key": key, "outcome": outcome})
    assert duplicate_fetches(tmp_path / "requests.jsonl") == {"k1": 2}
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_quota.py tests/test_runlog.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness.quota'`.

- [ ] **Step 3: Implement** `harness/provider_limits.toml`:

```toml
# Free-tier limits, checked 2026-09-27. Providers change these without notice:
# re-check before relying on them, and date any change here.
#
# rpm / rpd: requests per minute / per UTC day. tpm / tpd: tokens, likewise.
# max_requests: a cap per run, across resumes (a budget, e.g. a monthly credit).
# shared = true: the daily counts are per provider, not per model (account-wide quotas).
# A per-model override is a sub-table: [groq."openai/gpt-oss-20b"].

[openrouter]            # ":free" models, no purchased credit; 50 a day is account-wide
rpm = 20
rpd = 50
shared = true

[groq]                  # free tier, per model
rpm = 30
rpd = 1000
tpm = 8000
tpd = 200000

[huggingface]           # $0.10 of credit a month, then HTTP 402; about 50 requests of gpt-oss-120b
max_requests = 50

[ollama]                # local: no limits
```

- [ ] **Step 4: Implement** `harness/quota.py`:

```python
"""Declared provider limits, checked before a request is sent (spec R6).

The provider enforces its limits anyway. Checking first means a request that can
never succeed is not sent (an 8K-tokens-a-minute tier cannot take a 9K-token
prompt, ever), a spent day stops the run cleanly instead of failing claim after
claim, and a per-minute limit is waited out instead of burning retries.

Limits live in ``provider_limits.toml``, dated. Daily counts persist in a small
JSON file per provider (or per provider and model), written atomically, so a
restart the same day remembers what was spent. Days are UTC.
"""

from __future__ import annotations

import json
import os
import threading
import time
import tomllib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from harness.errors import ProviderError

__all__ = ["LIMITS_PATH", "Limits", "load_limits", "QuotaGate"]

LIMITS_PATH = Path(__file__).resolve().parent / "provider_limits.toml"


@dataclass(frozen=True)
class Limits:
    rpm: int | None = None
    rpd: int | None = None
    tpm: int | None = None
    tpd: int | None = None
    max_requests: int | None = None
    """Per run, across resumes."""
    shared: bool = False
    """Daily counts are account-wide (per provider), not per model."""


def load_limits(provider: str, model: str, path: str | Path = LIMITS_PATH) -> Limits:
    table = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    section: dict[str, Any] = dict(table.get(provider, {}))
    override = section.get(model) if isinstance(section.get(model), dict) else {}
    base = {k: v for k, v in section.items() if not isinstance(v, dict)}
    return Limits(**{**base, **override})  # an unknown key is a TypeError: a typo, caught


def _utc_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).date().isoformat()


def _next_utc_midnight(ts: float) -> str:
    return f"{(datetime.fromtimestamp(ts, timezone.utc).date() + timedelta(days=1)).isoformat()}T00:00Z"


class QuotaGate:
    def __init__(
        self,
        limits: Limits,
        state_path: str | Path,
        *,
        run_requests: int = 0,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.limits = limits
        self.state_path = Path(state_path)
        self.run_requests = run_requests
        self.clock, self.sleep = clock, sleep
        self._lock = threading.Lock()
        self._window: deque[tuple[float, int]] = deque()
        self._state = self._load()

    def _fresh(self) -> dict[str, Any]:
        return {"day": _utc_day(self.clock()), "requests": 0, "tokens": 0}

    def _load(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return self._fresh()
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as err:
            raise ValueError(
                f"{self.state_path} is unreadable ({err}). It only holds today's request "
                "counts: delete it to start today's count from zero."
            ) from err
        return state if state.get("day") == _utc_day(self.clock()) else self._fresh()

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.state_path)  # atomic: a kill leaves the old file or the new one

    def before_request(self, est_tokens: int) -> None:
        limits = self.limits
        with self._lock:
            now = self.clock()
            if self._state["day"] != _utc_day(now):
                self._state = self._fresh()
            if limits.tpm is not None and est_tokens > limits.tpm:
                raise ProviderError(
                    f"request of about {est_tokens} tokens exceeds this tier's {limits.tpm} tokens a minute; "
                    "it can never be sent here",
                    kind="request_rejected",
                )
            if limits.max_requests is not None and self.run_requests >= limits.max_requests:
                raise ProviderError(f"run budget of {limits.max_requests} requests used", kind="quota_exhausted")
            if limits.rpd is not None and self._state["requests"] >= limits.rpd:
                raise ProviderError(
                    f"daily quota of {limits.rpd} requests used; resets {_next_utc_midnight(now)}", kind="quota_exhausted"
                )
            if limits.tpd is not None and self._state["tokens"] + est_tokens > limits.tpd:
                raise ProviderError(
                    f"daily quota of {limits.tpd} tokens would be exceeded; resets {_next_utc_midnight(now)}",
                    kind="quota_exhausted",
                )
            while True:
                now = self.clock()
                while self._window and now - self._window[0][0] >= 60:
                    self._window.popleft()
                rpm_ok = limits.rpm is None or len(self._window) < limits.rpm
                tpm_ok = limits.tpm is None or sum(t for _, t in self._window) + est_tokens <= limits.tpm
                if rpm_ok and tpm_ok:
                    return
                self.sleep(max(0.5, 60 - (now - self._window[0][0])))

    def record(self, tokens: int) -> None:
        with self._lock:
            self._window.append((self.clock(), tokens))
            self._state["requests"] += 1
            self._state["tokens"] += tokens
            self.run_requests += 1
            self._save()
```

- [ ] **Step 5: Implement** `harness/runlog.py`:

```python
"""A run's operational logs: every HTTP request, and every episode that did not
end as a scorable trajectory. They are the evidence for the error taxonomy and
for the duplicate check, and are kept apart from the trace, which holds only
what is scored.

Append-only JSONL, flushed per line, read back tolerating a torn final line (a
kill mid-write). ``truncate_torn_tail`` repairs that tail before a resumed run
appends; without it the next record would be glued onto the fragment and the
file would stop parsing.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from env.models import estimate_tokens
from harness import failpoints
from harness.cache import CURRENT_KEY
from harness.errors import ProviderError, classify_exception, classify_provider_failure
from harness.quota import QuotaGate

__all__ = ["JsonlLog", "truncate_torn_tail", "instrument", "duplicate_fetches"]


def truncate_torn_tail(path: str | Path) -> bool:
    """Cut a partial final line left by a kill. Returns whether anything was cut."""
    file = Path(path)
    if not file.exists():
        return False
    data = file.read_bytes()
    if not data or data.endswith(b"\n"):
        return False
    with file.open("r+b") as handle:
        handle.truncate(data.rfind(b"\n") + 1)
    return True


class JsonlLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()

    def read(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            return
        lines = self.path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                if index == len(lines) - 1:
                    return  # torn tail from a kill
                raise


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def instrument(
    post: Callable[..., dict[str, Any]],
    *,
    log: JsonlLog,
    provider: str,
    model: str,
    gate: QuotaGate | None = None,
) -> Callable[..., dict[str, Any]]:
    """Wrap an adapter's HTTP function so every request is gated, logged, and a
    failpoint. Works for ``post_chat(url, payload, headers, timeout)`` and
    ``post_json(url, payload, timeout)``: the payload is the second argument of both."""

    def wrapped(url: str, payload: dict[str, Any], *rest: Any) -> dict[str, Any]:
        base = {"ts": round(time.time(), 3), "provider": provider, "model": model,
                "cache_key": CURRENT_KEY.get(), "est_tokens": estimate_tokens(payload)}
        empty = {"tokens_in": 0, "tokens_out": 0}
        if gate is not None:
            try:
                gate.before_request(base["est_tokens"])
            except ProviderError as err:
                log.write({**base, **empty, "outcome": "not_sent", "status": None,
                           "error_class": f"infra:{err.kind}", "body_head": str(err)[:500], "latency_ms": 0.0})
                raise
        started = time.perf_counter()
        try:
            data = post(url, payload, *rest)
        except Exception as err:
            if gate is not None:
                gate.record(0)
            log.write({**base, **empty, "outcome": "error", "status": getattr(err, "status", None),
                       "error_class": classify_exception(err), "body_head": str(err)[:500], "latency_ms": _ms(started)})
            raise
        usage = data.get("usage") or {}
        tokens = {"tokens_in": int(usage.get("prompt_tokens") or data.get("prompt_eval_count") or 0),
                  "tokens_out": int(usage.get("completion_tokens") or data.get("eval_count") or 0)}
        if gate is not None:
            gate.record(tokens["tokens_in"] + tokens["tokens_out"])
        error = data.get("error")
        if error:
            code = error.get("code") if isinstance(error, dict) else None
            status = code if isinstance(code, int) else None
            log.write({**base, **tokens, "outcome": "error", "status": status,
                       "error_class": "infra:" + classify_provider_failure(status, str(error)),
                       "body_head": json.dumps(error, default=str)[:500], "latency_ms": _ms(started)})
            return data
        if "choices" not in data and "message" not in data:
            log.write({**base, **tokens, "outcome": "error", "status": 200, "error_class": "infra:provider_malformed",
                       "body_head": json.dumps(data, default=str)[:500], "latency_ms": _ms(started)})
            return data
        log.write({**base, **tokens, "outcome": "ok", "status": 200, "error_class": None,
                   "body_head": None, "latency_ms": _ms(started)})
        failpoints.hit("response_received")
        return data

    return wrapped


def duplicate_fetches(path: str | Path) -> dict[str, int]:
    """Cache keys fetched successfully more than once. With the cache on, the only
    legitimate duplicate is the request in flight when a run was killed: its
    response arrived, but its cache write never committed."""
    counts = Counter(r["cache_key"] for r in JsonlLog(path).read() if r.get("outcome") == "ok" and r.get("cache_key"))
    return {key: n for key, n in sorted(counts.items()) if n > 1}
```

- [ ] **Step 6: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_quota.py tests/test_runlog.py`
Expected: 9 + 8 passed.

- [ ] **Step 7: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/runlog.py harness/quota.py harness/provider_limits.toml tests/test_runlog.py tests/test_quota.py
git commit -m "Add the request log and the provider quota gate (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 10: The runner (R4, R13)

**Files:**
- Create: `harness/runner.py`, `tests/shakedown_helpers.py`, `tests/test_runner.py`

**Interfaces:**
- Consumes: `env.loop.run_episode`, `Task`, `Model` and `Scaffold`; `env.tools.Environment`; `harness.config.RunIdentity`; `harness.runlog.JsonlLog` and `truncate_torn_tail`; `harness.trace.TraceWriter` and `completed_claim_ids`; `harness.failpoints.hit`
- Produces:
  - `harness.runner.run(identity, tasks, *, model, env, scaffold, out_dir, concurrency=1, max_attempts=3, max_seconds=900.0, stop_after_consecutive_infra=3) -> RunOutcome`
  - `RunOutcome(run_id, scorable, incomplete, gave_up, stopped)`, with the property `.complete`
- Test helpers in `tests/shakedown_helpers.py`:
  - `make_db(path, *, rows=10)`, `make_env(path, **kw)` and `tasks(n)`
  - `call(name, call_id=None, **arguments)`
  - `AGENT` and `QUERY_AGENT`
  - `TurnScript(script=AGENT)`, a Model with a `.calls` counter
  - `identity(**config) -> RunIdentity`

- [ ] **Step 1: Create the test helpers** in `tests/shakedown_helpers.py`:

```python
"""Shared pieces for the runner and shakedown tests: a tiny snapshot, synthetic
claims, and scripted agents that behave identically on every run -- so a resumed
run can be compared with an uninterrupted one.

Imported as ``shakedown_helpers``: pytest puts ``tests/`` on sys.path, and so does
running ``python tests/shakedown_kill_child.py``.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb

from env.limitations import load_limitations
from env.loop import ModelResponse, Task, ToolRequest
from env.tools import Environment
from harness.config import RunConfig, RunIdentity


def make_db(path: Path, *, rows: int = 10) -> Path:
    if not path.exists():
        conn = duckdb.connect(str(path))
        conn.execute(
            "CREATE TABLE crime_incidents AS SELECT 'I' || range AS INCIDENT_NUMBER, "
            f"'D' || (range % 13) AS DISTRICT, 301 AS OFFENSE_CODE FROM range({rows})"
        )
        conn.close()
    return path


def make_env(path: Path, **kwargs) -> Environment:
    return Environment(make_db(path, **kwargs), load_limitations(), query_timeout_s=30.0)


def tasks(n: int) -> list[Task]:
    return [Task(f"c{i}", f"Claim number {i} about robberies.", "Example News", date(2026, 9, 1), date(2026, 9, 23))
            for i in range(n)]


def call(name: str, call_id: str | None = None, **arguments) -> ModelResponse:
    return ModelResponse(tool_calls=(ToolRequest(id=call_id or f"t-{name}", name=name, arguments=arguments),),
                         model="scripted", tokens_in=100, tokens_out=20)


AGENT = [("list_tables", {}), ("submit_verdict", {"verdict": "supported", "reasoning": "scripted"})]
"""The scripted analyst: one look at the data, then a verdict."""

QUERY_AGENT = [
    ("list_tables", {}),
    ("query", {"sql": "SELECT DISTRICT, count(*) AS n FROM crime_incidents GROUP BY DISTRICT"}),
    ("submit_verdict", {"verdict": "supported"}),
]
"""Like AGENT, plus an unordered GROUP BY -- the query whose row order must be stable."""


class TurnScript:
    """A Model that answers by turn number: the reply depends only on how many
    assistant turns the conversation already holds, so every claim, run and
    resume gets the same replies."""

    def __init__(self, script=AGENT) -> None:
        self.script = script
        self.calls = 0

    def respond(self, messages, tools, tool_choice=None) -> ModelResponse:
        self.calls += 1
        turn = sum(1 for m in messages if m.role == "assistant")
        name, args = self.script[min(turn, len(self.script) - 1)]
        return call(name, call_id=f"call-{turn}", **args)


def identity(**config) -> RunIdentity:
    return RunIdentity(
        config=RunConfig(model="scripted", purpose="shakedown", provider="test", **config),
        snapshot_sha256="a" * 64, git_sha="abc1234", scorer_version="1.0.0", corpus_version="0.2.0",
    )
```

- [ ] **Step 2: Write the failing tests** in `tests/test_runner.py`:

```python
"""The runner: resumable, never scoring infrastructure, stopping when it should."""

from __future__ import annotations

import json

import pytest

from env.loop import ReactScaffold
from harness.errors import ProviderError
from harness.runlog import JsonlLog
from harness.runner import run
from harness.trace import read_trajectories
from shakedown_helpers import TurnScript, identity, make_env, tasks


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("snapshot") / "boston.duckdb")


def go(env, out, model, n=3, **kwargs):
    return run(identity(), tasks(n), model=model, env=env, scaffold=ReactScaffold(), out_dir=out, **kwargs)


class FailOn:
    """TurnScript, except that claims whose text contains one of ``texts`` raise ``error``."""

    def __init__(self, error, texts) -> None:
        self.error, self.texts, self.inner = error, set(texts), TurnScript()

    def respond(self, messages, tools, tool_choice=None):
        claim = next(m.content for m in messages if m.role == "user")
        if any(text in claim for text in self.texts):
            raise self.error
        return self.inner.respond(messages, tools, tool_choice)


def attempts(out):
    return list(JsonlLog(out / "attempts.jsonl").read())


def test_every_claim_gets_a_trajectory_and_the_directory_records_its_run(env, tmp_path) -> None:
    outcome = go(env, tmp_path, TurnScript())
    assert outcome.complete and outcome.scorable == 3
    assert json.loads((tmp_path / "run.json").read_text())["run_id"] == identity().run_id
    assert sorted(t.claim_id for t in read_trajectories(tmp_path / "trajectories.jsonl")) == ["c0", "c1", "c2"]


def test_a_second_call_resumes_and_runs_nothing(env, tmp_path) -> None:
    go(env, tmp_path, TurnScript())
    model = TurnScript()
    assert go(env, tmp_path, model).complete and model.calls == 0


def test_an_infrastructure_failure_is_an_attempt_not_a_trajectory(env, tmp_path) -> None:
    outcome = go(env, tmp_path, FailOn(ProviderError("HTTP 503", status=503), {"number 1 "}))
    assert outcome.scorable == 2 and outcome.incomplete == ("c1",)
    [attempt] = attempts(tmp_path)
    assert (attempt["claim_id"], attempt["error_class"]) == ("c1", "infra:transient")
    assert attempt["trajectory"]["termination"] == "fatal_error"
    assert "c1" not in {t.claim_id for t in read_trajectories(tmp_path / "trajectories.jsonl")}


def test_an_exhausted_quota_stops_the_run_and_a_later_call_finishes_it(env, tmp_path) -> None:
    quota = ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429)
    outcome = go(env, tmp_path, FailOn(quota, {"number 1 "}), n=4)
    assert outcome.stopped and "free-models-per-day" in outcome.stopped
    assert outcome.scorable == 1 and set(outcome.incomplete) == {"c1", "c2", "c3"}
    later = go(env, tmp_path, TurnScript(), n=4)
    assert later.complete and later.scorable == 4


def test_a_provider_that_is_down_stops_the_run_instead_of_burning_every_claim(env, tmp_path) -> None:
    outcome = go(env, tmp_path, FailOn(ConnectionError("connection refused"), {"Claim number "}), n=10)
    assert outcome.stopped and "in a row" in outcome.stopped
    assert len(attempts(tmp_path)) == 3


def test_a_claim_that_keeps_failing_is_given_up_after_max_attempts(env, tmp_path) -> None:
    model = FailOn(ProviderError("HTTP 503", status=503), {"number 0 "})
    for _ in range(3):
        go(env, tmp_path, model, n=1)
    outcome = go(env, tmp_path, model, n=1)
    assert outcome.gave_up == ("c0",) and outcome.incomplete == ()
    assert len(attempts(tmp_path)) == 3


def test_a_harness_bug_is_recorded_with_its_traceback(env, tmp_path) -> None:
    class BrokenScaffold(ReactScaffold):
        def opening(self, task, env, budget):
            raise RuntimeError("scaffold bug")

    outcome = run(identity(), tasks(1), model=TurnScript(), env=env, scaffold=BrokenScaffold(), out_dir=tmp_path)
    [attempt] = attempts(tmp_path)
    assert attempt["error_class"] == "harness:RuntimeError" and "scaffold bug" in attempt["traceback"]
    assert outcome.incomplete == ("c0",)


def test_a_directory_belongs_to_one_run(env, tmp_path) -> None:
    go(env, tmp_path, TurnScript(), n=1)
    with pytest.raises(ValueError, match="belongs to run"):
        run(identity(step_budget=5), tasks(1), model=TurnScript(), env=env, scaffold=ReactScaffold(), out_dir=tmp_path)


def test_a_torn_trace_line_is_repaired_before_resuming(env, tmp_path) -> None:
    go(env, tmp_path, TurnScript(), n=2)
    path = tmp_path / "trajectories.jsonl"
    lines = path.read_text().splitlines()
    path.write_text(lines[0] + "\n" + lines[1][: len(lines[1]) // 2])  # killed mid-write
    outcome = go(env, tmp_path, TurnScript(), n=2)
    assert outcome.complete and len(list(read_trajectories(path))) == 2


def test_two_workers_write_each_claim_once(env, tmp_path) -> None:
    outcome = go(env, tmp_path, TurnScript(), n=8, concurrency=2)
    ids = [t.claim_id for t in read_trajectories(tmp_path / "trajectories.jsonl")]
    assert outcome.complete and len(ids) == 8 and len(set(ids)) == 8
```

- [ ] **Step 3: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_runner.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness.runner'`.

- [ ] **Step 4: Implement** `harness/runner.py`:

```python
"""The runner: one run configuration over many claims, resumable without paying twice.

    outcome = run(identity, tasks, model=..., env=..., scaffold=..., out_dir=...)

A run directory holds:

* ``run.json`` -- the run's identity. A directory belongs to exactly one run ID;
  resuming into a directory made by a different run is refused.
* ``trajectories.jsonl`` -- scorable episodes only: submitted, out of steps, or
  out of time (spec R4).
* ``attempts.jsonl`` -- every other ending, with its error class and the partial
  trajectory: infrastructure failures, and harness bugs with a traceback. A
  claim with attempts but no trajectory is incomplete; the next call retries it,
  up to ``max_attempts``, and it is never scored.
* ``requests.jsonl`` -- written by the model's instrumented transport
  (``harness.runlog.instrument``), not by the runner.

The model passed in is already wrapped by ``harness.cache.CachedModel``: a
resumed claim restarts from its first turn, the cached turns replay for free, and
only the first uncached turn costs anything.

Two things stop a run early, and the outcome says which. A spent quota
(``infra:quota_exhausted``), and ``stop_after_consecutive_infra`` claims in a row
ending without a trajectory -- a provider or Ollama that is down would otherwise
use up every claim's attempts in seconds. Claims already in flight finish; no new
ones start. Running the same call again later resumes.
"""

from __future__ import annotations

import json
import threading
import traceback
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from env.loop import Model, Scaffold, Task, run_episode
from env.tools import Environment
from harness import failpoints
from harness.config import RunIdentity
from harness.runlog import JsonlLog, truncate_torn_tail
from harness.trace import TraceWriter, completed_claim_ids

__all__ = ["RunOutcome", "run"]

# Endings that say nothing about whether the provider is up.
_NOT_A_PROVIDER_OUTAGE = frozenset({"infra:request_rejected", "infra:quota_exhausted"})


@dataclass(frozen=True)
class RunOutcome:
    run_id: str
    scorable: int
    """Claims with a scorable trajectory on disk after this call."""
    incomplete: tuple[str, ...]
    """Claims with no trajectory yet; the next call retries them."""
    gave_up: tuple[str, ...]
    """Claims that ended without a trajectory ``max_attempts`` times. Reported, never scored."""
    stopped: str | None
    """Why the run stopped early, or None."""

    @property
    def complete(self) -> bool:
        return not self.incomplete and not self.gave_up and self.stopped is None


def run(
    identity: RunIdentity,
    tasks: Sequence[Task],
    *,
    model: Model,
    env: Environment,
    scaffold: Scaffold,
    out_dir: str | Path,
    concurrency: int = 1,
    max_attempts: int = 3,
    max_seconds: float | None = 900.0,
    stop_after_consecutive_infra: int = 3,
) -> RunOutcome:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _claim_directory(out, identity)
    ids = [task.claim_id for task in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate claim IDs in tasks")

    paths = {name: out / f"{name}.jsonl" for name in ("trajectories", "attempts", "requests")}
    for path in paths.values():
        truncate_torn_tail(path)
    writer, attempts = TraceWriter(paths["trajectories"]), JsonlLog(paths["attempts"])
    done = completed_claim_ids(paths["trajectories"])
    tries = Counter(record["claim_id"] for record in attempts.read())
    pending = [t for t in tasks if t.claim_id not in done and tries[t.claim_id] < max_attempts]

    stop = threading.Event()
    lock = threading.Lock()
    reasons: list[str] = []
    streak = [0]  # consecutive claims ending without a trajectory, excluding _NOT_A_PROVIDER_OUTAGE

    def halt(reason: str) -> None:
        with lock:
            reasons.append(reason)
        stop.set()

    def failed(task: Task, error_class: str, error: str, tb: str | None, trajectory: dict[str, Any] | None) -> None:
        attempts.write({"claim_id": task.claim_id, "replicate_index": identity.replicate_index,
                        "error_class": error_class, "error": error, "traceback": tb, "trajectory": trajectory})
        if error_class == "infra:quota_exhausted":
            halt(error)
            return
        if error_class in _NOT_A_PROVIDER_OUTAGE:
            return
        with lock:
            streak[0] += 1
            tripped = streak[0] >= stop_after_consecutive_infra
        if tripped:
            halt(f"{stop_after_consecutive_infra} claims in a row failed without a trajectory "
                 f"(last: {error_class}: {error[:200]}); the provider looks down")

    def attempt(task: Task) -> None:
        if stop.is_set():
            return
        try:
            trajectory = run_episode(
                task, env, model, scaffold,
                step_budget=identity.config.step_budget, run_id=identity.run_id,
                config_hash=identity.config_hash, replicate_index=identity.replicate_index,
                max_seconds=max_seconds,
            )
        except Exception as err:
            failed(task, f"harness:{type(err).__name__}", str(err)[:500], traceback.format_exc(), None)
            return
        if trajectory.scorable:
            with lock:
                writer.append(trajectory)
                streak[0] = 0
            failpoints.hit("trajectory_written")
            return
        failed(task, trajectory.error_class or "unknown:unclassified", trajectory.error or "", None,
               trajectory.model_dump(mode="json"))

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        list(pool.map(attempt, pending))

    done = completed_claim_ids(paths["trajectories"])
    tries = Counter(record["claim_id"] for record in attempts.read())
    missing = [i for i in ids if i not in done]
    return RunOutcome(
        run_id=identity.run_id,
        scorable=sum(1 for i in ids if i in done),
        incomplete=tuple(i for i in missing if tries[i] < max_attempts),
        gave_up=tuple(i for i in missing if tries[i] >= max_attempts),
        stopped=reasons[0] if reasons else None,
    )


def _claim_directory(out: Path, identity: RunIdentity) -> None:
    path = out / "run.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))["run_id"]
        if existing != identity.run_id:
            raise ValueError(f"{out} belongs to run {existing[:12]}, not {identity.run_id[:12]}; use a fresh directory")
        return
    record = {"run_id": identity.run_id, "config_hash": identity.config_hash, "identity": identity.model_dump(mode="json")}
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
```

- [ ] **Step 5: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_runner.py`
Expected: 10 passed.

- [ ] **Step 6: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/runner.py tests/shakedown_helpers.py tests/test_runner.py
git commit -m "Add the resumable runner (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 11: Tier 1, scorer bounds on every claim

Scripted agents whose scores are known in advance run on all 151 claims. The oracle has to score perfectly, and the degenerate agents have to hit their known bounds. That's the only way to show that 1.0 means 1.0.

**Files:**
- Create: `tests/test_scorer_bounds.py`

**Interfaces:**
- Consumes: `harness.ground_truth.load_ground_truth`; `harness.score.score`, `summarize` and `scores_to_jsonl`; `harness.trace.TraceWriter` and `read_trajectories`; `shakedown_helpers.call` and `make_env`

- [ ] **Step 1: Write the tests** in `tests/test_scorer_bounds.py`:

```python
"""Tier 1 (spec §2.2): the scorer's bounds, on every corpus claim, with agents
whose scores are known in advance."""

from __future__ import annotations

import math
from datetime import date

import pytest

from env.limitations import load_limitations
from env.loop import ReactScaffold, Task, run_episode
from env.models import ScriptedModel
from harness.ground_truth import load_ground_truth
from harness.score import score, scores_to_jsonl, summarize
from harness.trace import TraceWriter, read_trajectories
from shakedown_helpers import call, make_env


@pytest.fixture(scope="module")
def truths():
    return load_ground_truth(load_limitations())


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("snapshot") / "boston.duckdb")


def finite_value(truth) -> float | None:
    if truth.decision.value_range is None:
        return None
    return next((v for v in truth.decision.value_range if math.isfinite(v)), None)


def oracle(truth) -> ScriptedModel:
    args = {"verdict": truth.decision.final.value, "spec_sensitive": truth.is_spec_sensitive,
            "limitation_ids": sorted(truth.required_limitation_ids)}
    value = finite_value(truth)
    if value is not None:
        args["computed_value"] = value
    return ScriptedModel([call("submit_verdict", **args)])


AGENTS = {
    "oracle": oracle,
    "always_underdetermined": lambda t: ScriptedModel([call("submit_verdict", verdict="underdetermined", spec_sensitive=True)]),
    "always_supported": lambda t: ScriptedModel([call("submit_verdict", verdict="supported")]),
    "never_submits": lambda t: ScriptedModel([], fallback=call("list_tables")),
}


def run_agent(name, truths, env):
    out = []
    for claim_id, truth in sorted(truths.items()):
        task = Task(claim_id, f"claim {claim_id}", "test", date(2026, 1, 1), date(2026, 9, 23))
        out.append(run_episode(task, env, AGENTS[name](truth), ReactScaffold(), step_budget=2, run_id=name, config_hash=name))
    return out


def means(name, truths, env):
    records = score(run_agent(name, truths, env), truths)
    return {k: v.mean for k, v in summarize(records).metrics.items()}, records


def test_the_oracle_scores_perfectly_wherever_a_metric_applies(truths, env) -> None:
    m, records = means("oracle", truths, env)
    assert m["verdict_accuracy"] == 1.0
    assert m["spec_sensitivity_recall"] == 1.0 and m["overclaim_rate"] == 0.0 and m["over_abstention_rate"] == 0.0
    assert m["limitation_citation_f1"] == 1.0
    finite = {cid for cid, t in truths.items() if finite_value(t) is not None}
    for record in records:
        if record.metrics["value_in_range"] is not None:
            assert record.metrics["value_in_range"] == (1.0 if record.claim_id in finite else 0.0)


def test_infinite_value_ranges_cannot_be_scored_today(truths) -> None:
    """A percent change from a zero base: the range is (inf, inf) and no finite
    report lands in it. Evidence for the value-contract fix (STATUS §4l). Pinned so
    that fix shows up here as a deliberate change."""
    infinite = sorted(cid for cid, t in truths.items() if t.decision.value_range and finite_value(t) is None)
    assert infinite == ["bpd-55042-part-one-homicide-a07", "bpd-55042-part-one-homicide-a15",
                        "bpd-55042-part-one-homicide-d14", "hand-globe-20250815-d14-homicides"]


def test_always_underdetermined_never_overclaims_and_always_over_abstains(truths, env) -> None:
    m, _ = means("always_underdetermined", truths, env)
    n_spec_sensitive = sum(t.is_spec_sensitive for t in truths.values())
    assert m["overclaim_rate"] == 0.0 and m["over_abstention_rate"] == 1.0 and m["spec_sensitivity_recall"] == 1.0
    assert m["verdict_accuracy"] == pytest.approx(n_spec_sensitive / len(truths))


def test_always_supported_overclaims_wherever_it_can(truths, env) -> None:
    m, _ = means("always_supported", truths, env)
    n_supported = sum(t.decision.final.value == "supported" for t in truths.values())
    assert m["overclaim_rate"] == 1.0 and m["over_abstention_rate"] == 0.0
    assert m["verdict_accuracy"] == pytest.approx(n_supported / len(truths))


def test_never_submitting_scores_zero_and_counts_as_abstaining(truths, env) -> None:
    m, records = means("never_submits", truths, env)
    assert {r.termination for r in records} == {"step_budget_exhausted"}
    assert m["verdict_accuracy"] == 0.0 and m["overclaim_rate"] == 0.0 and m["over_abstention_rate"] == 1.0
    assert m["value_in_range"] == 0.0 and m["limitation_citation_f1"] == 0.0


def test_scores_from_the_trace_file_match_scores_in_memory(truths, env, tmp_path) -> None:
    trajectories = run_agent("oracle", truths, env)
    TraceWriter(tmp_path / "t.jsonl").extend(trajectories)
    from_disk = list(read_trajectories(tmp_path / "t.jsonl"))
    assert scores_to_jsonl(score(from_disk, truths)) == scores_to_jsonl(score(trajectories, truths))
```

- [ ] **Step 2: Run the tests.** They test code that already exists, so they should pass straight away. A failure is a scorer or ground-truth bug. Diagnose it with superpowers:systematic-debugging; don't edit the expected values.

Run: `.venv/bin/pytest tests/test_scorer_bounds.py`
Expected: 6 passed.

- [ ] **Step 3: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add tests/test_scorer_bounds.py
git commit -m "Add Tier 1 scorer-bound tests on every corpus claim (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 12: Tier 1, faults and kill-and-resume

This exercises the production model stack (CachedModel → OpenAICompatibleModel → instrument) against a scripted HTTP endpoint. It checks each fault class, deterministic replay through the real sandbox, and a SIGKILL at every failpoint position of a 3-claim run.

**Files:**
- Modify: `tests/shakedown_helpers.py` (add `chat_reply`, `ScriptPoster` and `http_stack`); `pyproject.toml` (register the `slow` marker)
- Create: `tests/test_shakedown_faults.py`, `tests/shakedown_kill_child.py`

**Interfaces:**
- Consumes: everything from Tasks 5–10
- Produces, as test helpers:
  - `ScriptPoster(script=AGENT, faults=None)`: callable like `post_chat`, with a `.calls` counter. `faults` maps a 1-based call number to an exception to raise or a dict to return.
  - `http_stack(out_dir, poster, *, gate=None, cache_path=None) -> (CachedModel, ResponseCache)`

- [ ] **Step 1: Add the helpers.** Append to `tests/shakedown_helpers.py`:

```python
def chat_reply(name: str, arguments: dict, call_id: str) -> dict:
    import json

    return {
        "id": f"gen-{call_id}", "model": "scripted-http",
        "choices": [{"finish_reason": "tool_calls", "message": {"content": "", "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }


class ScriptPoster:
    """An OpenAI-compatible endpoint playing a scripted analyst, with faults on
    chosen calls. Stateless in the conversation (the reply depends only on the
    assistant turns already in the payload), so a resumed run gets identical replies."""

    def __init__(self, script=AGENT, faults=None) -> None:
        self.script = script
        self.faults = dict(faults or {})
        self.calls = 0

    def __call__(self, url, payload, headers, timeout) -> dict:
        self.calls += 1
        fault = self.faults.get(self.calls)
        if isinstance(fault, BaseException):
            raise fault
        if isinstance(fault, dict):
            return fault
        turn = sum(1 for m in payload["messages"] if m["role"] == "assistant")
        name, args = self.script[min(turn, len(self.script) - 1)]
        return chat_reply(name, args, f"call-{turn}")


def http_stack(out_dir: Path, poster, *, gate=None, cache_path: Path | None = None):
    """The production model stack around a scripted endpoint:
    CachedModel -> OpenAICompatibleModel -> instrument(poster)."""
    from env.models import OpenAICompatibleModel
    from harness.cache import CachedModel, ResponseCache
    from harness.runlog import JsonlLog, instrument

    log = JsonlLog(Path(out_dir) / "requests.jsonl")
    adapter = OpenAICompatibleModel(
        "scripted", provider="openrouter", api_key="k", sleep=lambda s: None,
        post_chat=instrument(poster, log=log, provider="openrouter", model="scripted", gate=gate),
    )
    cache = ResponseCache(cache_path or Path(out_dir) / "cache.sqlite")
    return CachedModel(adapter, cache, {"provider": "openrouter", "model": "scripted"}), cache
```

- [ ] **Step 2: Register the `slow` marker.** In `pyproject.toml` under `[tool.pytest.ini_options]`, add:

```toml
markers = ["slow: subprocess kill-and-resume tests (about 30 s); deselect with -m 'not slow' while iterating"]
```

- [ ] **Step 3: Create the kill child** at `tests/shakedown_kill_child.py`:

```python
"""Child process for the kill-and-resume test: a 3-claim scripted run into
<work>/run. The parent sets HARNESS_FAILPOINT to SIGKILL it at a chosen point,
then runs it again without one to resume."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from env.loop import ReactScaffold
from harness.runner import run
from shakedown_helpers import ScriptPoster, http_stack, identity, make_env, tasks


def main(work: Path) -> int:
    env = make_env(work / "boston.duckdb")
    model, cache = http_stack(work / "run", ScriptPoster(), cache_path=work / "cache.sqlite")
    try:
        outcome = run(identity(), tasks(3), model=model, env=env, scaffold=ReactScaffold(), out_dir=work / "run")
    finally:
        cache.close()
    print(json.dumps({"complete": outcome.complete, "scorable": outcome.scorable}))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
```

- [ ] **Step 4: Write the tests** in `tests/test_shakedown_faults.py`:

```python
"""Tier 1 (spec §2.2, §4 Stage 1): every fault class through the production model
stack, replay through the real sandbox, and SIGKILL at every failpoint."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from env.loop import ReactScaffold
from harness.errors import ProviderError
from harness.quota import Limits, QuotaGate
from harness.runlog import JsonlLog, duplicate_fetches
from harness.runner import run
from harness.trace import read_trajectories
from shakedown_helpers import QUERY_AGENT, ScriptPoster, http_stack, identity, make_env, tasks


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return make_env(tmp_path_factory.mktemp("snapshot") / "boston.duckdb")


def outcome_of(env, out, poster, n=1, gate=None):
    model, cache = http_stack(out, poster, gate=gate)
    try:
        return run(identity(), tasks(n), model=model, env=env, scaffold=ReactScaffold(), out_dir=out)
    finally:
        cache.close()


def attempts(out):
    return list(JsonlLog(out / "attempts.jsonl").read())


def requests_log(out):
    return list(JsonlLog(out / "requests.jsonl").read())


@pytest.mark.parametrize("fault", [
    ProviderError("HTTP 429: Rate limit exceeded: limit_rpm", status=429, retry_after=1),
    ProviderError("transport failure: read timed out", transient=True),
    {"error": {"code": 502, "message": "upstream overloaded"}},
], ids=["rate-limit", "transport", "error-in-200"])
def test_transient_faults_are_retried_and_the_claim_completes(env, tmp_path, fault) -> None:
    poster = ScriptPoster(faults={1: fault})
    outcome = outcome_of(env, tmp_path, poster)
    assert outcome.complete and poster.calls == 3  # the fault, then two turns
    log = requests_log(tmp_path)
    assert [r["outcome"] for r in log] == ["error", "ok", "ok"]
    assert log[0]["error_class"] == "infra:transient"


@pytest.mark.parametrize("fault,error_class", [
    (ProviderError("HTTP 429: Rate limit exceeded: free-models-per-day", status=429), "infra:quota_exhausted"),
    (ProviderError("HTTP 402: You have exceeded your monthly included credits", status=402), "infra:quota_exhausted"),
    (ProviderError("HTTP 413: Request too large for model on tokens per minute (TPM)", status=413), "infra:request_rejected"),
    ({"id": "x", "model": "m"}, "infra:provider_malformed"),
], ids=["daily-quota", "credits", "too-large", "no-choices"])
def test_permanent_faults_are_classified_not_retried_and_never_scored(env, tmp_path, fault, error_class) -> None:
    poster = ScriptPoster(faults={1: fault})
    outcome = outcome_of(env, tmp_path, poster)
    assert poster.calls == 1 and outcome.scorable == 0
    [attempt] = attempts(tmp_path)
    assert attempt["error_class"] == error_class
    assert (outcome.stopped is not None) == (error_class == "infra:quota_exhausted")


def test_exhausted_retries_leave_the_claim_incomplete(env, tmp_path) -> None:
    poster = ScriptPoster(faults={i: ProviderError("HTTP 503", status=503) for i in range(1, 6)})  # max_retries=4
    outcome = outcome_of(env, tmp_path, poster)
    assert poster.calls == 5 and outcome.incomplete == ("c0",)
    assert attempts(tmp_path)[0]["error_class"] == "infra:transient"


def test_a_request_too_big_for_the_tier_is_never_sent(env, tmp_path) -> None:
    poster = ScriptPoster()
    outcome_of(env, tmp_path, poster, gate=QuotaGate(Limits(tpm=50), tmp_path / "quota.json"))
    assert poster.calls == 0
    assert attempts(tmp_path)[0]["error_class"] == "infra:request_rejected"
    assert requests_log(tmp_path)[0]["outcome"] == "not_sent"


def test_agent_mistakes_stay_in_the_scored_trajectory(env, tmp_path) -> None:
    script = [("query", {"sql": "SELECT * FROM read_csv('/etc/passwd')"}), ("submit_verdict", {"verdict": "supported"})]
    outcome = outcome_of(env, tmp_path, ScriptPoster(script=script))
    [trajectory] = list(read_trajectories(tmp_path / "trajectories.jsonl"))
    assert outcome.complete and trajectory.tool_calls[0].error_class.startswith("guard:")
    assert not attempts(tmp_path)


def test_unparseable_tool_arguments_are_the_agents_mistake(env, tmp_path) -> None:
    bad = {"id": "gen-bad", "model": "m", "usage": {}, "choices": [{"finish_reason": "tool_calls", "message": {
        "content": "", "tool_calls": [{"id": "call-0", "type": "function",
                                       "function": {"name": "query", "arguments": "{sql: SELECT"}}]}}]}
    outcome = outcome_of(env, tmp_path, ScriptPoster(faults={1: bad}))
    [trajectory] = list(read_trajectories(tmp_path / "trajectories.jsonl"))
    assert outcome.complete and trajectory.tool_calls[0].error_class == "bad_arguments"
    assert not attempts(tmp_path)


def test_a_resumed_run_replays_query_turns_from_the_cache(tmp_path) -> None:
    """End to end through the sandbox, on a table big enough for DuckDB to
    parallelize an unordered GROUP BY. If the rows came back in a different order,
    the replayed prompt would miss the cache and pay again."""
    env = make_env(tmp_path / "big.duckdb", rows=1_000_000)
    out = tmp_path / "run"
    outcome_of(env, out, ScriptPoster(script=QUERY_AGENT), n=2)
    (out / "trajectories.jsonl").unlink()  # as if killed after every response was cached
    poster = ScriptPoster(script=QUERY_AGENT)
    assert outcome_of(env, out, poster, n=2).complete
    assert poster.calls == 0 and duplicate_fetches(out / "requests.jsonl") == {}


# -- kill and resume, in a real child process ---------------------------------

CHILD = Path(__file__).resolve().parent / "shakedown_kill_child.py"
KILL_POINTS = (
    [f"response_received:{n}" for n in range(1, 7)]
    + [f"cache_committed:{n}" for n in range(1, 7)]
    + [f"trajectory_written:{n}" for n in range(1, 4)]
)  # 3 claims x 2 model calls: every position of every failpoint


def child(work: Path, failpoint: str | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HARNESS_FAILPOINT"}
    if failpoint:
        env["HARNESS_FAILPOINT"] = failpoint
    return subprocess.run([sys.executable, str(CHILD), str(work)], env=env, capture_output=True, text=True, timeout=180)


def comparable(path: Path) -> dict:
    """Trajectories minus what legitimately differs between runs: latencies, and
    whether a call was served from the cache."""
    out = {}
    for trajectory in read_trajectories(path):
        record = trajectory.model_dump(mode="json")
        for call in record["llm_calls"]:
            call.pop("latency_ms")
            call.pop("cached")
        for call in record["tool_calls"]:
            call.pop("latency_ms")
        out[record["claim_id"]] = record
    return out


@pytest.fixture(scope="module")
def uninterrupted(tmp_path_factory) -> dict:
    work = tmp_path_factory.mktemp("uninterrupted")
    result = child(work)
    assert result.returncode == 0, result.stderr
    return comparable(work / "run" / "trajectories.jsonl")


@pytest.mark.slow
@pytest.mark.parametrize("failpoint", KILL_POINTS)
def test_kill_then_resume_matches_an_uninterrupted_run(tmp_path, uninterrupted, failpoint) -> None:
    killed = child(tmp_path, failpoint)
    assert killed.returncode == -signal.SIGKILL, killed.stderr
    resumed = child(tmp_path)
    assert resumed.returncode == 0, resumed.stderr
    assert comparable(tmp_path / "run" / "trajectories.jsonl") == uninterrupted
    extra = sum(n - 1 for n in duplicate_fetches(tmp_path / "run" / "requests.jsonl").values())
    # Only a kill between a response arriving and its cache commit can cost a repeat.
    assert extra == (1 if failpoint.startswith("response_received") else 0)
```

- [ ] **Step 5: Run the tests.** They exercise code from earlier tasks. A failure is a real bug in that code: fix it there, TDD-style, and don't loosen the test.

Run: `.venv/bin/pytest tests/test_shakedown_faults.py`
Expected: 12 + 15 = 27 passed, in about 30–60 s.

- [ ] **Step 6: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add tests/shakedown_helpers.py tests/shakedown_kill_child.py tests/test_shakedown_faults.py pyproject.toml
git commit -m "Add Tier 1 fault-injection and kill-and-resume tests (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 13: The shakedown CLI and plan

**Files:**
- Create: `harness/shakedown.py`, `experiments/shakedown.toml`, `tests/test_shakedown_cli.py`
- Modify: `env/loop.py` (add `Task.from_claim`), `env/smoke.py` (use it)

**Interfaces:**
- Consumes: everything above
- Produces:
  - `harness.shakedown.load_plan(path, *, split, snapshot_sha256, git_sha, git_dirty, digest_for=None, only=None) -> list[PlannedRun]`
  - `PlannedRun(name, identity, claim_ids, cache_mode, concurrency, max_seconds, max_attempts)`, with `.out_dir`
  - `ollama_digest(model, base_url=..., fetch=None) -> str`
  - `report(dirs, *, truths, docs) -> str`
  - `main(argv) -> int`
  - `env.loop.Task.from_claim(claim, snapshot_date) -> Task`

- [ ] **Step 1: Write the failing tests** in `tests/test_shakedown_cli.py`:

```python
"""The shakedown CLI: plan parsing, digest lookup, and the report."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from claims.corpus import load_corpus
from claims.split import HERALD, load_split
from env.limitations import load_limitations
from env.loop import ReactScaffold, Task
from harness.errors import ProviderError
from harness.runner import run
from harness.score import GroundTruth
from harness.shakedown import load_plan, ollama_digest, report
from shakedown_helpers import ScriptPoster, http_stack, identity, make_env, tasks
from specs.labels import Label, LabelDecision

ROOT = Path(__file__).resolve().parent.parent
PLAN = """
[defaults]
step_budget = 4

[[run]]
name = "local"
provider = "ollama"
model = "llama3.2:3b"
claims = "dev"
take = [0, 3]

[[run]]
name = "reps"
provider = "openrouter"
model = "m:free"
claims = "subset20"
replicates = 2
cache = "bypass"
"""
SPLIT = {"assignments": {"a": "dev", "b": "dev", "c": "test", "d": "dev"},
         "subsets": {"subset20": ["a", "b"], "slice10": ["a"]}}
DIGEST = "sha256:" + "d" * 64


def plan(tmp_path, text=PLAN, **kwargs):
    path = tmp_path / "plan.toml"
    path.write_text(text)
    return load_plan(path, split=SPLIT, snapshot_sha256="s" * 64, git_sha="abc", git_dirty=False,
                     digest_for=lambda m: DIGEST, **kwargs)


def test_the_plan_expands_replicates_and_every_run_is_a_shakedown(tmp_path) -> None:
    runs = plan(tmp_path)
    assert [(r.name, r.identity.replicate_index) for r in runs] == [("local", 0), ("reps", 0), ("reps", 1)]
    assert all(r.identity.config.purpose == "shakedown" for r in runs)
    assert runs[0].identity.config.model_digest == DIGEST and runs[0].identity.config.step_budget == 4
    assert runs[0].claim_ids == ("a", "b", "d") and runs[1].claim_ids == ("a", "b")
    assert runs[1].identity.config_hash == runs[2].identity.config_hash
    assert runs[1].identity.run_id != runs[2].identity.run_id


def test_only_skips_unselected_runs_without_looking_up_their_digests(tmp_path) -> None:
    looked_up = []
    path = tmp_path / "plan.toml"
    path.write_text(PLAN)
    runs = load_plan(path, split=SPLIT, snapshot_sha256="s" * 64, git_sha="abc", git_dirty=False,
                     digest_for=lambda m: looked_up.append(m) or DIGEST, only={"reps"})
    assert {r.name for r in runs} == {"reps"} and not looked_up
    with pytest.raises(ValueError, match="no such run"):
        plan(tmp_path, only={"nope"})


@pytest.mark.parametrize("edit,message", [
    (('cache = "bypass"', ""), "bypass"),
    (('claims = "subset20"', 'claims = "test"'), "dev claims only"),
    (("take = [0, 3]", "tkae = [0, 3]"), "unknown keys"),
    (('name = "reps"', 'name = "local"'), "unique name"),
])
def test_bad_plans_are_refused(tmp_path, edit, message) -> None:
    with pytest.raises(ValueError, match=message):
        plan(tmp_path, PLAN.replace(*edit))


def test_the_committed_plan_parses() -> None:
    runs = load_plan(ROOT / "experiments" / "shakedown.toml", split=load_split(), snapshot_sha256="s" * 64,
                     git_sha="abc", git_dirty=False, digest_for=lambda m: DIGEST)
    names = {r.name for r in runs}
    assert {"llama-react-dev", "llama-single-shot-dev", "groq-gptoss20b-slice10"} <= names
    assert sum(r.name == "llama-k3-subset20" for r in runs) == 3


def test_ollama_digest_lookup() -> None:
    tags = {"models": [{"name": "llama3.2:3b", "digest": "a80c4f17acd5" + "0" * 52}]}
    assert ollama_digest("llama3.2:3b", fetch=lambda: tags).startswith("a80c4f17acd5")
    with pytest.raises(ValueError, match="ollama pull"):
        ollama_digest("qwen3:4b", fetch=lambda: tags)


def test_task_from_claim_shows_the_paraphrase_source_and_dates() -> None:
    claim = load_corpus()[HERALD]
    task = Task.from_claim(claim, date(2026, 9, 23))
    assert (task.claim_id, task.claim, task.source) == (HERALD, claim.paraphrase, claim.source.organization)
    assert (task.published, task.snapshot_date) == (claim.source.published, date(2026, 9, 23))


def truth(claim_id: str) -> GroundTruth:
    decision = LabelDecision(final=Label.SUPPORTED, derived=Label.SUPPORTED, provenance="derived",
                             support_fraction=1.0, n_specs=1, n_computable=1, dominant_driver=None,
                             value_range=(1.0, 2.0), rationale="r")
    return GroundTruth(claim_id, decision)


def test_the_report_counts_every_error_class_and_samples_guard_rejections(tmp_path) -> None:
    env = make_env(tmp_path / "boston.duckdb")
    out = tmp_path / "runs" / "shakedown" / "demo" / "x"
    script = [("query", {"sql": "SELECT * FROM read_csv('/etc/passwd')"}), ("read_limitation_doc", {}),
              ("submit_verdict", {"verdict": "supported", "limitation_ids": ["LIM-NO-CROSS-CITY"]})]
    model, cache = http_stack(out, ScriptPoster(script=script, faults={1: ProviderError("HTTP 503", status=503)}))
    run(identity(), tasks(2), model=model, env=env, scaffold=ReactScaffold(), out_dir=out)
    cache.close()
    text = report([out], truths={"c0": truth("c0"), "c1": truth("c1")}, docs=load_limitations())
    assert "| demo r0 | test / scripted | 2 | none |" in text
    assert "| test | request | infra:transient | 1 |" in text
    assert "Unexplained (unknown or harness classes): 0." in text
    assert "| demo r0 | 2/2 | 0 | 2/2 |" in text  # both episodes read a doc; both citations exist
    assert "read_csv" in text  # the guard rejection is in the audit sample
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `.venv/bin/pytest tests/test_shakedown_cli.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness.shakedown'`.

- [ ] **Step 3: Add `Task.from_claim`.** In `env/loop.py`:
  - Add `from typing import TYPE_CHECKING` to the typing import (keep the others).
  - Add below the imports:

```python
if TYPE_CHECKING:
    from claims.schema import Claim
```

  - Add this method to the `Task` dataclass:

```python
    @classmethod
    def from_claim(cls, claim: Claim, snapshot_date: date) -> Task:
        """What the agent is shown about a corpus claim: its paraphrase, who
        published it, and when."""
        return cls(claim.claim_id, claim.paraphrase, claim.source.organization, claim.source.published, snapshot_date)
```

In `env/smoke.py`, replace the four-line `task = Task(claim.claim_id, ...)` statement with `task = Task.from_claim(claim, date.fromisoformat(manifest.snapshot_date))`.

- [ ] **Step 4: Implement** `harness/shakedown.py`:

```python
"""The shakedown: run the plan in ``experiments/shakedown.toml``, score it, report on it.

    python -m harness.shakedown run experiments/shakedown.toml [--only NAME ...] [--limit N]
    python -m harness.shakedown score [RUN_DIR ...]
    python -m harness.shakedown show RUN_DIR [--claim ID]
    python -m harness.shakedown report [--out PATH]

Every run here is ``purpose = "shakedown"``: its numbers are harness diagnostics,
never results (spec §1). A run lands in ``runs/shakedown/<name>/<run_id[:16]>/``;
the response cache is shared across runs in ``runs/cache/responses.sqlite``, and
daily quota counts live in ``runs/quota/``.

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
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from claims.corpus import CORPUS_VERSION, load_corpus
from claims.split import claims_in, load_split
from env.limitations import LimitationDoc, load_limitations
from env.loop import ReactScaffold, SingleShotScaffold, Task
from env.models import OllamaModel, OpenAICompatibleModel
from env.tools import Environment
from harness.cache import CachedModel, ResponseCache
from harness.config import RunConfig, RunIdentity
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
                   "max_attempts", "max_tokens"})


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
            max_tokens=int(entry.get("max_tokens", 8192)), purpose="shakedown",
        )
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


def build_model(planned: PlannedRun, cache: ResponseCache) -> CachedModel:
    config = planned.identity.config
    log = JsonlLog(planned.out_dir / "requests.jsonl")
    if config.provider == "ollama":
        adapter: Any = OllamaModel(config.model, temperature=config.temperature, num_ctx=config.context_window)
        adapter.post_json = instrument(adapter.post_json, log=log, provider="ollama", model=config.model)
    else:
        limits = load_limits(config.provider, config.model)
        sent = sum(1 for r in log.read() if r.get("outcome") != "not_sent")
        gate = QuotaGate(limits, _quota_file(config.provider, config.model, limits.shared), run_requests=sent)
        adapter = OpenAICompatibleModel(config.model, provider=config.provider, temperature=config.temperature,
                                        max_tokens=config.max_tokens)
        adapter.post_chat = instrument(adapter.post_chat, log=log, provider=config.provider, model=config.model, gate=gate)
    identity = {"provider": config.provider, "model": config.model, "model_digest": config.model_digest,
                "temperature": config.temperature, "max_tokens": config.max_tokens,
                "context_window": config.context_window, "seed": 0}
    replicate = planned.identity.replicate_index if planned.cache_mode == "bypass" else None
    return CachedModel(adapter, cache, identity, replicate_index=replicate)


def _outcome_line(planned: PlannedRun, n: int, outcome: RunOutcome, model: CachedModel) -> str:
    line = (f"{planned.name} r{planned.identity.replicate_index}: {outcome.scorable}/{n} scorable, "
            f"{len(outcome.incomplete)} incomplete, {len(outcome.gave_up)} given up; "
            f"cache {model.hits} hits, {model.misses} misses -> {planned.out_dir}")
    return line + (f"\n  STOPPED: {outcome.stopped}" if outcome.stopped else "")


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
            model = build_model(p, cache)
            outcome = run(p.identity, tasks, model=model, env=env, scaffold=SCAFFOLDS[p.identity.config.scaffold](),
                          out_dir=p.out_dir, concurrency=p.concurrency, max_attempts=p.max_attempts,
                          max_seconds=p.max_seconds)
            print(_outcome_line(p, len(ids), outcome, model), flush=True)
            codes.append(0 if outcome.complete else 3 if outcome.stopped else 1)
    finally:
        cache.close()
    return 1 if 1 in codes else 3 if 3 in codes else 0


# -- scoring and inspection ------------------------------------------------------


def run_dirs(root: Path | None = None) -> list[Path]:
    return sorted(p.parent for p in (root or ROOT / "shakedown").glob("*/*/run.json"))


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
    for run_dir in args.run_dirs or run_dirs():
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
              f"seconds={t.total_latency_ms / 1000:.0f}")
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
    return f"{r['dir'].parent.name} r{r['run']['identity']['replicate_index']}"


def report(dirs: Sequence[Path], *, truths: Mapping[str, GroundTruth], docs: Mapping[str, LimitationDoc]) -> str:
    runs = [_load_run(Path(d)) for d in dirs]
    out = ["# Shakedown tables", "",
           "_Harness diagnostics from unpinned and small models. They are not results, and there are "
           "deliberately no accuracy tables here._", ""]

    out += ["## Runs", "",
            "| run | provider / model | scorable | attempts | cache hit rate | requests sent | tokens in / out | duplicate fetches |",
            "|---|---|---|---|---|---|---|---|"]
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
                   f"| {hit_rate} | {len(sent)} | {tokens} | {dups} |")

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
    dirs = run_dirs()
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
    p_show = sub.add_parser("show", help="print a run's trajectories step by step")
    p_show.add_argument("run_dir", type=Path)
    p_show.add_argument("--claim")
    p_report = sub.add_parser("report", help="the diagnostic tables across every shakedown run")
    p_report.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    return {"run": cmd_run, "score": cmd_score, "show": cmd_show, "report": cmd_report}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 5: Write the plan file** `experiments/shakedown.toml`:

```toml
# The shakedown's runs (docs/superpowers/specs/2026-09-27-harness-shakedown-design.md §2).
# Every run is purpose = "shakedown": harness diagnostics, never results.
#
#   .venv/bin/python -m harness.shakedown run experiments/shakedown.toml --only llama-react-dev --limit 1
#
# claims: "dev", or a subset from claims/split.json ("subset20", "slice10"); take = [start, stop] slices it.
# Ollama digests are looked up from the local server and pinned automatically.
# Stage 0 (plan Task 14) may change context_window, the ~4B model, and the HF hosts.

[defaults]
step_budget = 12
max_seconds = 900
max_attempts = 3
cache = "use"
replicates = 1
concurrency = 1
max_tokens = 8192

# -- Tier 2: local volume (Ollama; concurrency 1, since 8 GB holds one KV cache) ---

[[run]]
name = "llama-react-dev"
provider = "ollama"
model = "llama3.2:3b"
context_window = 16384
claims = "dev"

[[run]]
name = "llama-single-shot-dev"
provider = "ollama"
model = "llama3.2:3b"
context_window = 16384
scaffold = "single_shot"
step_budget = 1
claims = "dev"

[[run]]
name = "llama-no-limitations-subset20"
provider = "ollama"
model = "llama3.2:3b"
context_window = 16384
tools = ["list_tables", "describe_table", "query", "submit_verdict"]
claims = "subset20"

[[run]]
name = "llama-k3-subset20"
provider = "ollama"
model = "llama3.2:3b"
context_window = 16384
claims = "subset20"
replicates = 3
cache = "bypass"

[[run]]
name = "qwen4b-react-dev"
provider = "ollama"
model = "qwen3:4b"
context_window = 16384
claims = "dev"

# -- Tier 3: the hosted slice (free tiers; limits in harness/provider_limits.toml) ---

[[run]]
name = "openrouter-nemotron-slice10"
provider = "openrouter"
model = "nvidia/nemotron-3-super-120b-a12b:free"
claims = "slice10"

[[run]]
name = "openrouter-qwen-slice10"
provider = "openrouter"
model = "qwen/qwen3.8-27b:free"
claims = "slice10"

[[run]]
name = "groq-gptoss20b-slice10"
provider = "groq"
model = "openai/gpt-oss-20b"
claims = "slice10"

[[run]]
name = "hf-gptoss120b-cerebras"
provider = "huggingface"
model = "openai/gpt-oss-120b:cerebras"
claims = "slice10"
take = [0, 5]

[[run]]
name = "hf-gptoss120b-novita"
provider = "huggingface"
model = "openai/gpt-oss-120b:novita"
claims = "slice10"
take = [5, 10]
```

- [ ] **Step 6: Run the tests to see them pass**

Run: `.venv/bin/pytest tests/test_shakedown_cli.py`
Expected: 13 passed.
Run: `.venv/bin/python -m harness.shakedown --help`. Expected: the four subcommands are listed.

- [ ] **Step 7: Run the full suite, then commit**

Run: `.venv/bin/pytest`. Note `<N>`.

```bash
git add harness/shakedown.py experiments/shakedown.toml tests/test_shakedown_cli.py env/loop.py env/smoke.py
git commit -m "Add the shakedown CLI and run plan (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

## M2: Measure and gate

### Task 14: Stage 0, measurement (about 1 hour; no code kept)

These steps need the real snapshot (`data/boston.duckdb`), Ollama, the network, and your keys. Write every number into `experiments/results/shakedown/notes.md`, under a `## Stage 0 (<date>)` heading.

- [ ] **Step 1 (you): add the two free keys** to `.env`.
  - `GROQ_API_KEY=...`, from console.groq.com.
  - `HF_TOKEN=...`: a fine-grained token with "Make calls to Inference Providers", from huggingface.co/settings/tokens. Don't buy HF credits.

  Check them:

```bash
for k in OPENROUTER_API_KEY GROQ_API_KEY HF_TOKEN; do grep -q "^$k=." .env && echo "$k set" || echo "$k MISSING"; done
```

Expected: three `set` lines.

- [ ] **Step 2: Find the largest prompt on record**

```bash
.venv/bin/python - <<'EOF'
from harness.trace import read_trajectories
[t] = read_trajectories("experiments/results/smoke/2026-09-23-nemotron-3-super-herald.jsonl")
print("largest prompt:", max(c.tokens_in for c in t.llm_calls), "tokens; all prompts:",
      sum(c.tokens_in for c in t.llm_calls), "tokens over", len(t.llm_calls), "calls")
EOF
```

Rule: `context_window` must be at least 1.25 × the largest prompt, because `OllamaModel` refuses above 0.8 × `num_ctx`. Round up to 8192, 16384 or 32768. Keep 16384 unless the largest prompt exceeds about 13,000 tokens.

- [ ] **Step 3: Pull the ~4B model and probe both local models**

```bash
ollama pull qwen3:4b
.venv/bin/python - <<'EOF'
import time, requests
prompt = "Summarize these rows.\n" + "\n".join(f"row {i}: district D{i % 13}, count {i}" for i in range(1500))
for model in ("llama3.2:3b", "qwen3:4b"):
    t = time.time()
    r = requests.post("http://localhost:11434/api/chat", timeout=1800, json={
        "model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
        "options": {"num_ctx": 16384, "temperature": 0, "num_predict": 256}}).json()
    print(f"{model}: {r['prompt_eval_count']} prompt tokens at {r['prompt_eval_count'] / (r['prompt_eval_duration'] / 1e9):.0f}/s, "
          f"{r['eval_count']} generated at {r['eval_count'] / (r['eval_duration'] / 1e9):.1f}/s, wall {time.time() - t:.0f}s")
EOF
ollama ps
sysctl vm.swapusage
```

  - **Fits** means `ollama ps` shows `100% GPU` for the model, and swap used grew by less than about 1 GB during the probe.
  - If `qwen3:4b` doesn't fit at `context_window`: run `ollama pull qwen3:1.7b`, re-run the probe with that tag, then edit the `qwen4b-react-dev` run in `experiments/shakedown.toml` to `name = "qwen1.7b-react-dev"` and `model = "qwen3:1.7b"`.
  - **Estimate the minutes per claim:** (all prompt tokens from Step 2 ÷ prompt tokens a second + 8 × 300 ÷ generated tokens a second) ÷ 60. This overestimates, because Ollama reuses the KV cache for the shared prefix.
  - If the estimate exceeds 3 minutes, set `claims = "subset20"` on the qwen run.

- [ ] **Step 4: Confirm determinism on the real snapshot**

```bash
.venv/bin/python - <<'EOF'
import json
from env.limitations import load_limitations
from env.sandbox import execute
from env.tools import Environment
sql = "SELECT DISTRICT, count(DISTINCT INCIDENT_NUMBER) FROM crime_incidents GROUP BY 1"
print("query outputs over 10 runs:", len({json.dumps(execute("data/boston.duckdb", sql).rows) for _ in range(10)}))
envs = [Environment("data/boston.duckdb", load_limitations()) for _ in range(3)]
print("describe_table outputs:", len({json.dumps(e.call("describe_table", {"table": "crime_incidents"}).content) for e in envs}))
EOF
```

Expected: `1` and `1`. Before Task 4, the first count was 20.

- [ ] **Step 5: List the HF hosts for `gpt-oss-120b`**

```bash
.venv/bin/python - <<'EOF'
import json, requests
from env.models import _api_key
data = requests.get("https://router.huggingface.co/v1/models",
                    headers={"Authorization": f"Bearer {_api_key('HF_TOKEN')}"}, timeout=30).json()
for m in data.get("data", []):
    if m.get("id") == "openai/gpt-oss-120b":
        for p in m.get("providers", []):
            print(json.dumps(p))
EOF
```

Pick two hosts whose entries show tool support and a live status. The field names come from HF, so read the printed JSON. If they aren't `cerebras` and `novita`, edit both HF runs in `experiments/shakedown.toml`, changing the model suffix and the name.

- [ ] **Step 6: Send one tiny request on each new provider**

```bash
.venv/bin/python -m env.smoke --provider groq --model openai/gpt-oss-20b --budget 2
.venv/bin/python -m env.smoke --provider huggingface --model openai/gpt-oss-120b:cerebras --budget 2
```

For the second command, use the first host you chose in Step 5. Each should print its steps and a termination.
  - A 401 means the key is wrong.
  - A Groq 413 or 429 mentioning tokens per minute on the second turn is the expected TPM finding. Record it; it isn't a failure.

- [ ] **Step 7: Commit the measurements and any plan edits**

```bash
git add experiments/results/shakedown/notes.md experiments/shakedown.toml
git commit -m "Record Stage 0 measurements for the shakedown" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 15: Stage 1 gate

- [ ] **Step 1: The whole suite, including the slow kill tests**

Run: `.venv/bin/pytest`
Expected: all pass, with 0 failures and 0 errors.

- [ ] **Step 2: The committed split still matches the curves**

Run: `.venv/bin/python -m claims.split --check`
Expected: `claims/split.json matches specs/curves.jsonl`.

- [ ] **Step 3: Tick off the spec §4 Stage 1 criteria against the tests that prove them.** Write this table into `notes.md` under `## Stage 1`:

| Stage 1 criterion | Proven by |
|---|---|
| Scorer bounds (oracle, always-abstain, always-supported, never-submits) | `tests/test_scorer_bounds.py` |
| Each fault class lands in its §3.3 class | `tests/test_shakedown_faults.py::test_transient_faults_*`, `::test_permanent_faults_*`, `::test_exhausted_retries_*`, `::test_a_request_too_big_*` |
| Agent errors stay in the trajectory | `::test_agent_mistakes_*`, `::test_unparseable_tool_arguments_*` |
| Kill at every failpoint: at most 1 repeat, and only for `response_received` | `::test_kill_then_resume_matches_an_uninterrupted_run` (15 cases) |
| Replay through the real sandbox is free | `::test_a_resumed_run_replays_query_turns_from_the_cache` |
| Re-scoring is byte-identical | `tests/test_scorer_bounds.py::test_scores_from_the_trace_file_match_scores_in_memory` |

Commit `notes.md`.

---

## M3: Local

### Task 16: Stage 2, local smoke (1 claim, then 10)

- [ ] **Step 1: One claim**

```bash
.venv/bin/python -m harness.shakedown run experiments/shakedown.toml --only llama-react-dev --limit 1
.venv/bin/python -m harness.shakedown show "$(ls -td runs/shakedown/llama-react-dev/*/ | head -1)"
```

Read the whole trajectory, and check each of the following:
  - No `!!` attempt lines with `harness:` or `unknown:`.
  - The tool calls look like what the model actually did.
  - The model never loses track of the claim. If it does, suspect `num_ctx`.
  - `finish reasons` contains no `length`. If it does, the output cap cut the model off.
  - The `seconds=` figure. Write it in `notes.md`.

- [ ] **Step 2: Ten claims** (a resume that runs 9 more)

```bash
.venv/bin/python -m harness.shakedown run experiments/shakedown.toml --only llama-react-dev --limit 10
.venv/bin/python -m harness.shakedown show "$(ls -td runs/shakedown/llama-react-dev/*/ | head -1)" | less
```

Read all 10, with the same checks. The output line must show `cache 1 hits` or more: the first claim replayed without new requests.

- [ ] **Step 3: Fix what you find.** For each bug:
  1. Copy the offending trajectory line into a test fixture under `experiments/results/smoke/`, dated.
  2. Write a failing test that reproduces the bug from that fixture or from a `ScriptPoster` script.
  3. Fix it, run the full suite, and commit as `Fix <what> found in the Stage 2 smoke (<N> tests)`.

  Note that the run ID changes after a commit, so the next `run` writes a fresh directory. The shared cache makes it replay for free wherever prompts are unchanged.

- [ ] **Step 4: Pass bar.** 10 claims with no `harness:` or `unknown:` class, and every trajectory reads as plausible. Record the minutes per claim in `notes.md` and commit it.

---

### Task 17: Stage 3, local volume (about 2–3 overnight sessions)

- [ ] **Step 1: Start the local runs.** `caffeinate` keeps the Mac awake.

```bash
mkdir -p runs/shakedown
caffeinate -i .venv/bin/python -m harness.shakedown run experiments/shakedown.toml \
  --only llama-react-dev llama-single-shot-dev llama-no-limitations-subset20 llama-k3-subset20 qwen4b-react-dev \
  2>&1 | tee -a runs/shakedown/stage3.log
```

If Stage 0 renamed the qwen run, use the new name here.

- [ ] **Step 2: Kill it for real once.** About 20 claims into `llama-react-dev`, run `pkill -9 -f "harness.shakedown run"` from a second terminal. Then re-run the Step 1 command. It resumes. Check for duplicate fetches:

```bash
.venv/bin/python -c "
import glob
from harness.runlog import duplicate_fetches
for p in sorted(glob.glob('runs/shakedown/*/*/requests.jsonl')):
    print(p, sum(n - 1 for n in duplicate_fetches(p).values()))"
```

Expected: at most `1` for `llama-react-dev`, and `0` for everything else.

- [ ] **Step 3: Replay a finished run for free.** Do this without committing in between, so the run ID stays the same.

```bash
D="$(ls -td runs/shakedown/llama-react-dev/*/ | head -1)"; D="${D%/}"
mv "$D" "$D.first"
.venv/bin/python -m harness.shakedown run experiments/shakedown.toml --only llama-react-dev
test ! -s "$D/requests.jsonl" && echo "replay sent 0 requests"
.venv/bin/python - "$D" <<'EOF'
import sys
from pathlib import Path
from harness.trace import read_trajectories
def comparable(path):
    out = {}
    for t in read_trajectories(path):
        d = t.model_dump(mode="json")
        for c in d["llm_calls"]:
            c.pop("latency_ms"); c.pop("cached")
        for c in d["tool_calls"]:
            c.pop("latency_ms")
        out[d["claim_id"]] = d
    return out
new = Path(sys.argv[1]); old = Path(sys.argv[1] + ".first")
a, b = comparable(old / "trajectories.jsonl"), comparable(new / "trajectories.jsonl")
diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
print("identical" if not diff else f"different: {diff[:10]}")
EOF
```

Expected: `replay sent 0 requests` and `identical`. The only allowed differences are claims that ended in `timeout` in the first run: replayed from the cache, they run faster and can get further. List any such claims in `notes.md`.

- [ ] **Step 4: Check that the replicates are real repeats**

```bash
for d in runs/shakedown/llama-k3-subset20/*/; do echo "$d $(grep -c '"outcome":"ok"' "$d/requests.jsonl")"; done
```

Expected: three directories, each with a count above 0. None of them replayed another replicate.

- [ ] **Step 5: Score and report**

```bash
.venv/bin/python -m harness.shakedown score
.venv/bin/python -m harness.shakedown report --out experiments/results/shakedown/tables.md
```

Check each spec §4 Stage 3 criterion against `tables.md`, and record the outcome in `notes.md`:
  - `Unexplained (unknown or harness classes): 0.`
  - Every dev claim is either scorable or appears as an attempt.
  - Every metric column is non-zero somewhere. If `value_in_range` or `limitation_citation_f1` are 0 for every local run, write down that Tier 1 and Tier 3 cover them instead.
  - The cache hit rate is shown per arm.
  - The retrieval-path table is filled in.

- [ ] **Step 6: Audit the guard by hand.** For each of the 20 rejections listed in `tables.md`, decide whether an analyst could legitimately need that SQL, and record the verdict in `notes.md`.
  - For each "yes" (a false positive), write a failing test in `tests/test_guard_malicious.py`. Add a `TestLegitimate` class if there isn't one, asserting that `validate(sql, tables)` accepts the query.
  - Fix `env/guard.py`, run the full suite, and commit as `Fix a guard false positive found in Stage 3 (<N> tests)`.

- [ ] **Step 7: Fix any other bugs** the same way as Task 16 Step 3. Then commit `notes.md` and `tables.md`.

---

## M4: Hosted

### Task 18: Stage 4, the hosted slice (at most 5 calendar days; can overlap Task 17)

- [ ] **Step 1: Start the hosted runs.** Use the names as Stage 0 left them.

```bash
.venv/bin/python -m harness.shakedown run experiments/shakedown.toml \
  --only openrouter-nemotron-slice10 openrouter-qwen-slice10 groq-gptoss20b-slice10 hf-gptoss120b-cerebras hf-gptoss120b-novita \
  2>&1 | tee -a runs/shakedown/stage4.log; echo "exit $?"
```

Exit `3` means a quota stopped a run, and the `STOPPED:` line says when it resets (OpenRouter and Groq reset at UTC midnight). Run the same command again after the reset, once a day, until it exits 0 or 5 days have passed. Note that `tee` masks the Python exit code, so read the `STOPPED:` lines instead.

- [ ] **Step 2: Check that the quota path worked end to end.** At least one `STOPPED: ... quota ...` line must appear in `stage4.log`, followed by a successful resume. Then re-run the duplicate-fetch check from Task 17 Step 2. Expected: `0` for every hosted run.

- [ ] **Step 3: Reconcile tokens with the providers**

```bash
.venv/bin/python - <<'EOF'
import glob, requests
from env.models import _api_key
from harness.trace import read_trajectories
key = _api_key("OPENROUTER_API_KEY")
for path in sorted(glob.glob("runs/shakedown/openrouter-*/*/trajectories.jsonl")):
    for t in list(read_trajectories(path))[:2]:
        for c in [c for c in t.llm_calls if not c.cached and c.response_id][:3]:
            g = requests.get("https://openrouter.ai/api/v1/generation", params={"id": c.response_id},
                             headers={"Authorization": f"Bearer {key}"}, timeout=30).json().get("data", {})
            print(c.response_id, "trace", c.tokens_in, c.tokens_out, "| openrouter",
                  g.get("tokens_prompt"), g.get("tokens_completion"), "native",
                  g.get("native_tokens_prompt"), g.get("native_tokens_completion"))
EOF
```

  - For HF, compare the total tokens in the HF runs' `requests.jsonl` with the usage page at huggingface.co/settings/inference-providers/overview, and confirm the billing page shows $0.00 charged.
  - Record the differences in `notes.md`.

- [ ] **Step 4: Check the pass bar** (spec §4 Stage 4). Each provider has at least 1 scorable trajectory, or a classified reason it can't have one. For example, if Groq rejects every episode as too large for 8K tokens a minute, that's a finding. Re-run `score` and `report --out experiments/results/shakedown/tables.md`, fix any bugs as in Task 16 Step 3, and commit `notes.md` and `tables.md`.

---

## M5: Exit

### Task 19: The shakedown report and the records

- [ ] **Step 1: Gather the scoring-contract evidence**

```bash
.venv/bin/python - <<'EOF'
import glob
from env.limitations import load_limitations
from harness.ground_truth import load_ground_truth
from harness.trace import read_trajectories
truths = load_ground_truth(load_limitations())
misses = near = 0
for path in glob.glob("runs/shakedown/*/*/trajectories.jsonl"):
    for t in read_trajectories(path):
        truth = truths.get(t.claim_id)
        if not (t.verdict and t.verdict.computed_value is not None and truth and truth.decision.value_range):
            continue
        low, high = truth.decision.value_range
        value = t.verdict.computed_value
        if not low <= value <= high:
            misses += 1
            if min(abs(value - low), abs(value - high)) <= 0.05 * max(1.0, abs(low), abs(high)):
                near += 1
print(f"value_in_range misses: {misses}; within 5% of the range: {near}")
EOF
```

- [ ] **Step 2: Write `experiments/SHAKEDOWN.md`.** Open it with this banner:

  > **These are harness diagnostics from unpinned and small models. They are not results.**

  Then add these sections, in this order (spec §5):
  1. What ran: the run table from `tables.md`.
  2. Stage outcomes against spec §4, stage by stage, with pass or fail and any notes.
  3. The error-class table by provider, and the unexplained count.
  4. Every bug found, with the commit that fixed it and the test that pins it.
  5. Timings: minutes per claim for each local model, and the hosted latencies.
  6. The token check against the providers (Task 18 Step 3).
  7. The guard audit (Task 17 Step 6).
  8. What the evidence says about the three open scoring-contract issues: the `value_in_range` tolerance (from Step 1), citations over-required by table, and the `computed_value` unit contract. Include the 4 infinite-range claims.

  Don't include accuracy tables per model.

- [ ] **Step 3: Keep one fixture per new failure mode.** Copy one real trajectory line for each newly found failure mode to `experiments/results/smoke/<YYYY-MM-DD>-<model>-<failure>.jsonl`.

- [ ] **Step 4: Update the records**
  - **`STATUS.md`:**
    - §1 Snapshot: test count, LLM calls.
    - §2: mark `harness/runner.py` and `harness/cache.py` Done.
    - §3: add any issue left open, with its reason.
    - §5: tick the Phase 4–5 items this plan completed. That includes B7, the runner, the cache, ground truth and the DoD. Leave "decide how to pay for real runs" open.
    - §6: add a done-log row.
    - Also add a new §4m, pointing at `experiments/SHAKEDOWN.md`.
  - **`README.md`:** update the test count in the Status line.

- [ ] **Step 5: Final suite and commit**

Run: `.venv/bin/pytest`. Expected: all pass. Note `<N>`.

```bash
git add experiments/SHAKEDOWN.md experiments/results/shakedown/ experiments/results/smoke/ STATUS.md README.md
git commit -m "Add the shakedown report: Phase 5 accepted (<N> tests)" -m "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```
