"""The results, and the tables made from them.

    python -m opencontext_eval.report suggest   # a first guess at each cause that isn't settled yet
    python -m opencontext_eval.report           # collect the finished runs into results.json, and fill REPORT.md's tables
    python -m opencontext_eval.report --check   # does REPORT.md say what results.json says?

What is kept, for each setup and each item: right or wrong, what the AI handed in, the
cause if it was wrong, the steps and the cost. The copies' replies stay on this Mac,
because the City's tables name private people.

Nothing is quietly left out. An item with no answer, a wrong answer with no cause, or a
run that doesn't count stops this and is named.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from harness.budget import SpendLedger
from harness.runlog import JsonlLog
from harness.shakedown import run_dirs
from harness.trace import ToolCall, Trajectory, read_trajectories
from opencontext_eval.answers import AnswerSheet, Worked, in_words
from opencontext_eval.environment import ReplyLog
from opencontext_eval.grade import CAUSES, GRADER_VERSION, Cause, Grade, grade, interval, sign_test, suggest_cause
from opencontext_eval.questions import QUESTIONS, Question, load_questions, set_id
from opencontext_eval.run import CLAIMS_KEY, MODELS, PARTS, SETUPS, NotReady, folder_of
from opencontext_eval.servers import COPIES

__all__ = ["Places", "collect", "fill", "score", "suggestions", "tables", "why_failed"]

RESULTS = Path("experiments/opencontext/results.json")
REPORT = Path("experiments/opencontext/REPORT.md")

DECEMBER = {"december, on its own": "haiku-single-shot-dev", "december, our tools": "haiku-react-dev"}
"""The same AI on the same claims on December 24, for comparison: with no data, and with the
tools we built for these claims."""

NAMES = {
    "alone": "AI on its own",
    "december, on its own": "AI on its own, December 24",
    "city": "**AI with the City's copy**",
    "active": "**AI with the active copy**",
    "december, our tools": "AI with our own tools, December 24",
}
_OPPOSITE = {"supported": "contradicted", "contradicted": "supported"}

NAMELESS = {"police-dispatches-2013", "single-family-homes-2024", "income-restricted-homes-2022", "biggest-revenue-2027", "income-restricted-neighborhoods-2022",
            "single-family-value-change-2025-2026", "school-budget-change-2026-2027", "city-emissions-change-2019-2020", "discretionary-spending-change-2023-2024",
            "city-pay-change-2023-2024"}
"""Questions whose own file had an empty `name` in the City's catalog on December 27, 2026."""


AIS = {"nvidia/nemotron-3.5-super-vl:free": "Nemotron 3.5 Super VL, by NVIDIA", "particle-ai/particle-1:free": "Particle-1, by Particle AI"}
"""What the report calls the other AIs, by their ID at OpenRouter."""


@dataclass(frozen=True)
class Places:
    """Where everything is read from."""

    parts: Path = PARTS
    key: Path = CLAIMS_KEY
    december: Path = Path("runs/shakedown")
    causes: Path = Path("experiments/opencontext/causes.toml")
    questions: Path = QUESTIONS
    ledger: Path = Path("runs/budget/anthropic.sqlite")
    models: Path = MODELS
    unfinished: tuple[str, ...] = ()
    """Other AIs that are still being asked. They are left out, and the results name them."""


# -- reading the runs -------------------------------------------------------------------------


@dataclass(frozen=True)
class Ran:
    """The newest run of one setup, with something for every item."""

    folder: Path
    identity: Mapping[str, Any]
    ended: Mapping[str, Trajectory]
    crashed: frozenset[str]
    """Asked three times, and the copy crashed each time."""


def _identity(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "run.json").read_text(encoding="utf-8"))["identity"]


def _newest(part: Path, name: str, items: Iterable[str], replicate: int = 0) -> Ran:
    folder = next((d for d in run_dirs(part) if d.parent.name == name and _identity(d)["replicate_index"] == replicate), None)
    if folder is None:
        raise NotReady(f"{name}: it has not been run" + (" a second time" if replicate else ""))
    identity = _identity(folder)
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


