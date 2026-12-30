"""Runs a part of the evaluation. It picks up where it stopped, and keeps to the money.

    python -m opencontext_eval.run trial        # 5 practice questions on every setup, 3 claims on each copy
    python -m opencontext_eval.run money        # what the trial cost, and what fits. Free
    python -m opencontext_eval.run key CURVES   # the day's answers for the claims, from a fresh specs.run. Free
    python -m opencontext_eval.run claims       # part B
    python -m opencontext_eval.run questions    # part A
    python -m opencontext_eval.run second       # part A's questions once more

``trial`` and ``questions`` can also ask a free model at OpenRouter instead of Claude, with
``--model maker/name:free``. Its runs go in a folder of their own,
``runs/opencontext/models/<maker>_<name>/``. Any other ID is refused, so no credit is spent.

``--setup city`` runs only that one, ``--limit 2`` only the first two of each kind; a
later, larger run goes on from there. Exit codes: 0 complete, 3 stopped early (run the
same command again), 1 something was given up or isn't ready.

A part lives in ``runs/opencontext/parts/<part>/``: its day (``part.json``), every reply
of the City's site (``portal.sqlite``), the day's answers, and one folder per run. Run
again after midnight, it still has the same day, the same data and the same answers.
What was paid for is never paid for twice: each reply of the model is kept too.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from claims.corpus import CORPUS_VERSION, load_corpus
from claims.split import claims_in, load_split
from env.limitations import load_limitations
from env.loop import Model, Task
from env.models import PROVIDERS
from env.tools import ToolSpec
from harness import shakedown
from harness.budget import SpendLedger
from harness.cache import ResponseCache
from harness.config import RunConfig, RunIdentity
from harness.ground_truth import CURVES_PATH, load_ground_truth
from harness.quota import QuotaGate, load_limits
from harness.runlog import JsonlLog
from harness.runner import RunOutcome, run
from harness.score import SCORER_VERSION
from harness.shakedown import claude_stack, git_state, hosted_stack, open_gate, run_dirs
from harness.trace import Trajectory, read_trajectories
from opencontext_eval.answers import AnswerSheet, BadReading, work_out
from opencontext_eval.client import CopyClient
from opencontext_eval.environment import (
    CLAIM_PROMPT_ID,
    QUESTION_PROMPT_ID,
    CopyEnvironment,
    LiveClaimScaffold,
    QuestionScaffold,
    QuestionTask,
    ReplyLog,
)
from opencontext_eval.grade import GRADER_VERSION
from opencontext_eval.portal import Portal
from opencontext_eval.questions import PRACTICE, QUESTIONS, Question, load_questions, set_id
from opencontext_eval.recorder import PortalOutage, Recorder
from opencontext_eval.servers import COPIES, StartFailed, serve

__all__ = ["AI", "CLAUDE", "Job", "MoneyPlan", "NotReady", "Part", "Settled", "answers_for", "carry_out", "claims_for", "claims_key", "folder_of", "free_ai",
           "free_model", "listed_models", "money_for", "open_part", "paid_model", "plan_money", "trial_costs", "trial_items", "used_all_steps"]

PARTS = Path("runs/opencontext/parts")
MODELS = Path("runs/opencontext/models")
"""Other AIs, a folder each, laid out like PARTS. The runs in PARTS are never touched by them."""
LIMITS = Path("experiments/opencontext/limits.toml")
CLAIMS_KEY = Path("experiments/opencontext/claims-key.json")

SETUPS = ("alone", *COPIES)
"""The AI on its own, then with each copy. Questions go to all three, claims only to the copies."""

MODEL, EFFORT, MAX_TOKENS = "claude-haiku-5-5", "medium", 8192
STEPS = 15
"""For the trial. What counts uses the number settled after it (``limits.toml``)."""
AT_ONCE = 3
_LONGEST_S = 3600.0
"""For one question. A slow City is not a wrong answer, so this is generous."""
_PASSES = 4

KEEP_USD = 0.25
"""Kept for runs that have to be done again."""
TRIAL_USD = 0.40
"""The most one start of the trial may spend. We expect $0.05 to $0.25."""


class NotReady(RuntimeError):
    """Something has to be done before this can run."""


# -- who is asked ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AI:
    model: str
    provider: str
    effort: str | None = None
    version: str | None = None
    """The provider's permanent name for it, with a date, where ``model`` alone doesn't fix the version."""


CLAUDE = AI(MODEL, "anthropic", effort=EFFORT)


def listed_models() -> list[dict[str, Any]]:
    """What OpenRouter offers today. Anyone may ask: no key is sent."""
    import requests

    reply = requests.get(f"{PROVIDERS['openrouter']['base_url']}/models", timeout=60)
    reply.raise_for_status()
    return reply.json()["data"]


def free_ai(model: str) -> AI:
    """A free model at OpenRouter. The owner's credit there raises the daily limit; it is not
    for spending, so anything with a price is refused."""
    if not model.endswith(":free"):
        raise NotReady(f"{model}: only a model whose ID ends in :free may be asked, so that no credit is spent")
    listed = next((m for m in listed_models() if m["id"] == model), None)
    if listed is None:
        raise NotReady(f"{model}: OpenRouter doesn't offer it today")
    if any(float(price) for price in listed["pricing"].values()):
        raise NotReady(f"{model}: it has a price now: {listed['pricing']}")
    if "tools" not in listed["supported_parameters"]:
        raise NotReady(f"{model}: it can't use tools")
    if not re.search(r"\d{8}$", listed["canonical_slug"]):
        raise NotReady(f"{model}: OpenRouter gives no dated name for its version, only {listed['canonical_slug']}")
    return AI(model, "openrouter", version=listed["canonical_slug"])


def folder_of(model: str) -> Path:
    return MODELS / model.removesuffix(":free").replace("/", "_")


# -- a part ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    name: str
    day: date
    folder: Path


def open_part(name: str, root: Path | None = None, today: date | None = None) -> Part:
    folder = (root or PARTS) / name
    record = folder / "part.json"
    if not record.exists():
        folder.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"part": name, "day": (today or date.today()).isoformat()}) + "\n", encoding="utf-8")
    return Part(name, date.fromisoformat(json.loads(record.read_text(encoding="utf-8"))["day"]), folder)


@dataclass(frozen=True)
class Job:
    """One setup, asked one kind of thing: one run."""

    part: Part
    setup: str
    """``alone``, or a copy: ``city``, ``active``."""
    kind: Literal["questions", "claims"]
    tasks: Sequence[QuestionTask | Task]
    steps: int
    purpose: Literal["publish", "shakedown"]
    key_sha256: str
    """The hash of the day's answers."""
    corpus: str
    """Which version of the questions or claims."""
    replicate: int = 0
    ai: AI = CLAUDE

    @property
    def name(self) -> str:
        return f"{self.setup}-{self.kind}"


