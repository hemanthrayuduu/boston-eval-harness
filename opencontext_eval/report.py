"""The results, and the tables made from them.

    python -m opencontext_eval.report suggest   # a first guess at each cause that isn't settled yet
    python -m opencontext_eval.report           # collect the finished runs into results.json

What is kept, for each setup and each item: right or wrong, what was said, the cause if
it was wrong, the steps and the cost. The copies' replies stay on this Mac, because the
City's tables name private people.

Nothing is quietly left out. An item with no answer, a wrong answer with no cause, or a
run that doesn't count stops this and is named.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.runlog import JsonlLog
from harness.shakedown import run_dirs
from harness.trace import Trajectory, read_trajectories
from opencontext_eval.environment import ReplyLog
from opencontext_eval.grade import Cause, interval, suggest_cause
from opencontext_eval.run import CLAIMS_KEY, PARTS, NotReady
from opencontext_eval.servers import COPIES

__all__ = ["Places", "collect", "suggestions", "tables"]

RESULTS = Path("experiments/opencontext/results.json")

DECEMBER = {"december, on its own": "haiku-single-shot-dev", "december, our tools": "haiku-react-dev"}
"""The same AI on the same claims in December, for comparison: with no data, and with the
tools we built for these claims."""

NAMES = {
    "december, on its own": "AI on its own, December",
    "city": "**AI with the City's copy**",
    "active": "**AI with the active copy**",
    "december, our tools": "AI with our own tools, December",
}
_OPPOSITE = {"supported": "contradicted", "contradicted": "supported"}


@dataclass(frozen=True)
class Places:
    """Where everything is read from."""

    parts: Path = PARTS
    key: Path = CLAIMS_KEY
    december: Path = Path("runs/shakedown")
    causes: Path = Path("experiments/opencontext/causes.toml")


# -- reading the runs -------------------------------------------------------------------------


@dataclass(frozen=True)
class Ran:
    """The newest run of one setup, with something for every item."""

    folder: Path
    identity: Mapping[str, Any]
    ended: Mapping[str, Trajectory]
    crashed: frozenset[str]
    """Asked three times, and the copy crashed each time."""


def _newest(part: Path, name: str, items: Iterable[str]) -> Ran:
    folder = next((d for d in run_dirs(part) if d.parent.name == name), None)
    if folder is None:
        raise NotReady(f"{name}: it has not been run")
    identity = json.loads((folder / "run.json").read_text(encoding="utf-8"))["identity"]
    ended = {t.claim_id: t for t in read_trajectories(folder / "trajectories.jsonl")}
    tries: dict[str, list[str]] = {}
    for attempt in JsonlLog(folder / "attempts.jsonl").read():
        tries.setdefault(attempt["claim_id"], []).append(attempt["error_class"])
    crashed, unanswered = set(), []
    for item in items:
        if item not in ended:
            counted = [e for e in tries.get(item, []) if e != "harness:PortalDown"]
            if len(counted) >= 3 and set(counted) == {"harness:CopyCrashed"}:
                crashed.add(item)
            else:
                unanswered.append(item)
    if unanswered:
        raise NotReady(f"{name}: no answer yet for {', '.join(unanswered)}")
    return Ran(folder, identity, ended, frozenset(crashed))


def _that_counts(ran: Ran, name: str) -> Ran:
    if ran.identity["config"]["purpose"] != "publish" or ran.identity["git_dirty"]:
        raise NotReady(f"{name}: a trial, or a run with uncommitted changes, never counts")
    return ran


# -- causes ----------------------------------------------------------------------------------------

_CRASHED = Cause("tool", "a call failed", "the copy crashed, three times")


def _settled(path: Path, part: str) -> dict[tuple[str, str], Cause]:
    """The causes a person has settled, by setup and item."""
    if not path.exists():
        return {}
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("cause", [])
    return {(c["setup"], c["item"]): Cause(c["whose"], c["what"], c.get("note", "")) for c in entries if c["part"] == part}


def _give_causes(rows: Sequence[dict[str, Any]], causes: Mapping[tuple[str, str], Cause], crashed: Mapping[str, frozenset[str]]) -> None:
    """Every wrong answer has a cause, and no right one does."""
    wrong = {(r["setup"], r["item"]): r for r in rows if r["setup"] in COPIES and not r["right"]}
    causes = dict(causes) | {(s, i): _CRASHED for s, items in crashed.items() for i in items}
    if missing := [" ".join(k) for k in wrong if k not in causes]:
        raise NotReady(f"no cause yet for {', '.join(missing)}: see `python -m opencontext_eval.report suggest`")
    if extra := [" ".join(k) for k in causes if k not in wrong]:
        raise NotReady(f"a cause is given for {', '.join(extra)}, which was not wrong")
    for key, row in wrong.items():
        cause = causes[key]
        row["cause"] = {"whose": cause.whose, "what": cause.what, "note": cause.note}


# -- part B --------------------------------------------------------------------------------------------


def _claim_rows(setup: str, ran: Ran, labels: Mapping[str, str]) -> list[dict[str, Any]]:
    rows = []
    for item, answer in sorted(labels.items()):
        t = ran.ended.get(item)
        verdict = t.verdict if t else None
        rows.append({"setup": setup, "item": item, "right": verdict is not None and verdict.verdict == answer, "said": verdict.verdict if verdict else None,
                     "answer": answer, "value": verdict.computed_value if verdict else None, "steps": len({c.step for c in t.llm_calls}) if t else 0,
                     "cost_usd": round(t.total_cost_usd, 6) if t else 0.0, "cause": None})
    return rows


def _claims(places: Places) -> tuple[dict[str, Any], dict[str, Ran]]:
    key = json.loads(places.key.read_text(encoding="utf-8"))
    labels = key["labels"]
    runs = {setup: _that_counts(_newest(places.parts / "claims", f"{setup}-claims", labels), f"{setup}-claims") for setup in COPIES}
    before = {setup: _newest(places.december, name, labels) for setup, name in DECEMBER.items()}
    rows = [row for setup, ran in {**runs, **before}.items() for row in _claim_rows(setup, ran, labels)]
    return {"day": key["day"], "left_out": key["left_out"], "commit": {s: r.identity["git_sha"] for s, r in runs.items()}, "rows": rows}, runs


def _claim_numbers(places: Places) -> dict[str, list[tuple[float, ...]]]:
    """The counts behind each fair way of working a claim out, from the City's data that day."""
    curves = places.parts / "claims" / "day" / "specs" / "curves.jsonl"
    return {r["claim_id"]: [tuple(n for name, n in o["counts"].items() if name != "reference") for o in r["outcomes"] if o["counts"]]
            for r in map(json.loads, curves.read_text(encoding="utf-8").splitlines())}