def why_failed(call: ToolCall, reply: str) -> str:
    """The commonest reasons a call to a copy fails, so they can be counted. The rest are "other"."""
    if "filters[" in reply:
        return "filter"
    if "Not authorized to call function" in reply:
        return "refused word"
    if re.search(r"Not found|relation .* does not exist", reply):
        return "wrong ID"
    asked, missing = json.dumps(call.args), re.search(r'column \\?"([^"\\]+)\\?" does not exist', reply)
    # The database looked for `year` where the AI had asked for `YEAR`.
    if call.tool.endswith("aggregate_data") and missing and not re.search(rf"(?<!\w){re.escape(missing[1])}(?!\w)", asked) and missing[1] in asked.lower():
        return "capitals"
    return "other"


def _work(ran: Ran, t: Trajectory | None, copy: bool) -> dict[str, Any]:
    """What it took: steps, calls to the tools, how many of those failed and why, and the money."""
    calls = [c for c in t.tool_calls if not c.tool.startswith("submit_")] if t else []
    failed, replies = [c for c in calls if not c.ok], ReplyLog(ran.folder / "replies.jsonl") if copy else None
    texts = [(c, replies.find(c.tool, c.args)) for c in failed] if replies else []
    return {"steps": len({c.step for c in t.llm_calls}) if t else 0, "calls": len(calls), "failed": len(failed),
            "failed_by": dict(sorted(Counter(why_failed(c, found.text if found else "") for c, found in texts).items())), "cost_usd": round(t.total_cost_usd, 6) if t else 0.0}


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
                     "answer": answer, "value": verdict.computed_value if verdict else None, **_work(ran, t, setup in COPIES), "cause": None})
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


# -- part A --------------------------------------------------------------------------------------------


def _day_answers(places: Places, once: bool = False) -> tuple[AnswerSheet, AnswerSheet]:
    """What was right before the first run, and what is right after the last. ``once``: the
    first will do for both, if there is no second."""
    sheets, asked = [], set_id(places.questions)
    for when in ("before", "after"):
        path = places.parts / "questions" / f"answers-{when}.json"
        if once and when == "after" and not path.exists():
            return sheets[0], sheets[0]
        if not path.exists():
            raise NotReady(f"{path.name} is missing: `python -m opencontext_eval.answers questions --out {path}` works the answers out {when} the runs")
        sheets.append(AnswerSheet.load(path))
        if sheets[-1].set_id != asked:
            raise NotReady(f"{path.name}: the questions have changed since these answers were worked out")
    return sheets[0], sheets[1]


def _question_runs(places: Places, questions: Sequence[Question], before: AnswerSheet, replicate: int = 0) -> dict[str, Ran]:
    runs = {}
    for setup in SETUPS:
        name = f"{setup}-questions"
        ran = runs[setup] = _that_counts(_newest(places.parts / "questions", name, [q.id for q in questions], replicate), name)
        if (ran.identity["corpus_version"], ran.identity["snapshot_sha256"]) != (before.set_id, before.sha256):
            raise NotReady(f"{name}: the questions or their answers have changed since it ran. Run it again: the replies are kept, so it costs nothing")
    return runs


def _grades(ran: Ran, questions: Sequence[Question], sheets: Sequence[AnswerSheet]) -> dict[str, Grade]:
    return {q.id: grade(q, ran.ended[q.id].answer if q.id in ran.ended else None, sheets) for q in questions}


def _question_rows(setup: str, ran: Ran, questions: Sequence[Question], sheets: Sequence[AnswerSheet]) -> list[dict[str, Any]]:
    grades, rows = _grades(ran, questions, sheets), []
    for q in questions:
        t, g = ran.ended.get(q.id), grades[q.id]
        rows.append({"setup": setup, "item": q.id, "kind": q.kind, "several": q.several_fair_answers, "right": g.right, "why": g.why, "reading": g.reading, "trap": g.trap,
                     "said": t.answer.model_dump(mode="json") if t and t.answer else None, **_work(ran, t, setup in COPIES), "cause": None})
    return rows


def _moved(questions: Sequence[Question], before: AnswerSheet, after: AnswerSheet) -> list[dict[str, str]]:
    return [{"item": q.id, "reading": was.reading, "before": in_words(q, was), "after": in_words(q, now)}
            for q in questions for was, now in zip(before.accept[q.id], after.accept[q.id], strict=True) if was != now]