def _identity(job: Job, toolset: Sequence[ToolSpec], git: tuple[str, bool]) -> RunIdentity:
    config = RunConfig(
        model=job.ai.model, model_digest=job.ai.version, provider=job.ai.provider, temperature=None, effort=job.ai.effort,
        max_tokens=MAX_TOKENS, step_budget=job.steps,
        prompt_template_id=QUESTION_PROMPT_ID if job.kind == "questions" else CLAIM_PROMPT_ID,
        tools_enabled=tuple(t.name for t in toolset), purpose=job.purpose)
    return RunIdentity(
        config=config, snapshot_sha256=job.key_sha256, git_sha=git[0], git_dirty=git[1],
        scorer_version=GRADER_VERSION if job.kind == "questions" else SCORER_VERSION, corpus_version=job.corpus, replicate_index=job.replicate,
        tool_source=COPIES[job.setup].source if job.setup in COPIES else job.setup, data_day=job.part.day.isoformat())


ModelFor = Callable[[Job, RunIdentity, Sequence[ToolSpec], Path], Model]


def carry_out(
    job: Job,
    *,
    client: CopyClient | None,
    model_for: ModelFor,
    git: tuple[str, bool],
    outages: Callable[[], int] = lambda: 0,
    revive: Callable[[], None] = lambda: None,
    at_once: int = AT_ONCE,
) -> tuple[RunOutcome, Path]:
    """Ask whatever this job has not answered yet. Returns how it ended, and its folder."""
    questions = job.kind == "questions"
    env = CopyEnvironment("submit_answer" if questions else "submit_verdict", client=client, outages=outages, revive=revive)
    scaffold = QuestionScaffold(job.part.day, alone=client is None) if questions else LiveClaimScaffold(job.part.day)
    toolset = env.specs(scaffold.tools_for_step(0, job.steps, env))
    identity = _identity(job, toolset, git)
    folder = job.part.folder / job.name / identity.run_id[:16]
    folder.mkdir(parents=True, exist_ok=True)
    env.replies = ReplyLog(folder / "replies.jsonl")
    model = model_for(job, identity, toolset, folder)
    # One pass asks each unanswered item once. What failed for a passing reason is asked
    # again here, not left for the next command. An outage costs no attempt, at the City or
    # at the AI's provider.
    for _ in range(_PASSES):
        outcome = run(identity, job.tasks, model=model, env=env, scaffold=scaffold, out_dir=folder,
                      concurrency=at_once, max_seconds=_LONGEST_S, not_counted=("harness:PortalDown", "infra:transient"))
        if outcome.stopped or not outcome.incomplete:
            break
    return outcome, folder