# -- everything --------------------------------------------------------------------------------------------


def collect(places: Places = Places()) -> dict[str, Any]:
    claims, runs = _claims(places)
    _give_causes(claims["rows"], _settled(places.causes, "claims"), {s: r.crashed for s, r in runs.items()})
    return {"claims": claims}


def suggestions(places: Places = Places()) -> str:
    """A cause to start from for each wrong answer that has none, in the form of causes.toml.
    A person reads the run and corrects it."""
    claims, runs = _claims(places)
    done, numbers = _settled(places.causes, "claims"), _claim_numbers(places)
    entries = []
    for row in claims["rows"]:
        setup, item = row["setup"], row["item"]
        if row["right"] or setup not in COPIES or (setup, item) in done or item in runs[setup].crashed:
            continue
        guess = suggest_cause(runs[setup].ended[item], ReplyLog(runs[setup].folder / "replies.jsonl"), key_numbers=numbers[item], trap=None, crashed=False)
        fields = {"part": "claims", "setup": setup, "item": item, "whose": guess.whose, "what": guess.what, "note": guess.note}
        entries.append(f"# said {row['said']} ({row['value']}); the answer is {row['answer']}\n[[cause]]\n"
                       + "".join(f"{name} = {json.dumps(value)}\n" for name, value in fields.items()))
    return "\n".join(entries)


# -- the tables ----------------------------------------------------------------------------------------------


def _table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    return "\n".join("| " + " | ".join(cells) + " |" for cells in (head, ["---"] * len(head), *rows))


def _share(rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    right = sum(r["right"] for r in rows)
    low, high = interval(right, len(rows))
    return f"{right} of {len(rows)} ({right / len(rows):.0%})", f"{low:.0%} to {high:.0%}"


def _claims_table(claims: Mapping[str, Any]) -> str:
    lines = []
    for setup, name in NAMES.items():
        rows = [r for r in claims["rows"] if r["setup"] == setup]
        said = Counter("the opposite" if r["said"] == _OPPOSITE[r["answer"]] else "no clear verdict" for r in rows if not r["right"])
        lines.append([name, *_share(rows), str(said["the opposite"]), str(said["no clear verdict"]), f"${sum(r['cost_usd'] for r in rows) / len(rows):.4f}"])
    return _table(["", "Right", "Likely range", "Said the opposite", "Gave no clear verdict", "Cost of each"], lines)


def tables(results: Mapping[str, Any]) -> dict[str, str]:
    """The report's tables, as Markdown, by name."""
    return {"claims": _claims_table(results["claims"])}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m opencontext_eval.report", description="Collect the results, and make the report's tables.")
    parser.add_argument("what", nargs="?", choices=["suggest"], help="print a first guess at each cause that isn't settled yet")
    args = parser.parse_args(argv)
    try:
        if args.what == "suggest":
            print(suggestions() or "every wrong answer has its cause")
            return 0
        results = collect()
    except NotReady as err:
        print(f"stopped: {err}", file=sys.stderr)
        return 1
    RESULTS.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n\n".join(tables(results).values()) + f"\n\nsaved in {RESULTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