def _questions(places: Places) -> tuple[dict[str, Any], dict[str, Ran]]:
    questions, (before, after) = load_questions(places.questions), _day_answers(places)
    runs = _question_runs(places, questions, before)
    second = None
    if any(_identity(d)["replicate_index"] == 1 for d in run_dirs(places.parts / "questions")):
        kept = ("setup", "item", "right", "why", "said")
        second = [{name: row[name] for name in kept} for setup, ran in _question_runs(places, questions, before, replicate=1).items()
                  for row in _question_rows(setup, ran, questions, (before, after))]
    moved = _moved(questions, before, after)
    return {"day": before.day.isoformat(), "again": after.day.isoformat(), "grader": GRADER_VERSION, "commit": {s: r.identity["git_sha"] for s, r in runs.items()},
            "asked": {q.id: q.ask for q in questions}, "moved": moved,
            "answers": {q.id: [{"reading": w.reading, "answer": in_words(q, w)} for w in before.accept[q.id]] for q in questions},
            "rows": [row for setup, ran in runs.items() for row in _question_rows(setup, ran, questions, (before, after))], "second": second}, runs


def _behind(worked: Worked) -> tuple[float, ...]:
    """The numbers an AI needs to have seen to get this answer right."""
    return tuple(n for _, n in worked.items if n is not None) if worked.items else (worked.value,) if worked.value is not None else ()


# -- everything --------------------------------------------------------------------------------------------


def _paid(ledger: Path) -> dict[str, float]:
    """What each part really cost: a request that failed, or was asked again, counts too."""
    book = SpendLedger(ledger, cap_usd=0.0)
    parts: Counter[str] = Counter()
    for label, usd in book.by_run().items():
        if label.startswith("opencontext/"):
            parts[label.split("/")[1]] += usd
    book.close()
    return {part: round(usd, 4) for part, usd in sorted(parts.items())}


def _others(places: Places) -> list[dict[str, Any]]:
    """The other AIs that were asked the questions, each graded with the answers of its own
    day. One that hasn't finished stops everything: left out quietly, it would never be missed."""
    questions, kept, found = load_questions(places.questions), ("setup", "item", "kind", "right", "why", "said", "steps", "calls", "failed"), []
    later = {folder_of(model).name for model in places.unfinished}
    for part in sorted(p for p in places.models.glob("*/questions") if p.parent.name not in later):
        there = replace(places, parts=part.parent)
        try:
            sheets = _day_answers(there)
            runs = _question_runs(there, questions, sheets[0])
        except NotReady as err:
            raise NotReady(f"{part.parent.name}: {err}") from err
        about = runs["alone"].identity
        found.append({"model": about["config"]["model"], "version": about["config"]["model_digest"], "day": about["data_day"], "moved": _moved(questions, *sheets),
                      "rows": [{name: row[name] for name in kept} for setup, ran in runs.items() for row in _question_rows(setup, ran, questions, sheets)]})
    return found


def collect(places: Places = Places()) -> dict[str, Any]:
    results = {}
    for part, read in (("questions", _questions), ("claims", _claims)):
        results[part], runs = read(places)
        _give_causes(results[part]["rows"], _settled(places.causes, part), {s: r.crashed for s, r in runs.items() if s in COPIES})
    return {**results, "others": _others(places), "unfinished": list(places.unfinished), "paid_usd": _paid(places.ledger)}


def score(places: Places = Places()) -> str:
    """The questions by themselves, for someone who ran only those: the scores, and what was
    wrong with a copy. No claims and no causes."""
    questions, sheets = load_questions(places.questions), _day_answers(places, once=True)
    rows = [row for setup, ran in _question_runs(places, questions, sheets[0]).items() for row in _question_rows(setup, ran, questions, sheets)]
    wrong = [f"- {r['setup']}, {r['item']}: {r['why']}" for r in rows if r["setup"] in COPIES and not r["right"]]
    return "\n".join([_scores_table([r for r in rows if r["kind"] != "cannot"], [r for r in rows if r["kind"] == "cannot"]), "", "Wrong, with a copy:", *(wrong or ["- none"])])


def suggestions(places: Places = Places()) -> str:
    """A cause to start from for each wrong answer that has none, in the form of causes.toml.
    A person reads the run and corrects it."""
    sheets, entries = _day_answers(places), []
    numbers = {q: [_behind(worked) for sheet in sheets for worked in sheet.accept[q]] for q in sheets[0].accept}
    for part, (found, runs), behind in (("questions", _questions(places), numbers), ("claims", _claims(places), _claim_numbers(places))):
        done = _settled(places.causes, part)
        for row in found["rows"]:
            setup, item = row["setup"], row["item"]
            if row["right"] or setup not in COPIES or (setup, item) in done or item in runs[setup].crashed:
                continue
            guess = suggest_cause(runs[setup].ended[item], ReplyLog(runs[setup].folder / "replies.jsonl"), key_numbers=behind[item], trap=row.get("trap"), crashed=False)
            fields = {"part": part, "setup": setup, "item": item, "whose": guess.whose, "what": guess.what, "note": guess.note}
            why = row.get("why") or f"said {row['said']} ({row['value']}); the answer is {row['answer']}"
            entries.append(f"# {why}\n[[cause]]\n" + "".join(f"{name} = {json.dumps(value, ensure_ascii=False)}\n" for name, value in fields.items()))
    return "\n".join(entries)