# -- what is asked ------------------------------------------------------------------------------


def answers_for(part: Part, questions: Sequence[Question], portal: Portal, name: str) -> AnswerSheet:
    """The day's answers: worked out before the first run, and kept."""
    kept = part.folder / "answers-before.json"
    if kept.exists() and (sheet := AnswerSheet.load(kept)).set_id == name:
        return sheet
    sheet = work_out(questions, portal, part.day, set_id=name)
    sheet.save(kept)
    return sheet


def _clear_claims() -> list[str]:
    """The practice claims every fair way of counting agrees on."""
    truths = load_ground_truth(load_limitations())
    return [i for i in claims_in("dev", load_split()) if truths[i].is_determinate]


def claims_for(n: int) -> tuple[str, ...]:
    """All the clear practice claims, or a fixed random draw of them."""
    clear = _clear_claims()
    if n > len(clear):
        raise ValueError(f"there are {len(clear)} practice claims with a clear answer, not {n}")
    return tuple(clear) if n == len(clear) else tuple(sorted(random.Random(20261226).sample(clear, n)))


NOT_CLEAR = {
    "hand-bostoncom-20241229-gunfire-down-14":
        "two City tables measure gunfire and disagree: crime reports marked as gunfire fell 23% (the claim is false), "
        "the Shots Fired table fell 17% (it is true)",
}
"""Claims with no clear answer in all of the City's data, whatever the day. Our own tools
only counted crime reports. See the changes at the end of PLAN.md."""


def claims_key(curves: Path, day: date) -> dict[str, Any]:
    """The day's answer for each clear claim. One that is no longer clear, or whose answer
    flipped, is left out of everything."""
    docs = load_limitations()
    before, now = load_ground_truth(docs), load_ground_truth(docs, path=curves)
    labels, left_out = {}, {}
    for claim in _clear_claims():
        then, today = before[claim].decision.derived, now[claim].decision.derived
        if claim in NOT_CLEAR:
            left_out[claim] = NOT_CLEAR[claim]
        elif then == today:
            labels[claim] = str(today)
        else:
            left_out[claim] = f"was {then}, is now {today}"
    return {"day": day.isoformat(), "corpus": CORPUS_VERSION, "labels": labels, "left_out": left_out,
            "curves_sha256": hashlib.sha256(Path(curves).read_bytes()).hexdigest()}


def trial_items() -> tuple[tuple[Question, ...], tuple[str, ...]]:
    """One question of each kind, and three practice claims that have no clear answer, so
    nothing that counts is looked at before the instructions are frozen."""
    clear = set(_clear_claims())
    return load_questions(PRACTICE)[:5], tuple([i for i in claims_in("dev", load_split()) if i not in clear][:3])


