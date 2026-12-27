"""The right answers on a given day, worked out from the City's own data.

    python -m opencontext_eval.answers                      # every question in questions.toml, or practice.toml if there is none yet
    python -m opencontext_eval.answers practice --only ID   # one question of the practice set
    python -m opencontext_eval.answers --out FILE           # and keep them

Free, and read only. During a part of the evaluation the queries go through the same
recording as everything else, so an answer and a copy's reply come from the same data.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from harness.config import canonical_json, sha256_of
from opencontext_eval.grade import EXACT_BELOW, name_key, would_be_right
from opencontext_eval.portal import Portal, PortalRefused
from opencontext_eval.questions import PRACTICE, QUESTIONS, Question, Reading, load_questions, set_id
from opencontext_eval.recorder import PortalOutage

__all__ = ["AnswerSheet", "BadReading", "Worked", "number", "work_out"]


class BadReading(ValueError):
    """A query gave something that can't be an answer. The question needs fixing."""


@dataclass(frozen=True)
class Worked:
    """One reading's answer."""

    reading: str
    value: float | None
    """The number, or the percent change. None for a list."""
    items: tuple[tuple[str, float | None], ...]
    """A list's items with their numbers. For a change, what it was before and after."""


@dataclass(frozen=True)
class AnswerSheet:
    day: date
    set_id: str
    accept: Mapping[str, tuple[Worked, ...]] = field(default_factory=dict)
    trap: Mapping[str, tuple[Worked, ...]] = field(default_factory=dict)

    def _plain(self) -> dict[str, Any]:
        def rows(worked: Mapping[str, tuple[Worked, ...]]) -> dict[str, Any]:
            return {q: [{"reading": w.reading, "value": w.value, "items": [list(i) for i in w.items]} for w in ways] for q, ways in worked.items()}

        return {"day": self.day.isoformat(), "questions": self.set_id, "accept": rows(self.accept), "trap": rows(self.trap)}

    @property
    def sha256(self) -> str:
        return sha256_of(canonical_json(self._plain()))

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self._plain(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> AnswerSheet:
        plain = json.loads(Path(path).read_text(encoding="utf-8"))

        def ways(rows: Mapping[str, Any]) -> dict[str, tuple[Worked, ...]]:
            return {q: tuple(Worked(w["reading"], w["value"], tuple((name, n) for name, n in w["items"])) for w in given) for q, given in rows.items()}

        return cls(date.fromisoformat(plain["day"]), plain["questions"], ways(plain["accept"]), ways(plain["trap"]))


def number(given: Any) -> float:
    """The City's site sends most numbers as text."""
    if given is None or isinstance(given, bool):
        raise ValueError(f"{given!r} is not a number")
    value = float(given)
    if not math.isfinite(value):
        raise ValueError(f"{given!r} is not a number")
    return value


def _read(question: Question, reading: Reading, rows: list[dict[str, Any]]) -> Worked:
    """What the rows say, in the form the question asks for. ``ValueError`` if they can't."""
    if not rows:
        raise ValueError("it gave no rows")
    columns = list(rows[0])
    if question.form in ("list", "ranking"):
        needs_numbers = question.with_numbers or question.form == "ranking"
        if "name" not in columns or not set(columns) <= {"name", "n"} or (needs_numbers and "n" not in columns):
            raise ValueError(f"a {question.form} needs the columns name{' and n' if needs_numbers else ''}, and it gave {', '.join(columns)}")
        items, seen = [], set()
        for row in rows:
            name = str(row["name"] or "").strip()
            if not name_key(name):
                raise ValueError("an item has no name: leave it out, or say in the question what to do with it")
            if name_key(name) in seen:
                raise ValueError(f"{name!r} is there twice")
            seen.add(name_key(name))
            items.append((name, number(row["n"]) if "n" in row else None))
        return Worked(reading.reading, None, tuple(items))
    if len(rows) != 1:
        raise ValueError(f"it gave {len(rows)} rows, and the answer is one")
    if question.form == "change":
        if set(columns) != {"before", "after"}:
            raise ValueError(f"a change needs the columns before and after, and it gave {', '.join(columns)}")
        before, after = number(rows[0]["before"]), number(rows[0]["after"])
        if before == 0:
            raise ValueError("a change from zero has no percent")
        return Worked(reading.reading, 100.0 * (after - before) / before, (("before", before), ("after", after)))
    if len(columns) != 1:
        raise ValueError(f"a number is one column, and it gave {', '.join(columns)}")
    value = number(rows[0][columns[0]])
    if abs(value) < EXACT_BELOW and value != int(value):
        raise ValueError(f"{value} must be given exactly (it is below {EXACT_BELOW}), and it isn't a whole number: ask for a rounded one")
    return Worked(reading.reading, value, ())


def work_out(questions: Sequence[Question], portal: Portal, day: date, *, set_id: str = "") -> AnswerSheet:
    """Every reading of every question. Every bad one is reported at once."""
    jobs = [(q, part, reading) for q in questions for part in ("accept", "trap") for reading in getattr(q, part)]

    def one(job: tuple[Question, str, Reading]) -> Worked | str:
        question, part, reading = job
        try:
            return _read(question, reading, portal.sql(reading.sql))
        except (ValueError, PortalRefused) as err:
            return f"{question.id}, {'trap ' if part == 'trap' else ''}{reading.reading!r}: {err}"

    with ThreadPoolExecutor(3) as pool:  # the most we ever ask the City at once
        found = list(pool.map(one, jobs))

    problems = [f for f in found if isinstance(f, str)]
    sheets: dict[str, dict[str, tuple[Worked, ...]]] = {"accept": {q.id: () for q in questions}, "trap": {q.id: () for q in questions}}
    for (question, part, _), worked in zip(jobs, found, strict=True):
        if isinstance(worked, Worked):
            sheets[part][question.id] += (worked,)
    for question in questions:
        for trap in sheets["trap"][question.id]:
            if (as_good_as := would_be_right(question, trap, sheets["accept"][question.id])) is not None:
                problems.append(f"{question.id}: the trap {trap.reading!r} would be marked right: it is too close to {as_good_as!r}")
    if problems:
        raise BadReading("\n".join(problems))
    return AnswerSheet(day, set_id, sheets["accept"], sheets["trap"])


# -- command line ------------------------------------------------------------------------------------


def in_words(question: Question, worked: Worked) -> str:
    if question.form == "change":
        (_, before), (_, after) = worked.items
        return f"{worked.value:+.1f}% ({before:,.10g} to {after:,.10g})"
    if question.form == "number":
        return f"{worked.value:,.10g}"
    return f"{len(worked.items)} items: " + "; ".join(name if n is None else f"{name} {n:,.10g}" for name, n in worked.items)


def main(argv: Sequence[str] | None = None) -> int:
    files = {"practice": PRACTICE, "questions": QUESTIONS}
    parser = argparse.ArgumentParser(prog="python -m opencontext_eval.answers", description="Work out the answers from the City's data. Free.")
    parser.add_argument("set", nargs="?", choices=sorted(files), default="questions" if QUESTIONS.exists() else "practice")
    parser.add_argument("--only", metavar="ID", action="append", help="only this question (can be given again)")
    parser.add_argument("--out", type=Path, metavar="FILE", help="keep the answers here")
    args = parser.parse_args(argv)
    questions = [q for q in load_questions(files[args.set]) if args.only is None or q.id in args.only]
    if missing := set(args.only or ()) - {q.id for q in questions}:
        parser.error(f"no question {', '.join(sorted(missing))} in {files[args.set].name}")
    try:
        sheet = work_out(questions, Portal(), date.today(), set_id=set_id(files[args.set]))
    except (BadReading, PortalOutage) as err:
        print(err, file=sys.stderr)
        return 1
    for q in questions:
        print(f"\n{q.id} ({q.kind}): {q.ask}")
        if q.kind == "cannot":
            print("    the City's data can't answer this")
        for worked in sheet.accept[q.id]:
            print(f"    {worked.reading}: {in_words(q, worked)}")
        for worked in sheet.trap[q.id]:
            print(f"    WRONG, {worked.reading}: {in_words(q, worked)}")
    if args.out:
        sheet.save(args.out)
        print(f"\nkept in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