# -- the tables ----------------------------------------------------------------------------------------------


def _table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    return "\n".join("| " + " | ".join(cells) + " |" for cells in (head, ["---"] * len(head), *rows))


def _share(rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    right = sum(r["right"] for r in rows)
    low, high = interval(right, len(rows))
    return f"{right} of {len(rows)} ({right / len(rows):.0%})", f"{low:.0%} to {high:.0%}"


def _of(rows: Sequence[Mapping[str, Any]], setup: str) -> list[Mapping[str, Any]]:
    return [r for r in rows if r["setup"] == setup]


def _claims_table(claims: Mapping[str, Any]) -> str:
    lines = []
    for setup in ("december, on its own", *COPIES, "december, our tools"):
        name, rows = NAMES[setup], _of(claims["rows"], setup)
        said = Counter("the opposite" if r["said"] == _OPPOSITE[r["answer"]] else "no clear verdict" for r in rows if not r["right"])
        lines.append([name, *_share(rows), str(said["the opposite"]), str(said["no clear verdict"]), f"${sum(r['cost_usd'] for r in rows) / len(rows):.4f}"])
    return _table(["", "Right", "Likely range", "Said the opposite", "Gave no clear verdict", "Cost of each"], lines)


def _scores_table(answerable: Sequence[Mapping[str, Any]], cannot: Sequence[Mapping[str, Any]]) -> str:
    lines = []
    for setup in SETUPS:
        rows, apart = _of(answerable, setup), _of(cannot, setup)
        wrong = Counter("gave one" if r["said"] and r["said"]["can_answer"] else "gave none" for r in rows if not r["right"])
        lines.append([NAMES[setup], *_share(rows), str(wrong["gave one"]), str(wrong["gave none"]), f"{sum(r['right'] for r in apart)} of {len(apart)}"])
    return _table(["", "Right", "Likely range", "Gave a wrong answer", "Gave no answer", "Said so when the data can't answer"], lines)


def _others_table(claude: Sequence[Mapping[str, Any]], others: Sequence[Mapping[str, Any]]) -> str:
    def right(rows: Iterable[Mapping[str, Any]]) -> str:
        marks = [r["right"] for r in rows]
        return f"{sum(marks)} of {len(marks)}"

    lines = []
    for name, rows in [("Claude Haiku 5.5", claude), *((AIS.get(ai["model"], ai["model"].removesuffix(":free")), ai["rows"]) for ai in others)]:
        answerable, cannot = [r for r in rows if r["kind"] != "cannot"], [r for r in rows if r["kind"] == "cannot"]
        said_so = [sum(r["right"] for r in _of(cannot, setup)) for setup in SETUPS]
        lines.append([name, *(right(_of(answerable, setup)) for setup in SETUPS), *(right(r for r in _of(answerable, setup) if r["item"] in NAMELESS) for setup in COPIES),
                      f"{said_so[0]}, {said_so[1]} and {said_so[2]} of {len(_of(cannot, 'alone'))}"])
    return _table(["AI", "On its own", "With the City's copy", "With the active copy", "File has no name: City's copy", "File has no name: active copy", "Said so when the data can't answer"], lines)


_KINDS = {"count": "Counts", "list": "Lists", "change": "Changes", "care": "Need care"}


def _kinds_table(answerable: Sequence[Mapping[str, Any]], cannot: Sequence[Mapping[str, Any]]) -> str:
    def line(name: str, rows: Sequence[Mapping[str, Any]], bold: str = "") -> list[str]:
        return [f"{bold}{name}{bold}", *(f"{bold}{sum(r['right'] for r in _of(rows, setup))}{bold}" for setup in SETUPS)]

    kinds = [(name, [r for r in answerable if r["kind"] == kind]) for kind, name in _KINDS.items()]
    many = len(_of(answerable, "alone"))
    return _table(["Right", *(NAMES[s].strip("*") for s in SETUPS)], [
        *(line(f"{name} ({len(_of(rows, 'alone'))})", rows) for name, rows in kinds if rows), line(f"All {many}", answerable, "**"),
        line(f"The data can't say ({len(_of(cannot, 'alone'))})", cannot)])


_WHICH = {"city": "City's", "active": "active"}
_WHOSE = {"tool": "The tool", "AI": "The AI", "data": "The City's data"}


def _causes_table(answerable: Sequence[Mapping[str, Any]], claims: Sequence[Mapping[str, Any]]) -> str:
    counted = [Counter((r["cause"]["whose"], r["cause"]["what"]) for r in _of(rows, copy) if r["cause"]) for rows in (answerable, claims) for copy in COPIES]
    return _table(["Whose", "What went wrong", *(f"{part}, {copy} copy" for part in ("Part A", "Part B") for copy in _WHICH.values())], [
        *([_WHOSE[whose], what, *(str(c[whose, what]) for c in counted)] for whose, whats in CAUSES.items() for what in whats),
        ["", "**All**", *(f"**{c.total()}**" for c in counted)]])


def _wrong_table(questions: Mapping[str, Any]) -> str:
    return _table(["Question", "Copy", "What the AI did", "Why"], [
        [questions["asked"][r["item"]], _WHICH[r["setup"]], r["why"], r["cause"]["note"]] for r in questions["rows"] if r["cause"]])


def _failed_table(answerable: Sequence[Mapping[str, Any]], claims: Sequence[Mapping[str, Any]]) -> str:
    def right(rows: Sequence[Mapping[str, Any]]) -> str:
        return f"{sum(r['right'] for r in rows)} of {len(rows)}"

    lines = []
    for part, copy, rows in ((part, copy, _of(rows, copy)) for part, rows in (("Part A", answerable), ("Part B", claims)) for copy in COPIES):
        calls, failed = sum(r["calls"] for r in rows), sum(r["failed"] for r in rows)
        lines.append([f"{part}, {_WHICH[copy]} copy", f"{calls:,}", f"{failed} ({failed / calls:.0%})" if calls else "0",
                      right([r for r in rows if r["failed"]]), right([r for r in rows if not r["failed"]])])
    return _table(["", "Calls to the tool", "Failed", "Right, when a call failed", "Right, when none did"], lines)


def _compared_table(answerable: Sequence[Mapping[str, Any]], claims: Sequence[Mapping[str, Any]]) -> str:
    lines = []
    for name, rows in (("Part A, {} questions", answerable), ("Part B, {} claims", claims)):
        city, active = ({r["item"] for r in _of(rows, copy) if r["right"]} for copy in COPIES)
        many, luck = len(_of(rows, "city")), sign_test(len(city - active), len(active - city))
        lines.append([name.format(many), *(str(len(s)) for s in (city & active, city - active, active - city)), str(many - len(city | active)), f"{luck:.0%}" if luck >= 0.1 else f"{luck:.1%}"])
    return _table(["Same items, side by side", "Both right", "Only the City's copy", "Only the active copy", "Neither", "How often luck alone gives a gap this big"], lines)


def _noticed_table(answerable: Sequence[Mapping[str, Any]]) -> str:
    def said(rows: Sequence[Mapping[str, Any]]) -> str:
        return f"{sum(bool(r['said'] and r['said']['several_fair_answers']) for r in rows)} of {len(rows)}"

    return _table(["Said there are several fair answers", "When there are", "When there is one"],
                  [[NAMES[s], said([r for r in _of(answerable, s) if r["several"]]), said([r for r in _of(answerable, s) if not r["several"]])] for s in SETUPS])


def _money_table(results: Mapping[str, Any]) -> str:
    def each(rows: Sequence[Mapping[str, Any]]) -> list[str]:
        return [f"${sum(r['cost_usd'] for r in rows) / len(rows):.4f}", f"{sum(r['steps'] for r in rows) / len(rows):.1f}"] if rows else ["", ""]

    paid = results["paid_usd"]
    lines = [[NAMES[s], *each(_of(results["questions"]["rows"], s)), *each(_of(results["claims"]["rows"], s))] for s in SETUPS]
    twice = ", asked twice" if results["questions"]["second"] else ""
    return _table(["", "Cost of a question", "Steps", "Cost of a claim", "Steps"], lines) + (
        f"\n\nIn all ${sum(paid.values()):.2f}: ${paid['trial']:.2f} for the trial, ${paid['claims']:.2f} for part B and ${paid['questions']:.2f} for part A{twice}.")


def _moved_table(questions: Mapping[str, Any]) -> str:
    if not questions["moved"]:
        return "None of the answers changed between the first run and the last."
    return _table(["Question", "Before the first run", "After the last"], [[questions["asked"][m["item"]], m["before"], m["after"]] for m in questions["moved"]])


def _again_table(answerable: Sequence[Mapping[str, Any]], second: Sequence[Mapping[str, Any]]) -> str:
    then, lines = {(r["setup"], r["item"]): r["right"] for r in second}, []
    for setup in SETUPS:
        rows = _of(answerable, setup)
        again = [then[setup, r["item"]] for r in rows]
        lines.append([NAMES[setup], str(sum(r["right"] for r in rows)), str(sum(again)), f"{sum(r['right'] == a for r, a in zip(rows, again, strict=True))} of {len(rows)}"])
    return _table(["", "Right the first time", "Right the second time", "Same outcome"], lines)


def tables(results: Mapping[str, Any]) -> dict[str, str]:
    """The report's tables, as Markdown, by name. The questions the data can't answer are
    always apart from the rest."""
    questions, claims = results["questions"], results["claims"]["rows"]
    answerable = [r for r in questions["rows"] if r["kind"] != "cannot"]
    cannot = [r for r in questions["rows"] if r["kind"] == "cannot"]
    made = {"scores": _scores_table(answerable, cannot), "kinds": _kinds_table(answerable, cannot), "compared": _compared_table(answerable, claims),
            "causes": _causes_table(answerable, claims), "noticed": _noticed_table(answerable), "claims": _claims_table(results["claims"]),
            "wrong": _wrong_table(questions), "failed": _failed_table(answerable, claims),
            "money": _money_table(results), "moved": _moved_table(questions)}
    if questions["second"]:
        made["again"] = _again_table(answerable, questions["second"])
    if results.get("others"):
        made["others"] = _others_table(questions["rows"], results["others"])
    return made


_PLACE = re.compile(r"(<!-- table:(\w+) -->\n).*?(<!-- /table -->)", re.S)


def fill(report: str, made: Mapping[str, str]) -> str:
    """The report with each table put between its markers."""
    places = _PLACE.findall(report)
    if len(places) != report.count("<!-- table:"):
        raise ValueError("a table's marker has no end")
    if unknown := [name for _, name, _ in places if name not in made]:
        raise ValueError(f"no such table: {', '.join(unknown)}")
    return _PLACE.sub(lambda found: f"{found[1]}{made[found[2]]}\n{found[3]}", report)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m opencontext_eval.report", description="Collect the results, and make the report's tables.")
    parser.add_argument("what", nargs="?", choices=["score", "suggest"], help="score: only the 60 questions, from your own runs. suggest: a first guess at each cause that isn't settled yet")
    parser.add_argument("--model", metavar="ID", help="with score: the free model you asked instead of Claude")
    parser.add_argument("--unfinished", action="append", default=[], metavar="ID", help="leave out this other AI, which is still being asked. The results name it")
    parser.add_argument("--check", action="store_true", help="only check that the report's tables say what the results say")
    args = parser.parse_args(argv)
    if args.check:
        report = REPORT.read_text(encoding="utf-8")
        same = fill(report, tables(json.loads(RESULTS.read_text(encoding="utf-8")))) == report
        print(f"{REPORT.name} says what {RESULTS.name} says" if same else f"{REPORT.name} does NOT say what {RESULTS.name} says: run `python -m opencontext_eval.report`")
        return 0 if same else 1
    try:
        if args.what == "score":
            print(score(Places(parts=folder_of(args.model)) if args.model else Places()))
            return 0
        if args.what == "suggest":
            print(suggestions() or "every wrong answer has its cause")
            return 0
        results = collect(Places(unfinished=tuple(args.unfinished)))
    except NotReady as err:
        print(f"stopped: {err}", file=sys.stderr)
        return 1
    RESULTS.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    made = tables(results)
    print("\n\n".join(f"{name}:\n{table}" for name, table in made.items()) + f"\n\nsaved in {RESULTS}")
    if REPORT.exists():
        REPORT.write_text(fill(REPORT.read_text(encoding="utf-8"), made), encoding="utf-8")
        print(f"and in {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