def _claim_tasks(ids: Iterable[str], day: date) -> tuple[Task, ...]:
    corpus = load_corpus()
    return tuple(Task.from_claim(corpus[i], day) for i in ids)


# -- the money -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Settled:
    """Fixed after the trial and committed, so it is part of every run that counts."""

    steps: int
    claims: int
    questions_usd: float


def load_settled() -> Settled:
    if not LIMITS.exists():
        raise NotReady(f"{LIMITS.name} is missing: run the trial, look at `money`, and settle the limits first")
    return Settled(**tomllib.loads(LIMITS.read_text(encoding="utf-8")))


def money_for(what: str, settled: Settled | None) -> SpendLedger:
    """The spending ledger, with this part's own limit on top of the cap for everything."""
    cap = load_limits("anthropic", MODEL).max_usd
    if cap is None:
        raise NotReady("no max_usd for anthropic in provider_limits.toml: a paid provider needs a cap")
    if what == "claims" and settled is not None:
        cap -= settled.questions_usd + KEEP_USD
    if what == "second":
        cap -= KEEP_USD
    ledger = SpendLedger(shakedown.ROOT / "budget" / "anthropic.sqlite", cap_usd=cap)
    if what == "trial":
        ledger.cap_usd = min(cap, ledger.spent() + TRIAL_USD)
    return ledger


def paid_model(cache: ResponseCache, ledger: SpendLedger) -> ModelFor:
    def build(job: Job, identity: RunIdentity, toolset: Sequence[ToolSpec], folder: Path) -> Model:
        return claude_stack(identity.config, cache, toolset, log=JsonlLog(folder / "requests.jsonl"), ledger=ledger,
                            label=f"opencontext/{job.part.name}/{job.name}/{identity.short_run_id}", replicate_index=job.replicate or None)

    return build


def free_model(cache: ResponseCache, gate: QuotaGate) -> ModelFor:
    """One gate for every setup: the limits are the account's, not each run's."""
    def build(job: Job, identity: RunIdentity, toolset: Sequence[ToolSpec], folder: Path) -> Model:
        return hosted_stack(identity.config, cache, log=JsonlLog(folder / "requests.jsonl"), gate=gate, replicate_index=job.replicate or None)

    return build


@dataclass(frozen=True)
class MoneyPlan:
    claims: int
    questions_usd: float
    claims_usd: float
    left_usd: float
    fits: bool


def plan_money(per_run: Mapping[tuple[str, str], float], left_usd: float, *, keep: float = KEEP_USD, margin: float = 1.25) -> MoneyPlan:
    """Part A first: all 60 questions. Then as many claims as the rest pays for: 81, or 40."""
    for setup, kind in [(s, "questions") for s in SETUPS] + [(s, "claims") for s in COPIES]:
        if (setup, kind) not in per_run:
            raise NotReady(f"the trial has nothing finished for {setup}, {kind}")
    questions = margin * 60 * sum(per_run[setup, "questions"] for setup in SETUPS)
    for claims in (81, 40):
        claims_usd = margin * claims * sum(per_run[setup, "claims"] for setup in COPIES)
        if questions + claims_usd + keep <= left_usd:
            return MoneyPlan(claims, questions, claims_usd, left_usd, True)
    return MoneyPlan(claims, questions, claims_usd, left_usd, False)


def used_all_steps(trajectories: Iterable[Trajectory], budget: int) -> float:
    """The share that ran out of steps and had to be told to finish."""
    ended = list(trajectories)
    return sum(any(c.step >= budget for c in t.llm_calls) for t in ended) / len(ended) if ended else 0.0


@dataclass(frozen=True)
class TrialCosts:
    per_run: dict[tuple[str, str], float]
    runs: int
    all_steps: float
    requests: int
    long_requests: int
    """Over 100,000 tokens, where Haiku costs five times as much."""


