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
from collections.abc import Collection, Sequence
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


def _counted_attempts(records: Any, not_counted: Collection[str] = ()) -> Counter[str]:
    """Attempts charged against ``max_attempts``. A quota stop never sent a
    request -- the gate refused it locally -- so it is evidence, not a failed
    try, and must not use up a claim's attempts or land it in ``gave_up``."""
    return Counter(r["claim_id"] for r in records if r["error_class"] not in {"infra:quota_exhausted", *not_counted})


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
    not_counted: Collection[str] = (),
) -> RunOutcome:
    """``not_counted``: error classes that don't use up one of a claim's attempts, on top
    of a spent quota. An outage of something the tools depend on, for one."""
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
    tries = _counted_attempts(attempts.read(), not_counted)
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
    tries = _counted_attempts(attempts.read(), not_counted)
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