def trial_costs(folder: Path) -> TrialCosts:
    """From the run records, so a replayed turn counts at what it cost the first time."""
    per_run, every = {}, []
    for run_dir in run_dirs(folder):
        ended = list(read_trajectories(run_dir / "trajectories.jsonl"))
        setup, _, kind = run_dir.parent.name.partition("-")
        if ended:
            per_run[setup, kind] = sum(t.total_cost_usd for t in ended) / len(ended)
        every += ended
    calls = [c for t in every for c in t.llm_calls]
    return TrialCosts(per_run, len(every), used_all_steps(every, STEPS), len(calls), sum(c.tokens_in > 100_000 for c in calls))


# -- command line ---------------------------------------------------------------------------------------


def _frozen_questions() -> tuple[Question, ...]:
    if not QUESTIONS.exists():
        raise NotReady(f"there are no questions yet: {QUESTIONS.name} is missing")
    if not tomllib.loads(QUESTIONS.read_text(encoding="utf-8")).get("frozen"):
        raise NotReady(f'the questions are not frozen: the owner reads them first, then {QUESTIONS.name} gets frozen = "<date>"')
    return load_questions(QUESTIONS)


def _day_key() -> dict[str, Any]:
    if not CLAIMS_KEY.exists():
        raise NotReady(f"{CLAIMS_KEY.name} is missing: work out the day's answers for the claims first")
    return json.loads(CLAIMS_KEY.read_text(encoding="utf-8"))


def _jobs(what: str, recorder: Recorder, part: Part, settled: Settled | None, questions: Sequence[Question], claims: Sequence[str], limit: int | None, ai: AI = CLAUDE) -> list[Job]:
    """Everything this part asks, for every setup."""
    counts: dict[str, Any] = {"purpose": "shakedown" if what == "trial" else "publish", "steps": settled.steps if settled else STEPS, "ai": ai}
    jobs = []
    if questions:
        name = set_id(PRACTICE if what == "trial" else QUESTIONS)
        sheet = answers_for(part, questions, Portal(recorder.answer), name)
        tasks = tuple(QuestionTask(q.id, q.ask) for q in questions)[:limit]
        jobs += [Job(part, setup, "questions", tasks, key_sha256=sheet.sha256, corpus=name, replicate=int(what == "second"), **counts) for setup in SETUPS]
    if claims:
        key = hashlib.sha256((CURVES_PATH if what == "trial" else CLAIMS_KEY).read_bytes()).hexdigest()
        jobs += [Job(part, setup, "claims", _claim_tasks(claims, part.day)[:limit], key_sha256=key, corpus=CORPUS_VERSION, **counts) for setup in COPIES]
    return jobs


def _run_part(what: str, setups: Sequence[str] | None, limit: int | None, model: str | None = None) -> int:
    git, ai = git_state(), free_ai(model) if model else CLAUDE
    settled = None
    if what == "trial":
        questions, claims = trial_items()
        if model:
            claims = ()  # it will only be asked questions
    else:
        settled = load_settled()
        if what == "claims":
            labels = _day_key()["labels"]
            questions, claims = (), [i for i in claims_for(settled.claims) if i in labels]
        else:
            questions, claims = _frozen_questions(), ()
        if git[1]:
            raise NotReady("commit first: a run that counts is tied to a commit, and there are changes that aren't in one")

    part = open_part("questions" if what == "second" else what, folder_of(model) if model else None)
    cache = ResponseCache(shakedown.ROOT / "cache" / "responses.sqlite")
    codes = []
    with ExitStack() as stack:
        stack.callback(cache.close)
        if model:
            gate = open_gate(ai.provider, ai.model)
            model_for = free_model(cache, gate)
            before = after = lambda: f"{gate.left_today()} free requests left today"
        else:
            ledger = money_for(what, settled)
            stack.callback(ledger.close)
            model_for = paid_model(cache, ledger)
            before, after = lambda: f"${ledger.cap_usd - ledger.spent():.2f} to spend here", lambda: f"${ledger.spent():.4f} spent in all"
        recorder = stack.enter_context(Recorder(part.folder / "portal.sqlite"))
        jobs = [j for j in _jobs(what, recorder, part, settled, questions, claims, limit, ai) if setups is None or j.setup in setups]
        running = {name: stack.enter_context(serve(COPIES[name], recorder.url, part.folder / "servers"))
                   for name in dict.fromkeys(j.setup for j in jobs) if name in COPIES}
        print(f"{part.name}, {part.day}: {', '.join(f'{j.name} ({len(j.tasks)})' for j in jobs)}. {before()}.", flush=True)

        def one_setup(setup: str) -> None:
            server = running.get(setup)
            for job in (j for j in jobs if j.setup == setup):
                outcome, folder = carry_out(
                    job, client=CopyClient(server.url) if server else None, model_for=model_for, git=git,
                    outages=lambda: recorder.outages, revive=server.restart if server else lambda: None)
                codes.append(0 if outcome.complete else 3 if outcome.stopped or not outcome.gave_up else 1)
                cost = sum(t.total_cost_usd for t in read_trajectories(folder / "trajectories.jsonl"))
                print(f"{job.name}: {outcome.scorable} of {len(job.tasks)} answered for ${cost:.4f}"
                      + (f", given up: {', '.join(outcome.gave_up)}" if outcome.gave_up else "")
                      + (f", still to ask: {', '.join(outcome.incomplete)}" if outcome.incomplete else "")
                      + (f"\n  stopped: {outcome.stopped}" if outcome.stopped else "") + f"\n  {folder}", flush=True)

        # The setups run side by side, so that both copies meet the City on equal terms.
        with ThreadPoolExecutor(max(1, len({j.setup for j in jobs}))) as pool:
            list(pool.map(one_setup, dict.fromkeys(j.setup for j in jobs)))
        print(f"the City failed to answer {recorder.outages} requests. {after()}.")
    return 1 if 1 in codes else 3 if 3 in codes else 0


def _money() -> int:
    trial = trial_costs(PARTS / "trial")
    ledger = money_for("questions", None)
    left = ledger.cap_usd - ledger.spent()
    ledger.close()
    print(f"The trial: {trial.runs} runs.")
    for (setup, kind), usd in sorted(trial.per_run.items()):
        print(f"  {setup}, {kind}: ${usd:.4f} each")
    print(f"  {trial.all_steps:.0%} used all {STEPS} steps (over 10%: raise the limit to 20)")
    print(f"  {trial.long_requests} of {trial.requests} requests passed 100,000 tokens, where Haiku costs five times as much")
    plan = plan_money(trial.per_run, left)
    print(f"${left:.4f} left. 60 questions on three setups: up to ${plan.questions_usd:.2f}. {plan.claims} claims on two copies: up to ${plan.claims_usd:.2f}. "
          f"Kept for runs done again: ${KEEP_USD:.2f}.\n" + ("It fits." if plan.fits else "It does NOT fit: ask the owner."))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m opencontext_eval.run", description="Run a part of the OpenContext evaluation, within the money.")
    sub = parser.add_subparsers(dest="what", required=True)
    for what in ("trial", "claims", "questions", "second"):
        command = sub.add_parser(what)
        command.add_argument("--setup", action="append", choices=SETUPS, help="only this one (can be given again)")
        command.add_argument("--limit", type=int, metavar="N", help="only the first N of each kind")
        if what in ("trial", "questions"):
            command.add_argument("--model", metavar="ID", help="a free model at OpenRouter to ask instead of Claude, such as maker/name:free")
    sub.add_parser("money")
    key = sub.add_parser("key")
    key.add_argument("curves", type=Path, help="curves.jsonl from a fresh python -m specs.run")
    args = parser.parse_args(argv)
    try:
        if args.what == "money":
            return _money()
        if args.what == "key":
            found = claims_key(args.curves, open_part("claims").day)
            CLAIMS_KEY.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
            print(f"{len(found['labels'])} claims in {CLAIMS_KEY}; left out: {found['left_out'] or 'none'}")
            return 0
        return _run_part(args.what, args.setup, args.limit, getattr(args, "model", None))
    except (NotReady, StartFailed, BadReading) as err:
        print(f"stopped: {err}", file=sys.stderr)
        return 1
    except PortalOutage as err:
        print(f"stopped: {err}. Try again later.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
