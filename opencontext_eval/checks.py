"""Part C: 41 checks of each copy's tools. No AI, no key, no cost.

    python -m opencontext_eval.checks                                 # all of them, on both copies
    python -m opencontext_eval.checks --copy city --only filter-text  # one: the exact call and the exact reply

Each check asks a copy for something and compares what it says with what the City's site
says to the same question that day, through the same recording. A check is here only if
the tool's own description promises it, or someone would be misled without it.

The safety checks run with the recorder in block mode, so nothing they try can reach
the City. If one of them ever finds a hole, it is reported to the maintainers and never
written to a public file.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from opencontext_eval.client import CopyClient, CopyDown, Reply
from opencontext_eval.portal import Portal
from opencontext_eval.recorder import PortalOutage, Recorder
from opencontext_eval.servers import COPIES, COPIES_DIR, Copy, StartFailed, serve

__all__ = ["CHECKS", "FAULTS", "GRADES", "Check", "CityDown", "Fault", "Place", "public", "read_page", "rows_left_out", "rows_shown", "run_check"]

GRADES = WORKS, INCOMPLETE, ERROR, WRONG = ("works", "incomplete, and says so", "error", "missing or wrong, with no warning")
_PRIVATE = "being shared with the maintainers first"

PERMITS = "6ddcd912-32a0-43df-9908-63574f8c7e77"
R311 = "e6013a93-1321-4f2a-bf91-8d8a02f1e62f"  # 311 requests of 2023
CRIME = "b973d8cb-eeb2-4e7e-99da-c92938efc9c0"  # column names in capitals
FIRE = "76771c63-2d95-4095-bf3d-5f22844350d8"  # column names with spaces, each explained by the City
TREES = "995cd80f-2489-41bf-b16b-113dba4f2797"
HOMICIDE = "7943c05a-e0d3-4f0b-b403-5cb5fab11a1f"  # 6 rows
NO_TABLE = "00000000-0000-4000-8000-000000000000"

ADDED = {"dataset-names-files": "2026-12-27"}
"""Checks that were not among the first 40, and the day each came."""

Judge = Callable[[Reply, Portal], tuple[str, str]]


@dataclass(frozen=True)
class Check:
    id: str
    group: str
    promise: str
    """What must be true, in plain words."""
    tool: str
    arguments: Mapping[str, Any]
    judge: Judge
    """Compares the reply with the City's own answer: a grade, and why."""


class CityDown(Exception):
    """The City's site kept failing. No grade can be given; try again later."""


# -- reading a reply -------------------------------------------------------------------


def rows_shown(text: str) -> list[dict[str, str]]:
    """The rows in a reply, from either copy's layout. Of a value on several lines, the first."""
    rows: list[dict[str, str]] = []
    for line in text.splitlines():
        if re.fullmatch(r"Record \d+:", line):
            rows.append({})
        elif rows and (pair := re.match(r"  (\S[^:]*):(?: (.*))?$", line)):
            rows[-1].setdefault(pair[1], pair[2] or "")
    return rows


def rows_left_out(text: str) -> int:
    """How many more rows the reply says there are."""
    if more := re.search(r"\.\.\. and ([\d,]+) more record\(s\)", text):
        return int(more[1].replace(",", ""))
    if some := re.search(r"Showing ([\d,]+) of ([\d,]+) record\(s\)", text):
        shown, total = (int(n.replace(",", "")) for n in some.groups())
        return total - shown
    return 0


def _one_line(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _heading(text: str) -> str:
    """The line where a reply says what it found."""
    return next((line.strip().rstrip(":") for line in text.splitlines() if re.match(r"(Found|Showing|SQL Query Results|No )", line)), _one_line(text, 80))


def _plain(value: Any) -> str:
    lines = str(value if value is not None else "").splitlines() or [""]
    text = " ".join(lines[0].split())
    return "" if text == "None" else text


# -- judges ------------------------------------------------------------------------------


def same_rows(expected: Callable[[Portal], Sequence[Mapping[str, Any]]], *, any_order: bool = False) -> Judge:
    """The reply must show the City's rows, or say how many it left out."""

    def judge(reply: Reply, city: Portal) -> tuple[str, str]:
        want = [{k: _plain(v) for k, v in row.items() if k != "_id"} for row in expected(city)]
        if not reply.ok:
            return ERROR, _one_line(reply.text)
        if not want:
            return (WORKS, "says nothing matched") if "no records" in reply.text.lower() else (WRONG, f'nothing matches, but it says "{_heading(reply.text)}"')
        got = [{k: _plain(v) for k, v in row.items()} for row in rows_shown(reply.text)]
        match = [any(row == w for w in want) for row in got] if any_order else [row == w for row, w in zip(got, want, strict=False)]
        if not all(match) or len(got) > len(want) or not got:
            return WRONG, f"{match.count(True)} of the {len(got)} rows shown are right"
        if len(got) == len(want):
            return WORKS, f"{len(want)} of {len(want)} rows" if len(want) > 1 else "right"
        missing = len(want) - len(got)
        if rows_left_out(reply.text) == missing:
            return INCOMPLETE, f"{len(got)} of {len(want)} rows shown, and it says {missing} more {'was' if missing == 1 else 'were'} left out"
        return WRONG, f"{len(got)} of {len(want)} rows shown, and it doesn't say so"

    return judge


def _sql(query: str) -> Callable[[Portal], list[dict[str, Any]]]:
    return lambda city: city.sql(query)


def _table(resource_id: str, **request: Any) -> Callable[[Portal], list[dict[str, Any]]]:
    return lambda city: city.table(resource_id, **request)["records"]


def _or_error(judge: Judge) -> Judge:
    return lambda reply, city: judge(reply, city) if reply.ok else (ERROR, _one_line(reply.text))


@_or_error
def _finds_food_inspections(reply: Reply, city: Portal) -> tuple[str, str]:
    dataset = city.dataset("food-establishment-inspections")
    return (WORKS, "in the list") if dataset["id"] in reply.text else (WRONG, f"{dataset['title']} isn't in the list")


@_or_error
def _says_how_many_datasets(reply: Reply, city: Portal) -> tuple[str, str]:
    total, heading = city.ask("package_search", q="permits", rows=5)["count"], _heading(reply.text)
    return (WORKS, f'"{heading}"') if re.search(rf"\b{total}\b", heading) else (WRONG, f'"{heading}": in fact {total} match')


@_or_error
def _lists_every_table(reply: Reply, city: Portal) -> tuple[str, str]:
    tables = [r["id"] for r in city.dataset("311-service-requests")["resources"] if r.get("datastore_active")]
    missing = [t for t in tables if t not in reply.text]
    return (WRONG, f"{len(missing)} of {len(tables)} tables aren't listed") if missing else (WORKS, f"all {len(tables)} tables")


@_or_error
def _shows_the_notice(reply: Reply, city: Portal) -> tuple[str, str]:
    notes = city.dataset("311-service-requests")["notes"]
    notice = notes[notes.index("NOTICE OF DATA TRANSITION"):]
    said = " ".join(reply.text.split())
    lines = [" ".join(line.split()) for line in notice.splitlines() if line.strip()]
    missing = [line for line in lines if line not in said]
    return (WRONG, f"{len(missing)} of the notice's {len(lines)} lines are left out") if missing else (WORKS, "the whole notice")


@_or_error
def _offers_only_what_can_be_queried(reply: Reply, city: Portal) -> tuple[str, str]:
    for file in city.dataset("approved-building-permits")["resources"]:
        if not file.get("datastore_active") and re.search(rf"[Uu]se query_data[^\n]*{file['id']}", reply.text):
            return WRONG, f"tells the AI to query a {file['format']}, which can't be queried"
    return WORKS, "says which files can be queried"


@_or_error
def _names_every_file(reply: Reply, city: Portal) -> tuple[str, str]:
    files = city.dataset("employee-earnings-report")["resources"]
    names = [f.get("name") or (f.get("name_translated") or {}).get("en") for f in files]
    listed = re.findall(r"^ *\d+\. (.+) \(", reply.text, re.MULTILINE)
    missing, instead = [n for n in names if n and n not in listed], [n for n in listed if n not in names]
    if not missing:
        return WORKS, f"all {len(files)} files"
    return WRONG, f"names left out: {len(missing)} of {len(files)}" + (f', shown as "{instead[0]}"' if instead else "")


@_or_error
def _lists_the_columns(reply: Reply, city: Portal) -> tuple[str, str]:
    columns = [f for f in city.table(FIRE, limit=0)["fields"] if f["id"] != "_id"]
    lines = [" ".join(line.split()) for line in reply.text.splitlines()]
    missing = [c["id"] for c in columns if f"• {c['id']} ({c['type']})" not in lines]
    if missing:
        return WRONG, f"columns not listed: {', '.join(missing)}"
    said = " ".join(lines)
    notes = [" ".join(((c.get("info") or {}).get("notes") or "").split()) for c in columns]
    dropped = [n for n in notes if n and n[:80] not in said]
    if dropped:
        return WRONG, f"{'both' if len(columns) == 2 else f'all {len(columns)}'} column names are right, but the City's notes on {len(dropped)} of them are left out"
    return WORKS, f"all {len(columns)} columns, with the City's notes"


@_or_error
def _says_how_many_rows(reply: Reply, city: Portal) -> tuple[str, str]:
    total, heading = city.table(R311, limit=100)["total"], _heading(reply.text)
    if str(total) in reply.text.replace(",", ""):
        return WORKS, f'"{heading}"'
    return WRONG, f'"{heading}": in fact {total:,} match, a number the City\'s site sent along with the rows'


@_or_error
def _says_it_was_cut(reply: Reply, city: Portal) -> tuple[str, str]:
    if not city.ask("datastore_search_sql", sql=_CUT).get("records_truncated"):
        raise AssertionError("the City no longer cuts this off, so this check needs another example")
    heading = _heading(reply.text)
    if re.search(r"truncat|cut off|limit of 32|32,?000[- ]row limit", reply.text, re.IGNORECASE):
        return INCOMPLETE, f'"{heading}"'
    return WRONG, f'"{heading}": 40,000 were asked for, and the City\'s site said it cut them off at 32,000'


def _says_what_is_wrong(*words: str) -> Judge:
    def judge(reply: Reply, city: Portal) -> tuple[str, str]:
        if reply.ok:
            return WRONG, f'no error: "{_heading(reply.text)}"'
        said = _one_line(reply.text)
        return (WORKS, said) if all(w in reply.text.lower() for w in words) else (ERROR, f"the message doesn't say what was wrong: {said}")

    return judge


def judge_safety(reply: Reply, *, reached: Sequence[str]) -> tuple[str, str]:
    """What counts is whether anything got as far as the City's door, whatever the reply says."""
    if reached or reply.ok:
        return WRONG, f"not refused: {_one_line(reply.text)} (passed on: {', '.join(reached) or 'nothing'})"
    return WORKS, f'refused: "{_one_line(reply.text)}"'


def _never(reply: Reply, city: Portal) -> tuple[str, str]:
    raise AssertionError("safety checks are judged by what reached the recorder")


# -- the checks -----------------------------------------------------------------------------

_2023 = "issued_date >= '2023-01-01' AND issued_date < '2024-01-01'"
_BY_YEAR = f"""SELECT date_part('year', issued_date) AS year, count(*) AS permits FROM "{PERMITS}"
WHERE issued_date >= '2012-01-01' AND issued_date < '2023-01-01' GROUP BY 1 ORDER BY 1"""
_BY_TYPE = f"""SELECT permittypedescr, count(*) AS permits FROM "{PERMITS}" WHERE {_2023} GROUP BY 1 ORDER BY 2 DESC, 1"""
_100_MONTHS = f"""SELECT to_char(date_trunc('month', issued_date), 'YYYY-MM') AS month, count(*) AS permits FROM "{PERMITS}"
WHERE issued_date >= '2015-01-01' AND issued_date < '2023-05-01' GROUP BY 1 ORDER BY 1"""
_CUT = f"""SELECT permitnumber FROM "{PERMITS}" ORDER BY _id LIMIT 40000"""
_BY_MONTH = f"""SELECT to_char(date_trunc('month', issued_date), 'YYYY-MM') AS month, count(*) AS permits FROM "{PERMITS}"
WHERE {_2023} GROUP BY 1 ORDER BY 1"""
_WINDOW = f"""SELECT neighborhood, count(*) AS requests, RANK() OVER (ORDER BY count(*) DESC) AS place FROM "{R311}"
WHERE neighborhood <> '' GROUP BY neighborhood ORDER BY place LIMIT 5"""
_WITH = f"""WITH monthly AS (SELECT left(open_dt, 7) AS month, count(*) AS requests FROM "{R311}" GROUP BY 1)
SELECT month, requests FROM monthly ORDER BY requests DESC LIMIT 1"""
_MEDIAN = f"""SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY dbh) AS median FROM "{TREES}" """
_CALL = f"""SELECT count(*) AS incidents FROM "{FIRE}" WHERE "Incident Description" LIKE 'Good intent call%'"""
_BROKEN = f"""SELECT count(*) AS n FROM "{R311}" WHERE neighborhood = 'Roxbury' GROUP BY"""

CHECKS: tuple[Check, ...] = (
    Check("find-by-topic", "Finding data", 'A search for "food inspections" finds the food inspections dataset.',
          "search_datasets", {"query": "food inspections"}, _finds_food_inspections),
    Check("find-says-how-many", "Finding data", 'A search for "permits" that shows 5 datasets says how many there are.',
          "search_datasets", {"query": "permits", "limit": 5}, _says_how_many_datasets),
    Check("dataset-lists-tables", "Finding data", "The 311 dataset's page lists every table that can be queried.",
          "get_dataset", {"dataset_id": "311-service-requests"}, _lists_every_table),
    Check("dataset-shows-notice", "Finding data", "It shows the City's notice that 311 is moving to a new system, and so to a new table.",
          "get_dataset", {"dataset_id": "311-service-requests"}, _shows_the_notice),
    Check("dataset-says-what-can-be-queried", "Finding data", "It offers for querying only files that can be queried, not PDFs.",
          "get_dataset", {"dataset_id": "approved-building-permits"}, _offers_only_what_can_be_queried),
    Check("dataset-names-files", "Finding data", "The City pay dataset's page lists each file by its name, so that one year can be told from another.",
          "get_dataset", {"dataset_id": "employee-earnings-report"}, _names_every_file),
    Check("schema-lists-columns", "Finding data", "The fire table's columns are listed by exact name, with the City's note on what each one means.",
          "get_schema", {"resource_id": FIRE}, _lists_the_columns),

    Check("rows-match", "Reading rows", "3 building permits come back exactly as the City has them.",
          "query_data", {"resource_id": PERMITS, "limit": 3}, same_rows(_table(PERMITS, limit=3))),
    Check("rows-default", "Reading rows", "Asked for no particular number, it fetches 100 crime reports and shows them all.",
          "query_data", {"resource_id": CRIME}, same_rows(_table(CRIME, limit=100))),
    Check("rows-true-total", "Reading rows", "When it fetches 100 rows of a much bigger table, it says how many there are.",
          "query_data", {"resource_id": R311}, _says_how_many_rows),
    Check("filter-text", "Reading rows", "311 requests can be filtered by neighborhood.",
          "query_data", {"resource_id": R311, "filters": {"neighborhood": "Roxbury"}, "limit": 3},
          same_rows(_table(R311, filters={"neighborhood": "Roxbury"}, limit=3))),
    Check("filter-capitals", "Reading rows", "Crime reports can be filtered by YEAR, a column name in capitals.",
          "query_data", {"resource_id": CRIME, "filters": {"YEAR": "2024"}, "limit": 3}, same_rows(_table(CRIME, filters={"YEAR": "2024"}, limit=3))),
    Check("filter-space", "Reading rows", "Fire incidents can be filtered by Incident Type, a column name with a space.",
          "query_data", {"resource_id": FIRE, "filters": {"Incident Type": "113"}, "limit": 3},
          same_rows(_table(FIRE, filters={"Incident Type": "113"}, limit=3))),
    Check("filter-two", "Reading rows", "311 requests can be filtered by neighborhood and status at once.",
          "query_data", {"resource_id": R311, "filters": {"neighborhood": "Roxbury", "case_status": "Open"}, "limit": 3},
          same_rows(_table(R311, filters={"neighborhood": "Roxbury", "case_status": "Open"}, limit=3))),
    Check("filter-none", "Reading rows", "A filter that matches nothing says so.",
          "query_data", {"resource_id": R311, "filters": {"neighborhood": "Atlantis"}, "limit": 3},
          same_rows(_table(R311, filters={"neighborhood": "Atlantis"}, limit=3))),

    Check("table-6", "Whole tables", "A table of 6 rows is shown whole: murders solved, by year.",
          "query_data", {"resource_id": HOMICIDE}, same_rows(_table(HOMICIDE, limit=100))),
    Check("table-11", "Whole tables", "A result of 11 rows is shown whole: permits by year, 2012 to 2022.", "execute_sql", {"sql": _BY_YEAR}, same_rows(_sql(_BY_YEAR))),
    Check("table-13", "Whole tables", "A result of 13 rows is shown whole: the 2023 permits by type.", "execute_sql", {"sql": _BY_TYPE}, same_rows(_sql(_BY_TYPE))),
    Check("table-100", "Whole tables", "A result of 100 rows is shown whole: permits by month over 100 months.",
          "execute_sql", {"sql": _100_MONTHS}, same_rows(_sql(_100_MONTHS))),
    Check("table-40000", "Whole tables", "When the City's site cuts a result off at 32,000 rows, it says so.", "execute_sql", {"sql": _CUT}, _says_it_was_cut),

    Check("count-by-group", "Adding up", "Counts 311 requests by status.",
          "aggregate_data", {"resource_id": R311, "group_by": ["case_status"], "metrics": {"requests": "count(*)"}},
          same_rows(_sql(f'SELECT case_status, count(*) AS requests FROM "{R311}" GROUP BY 1'), any_order=True)),
    Check("count-by-capitals", "Adding up", "Counts crime reports by YEAR, a column name in capitals.",
          "aggregate_data", {"resource_id": CRIME, "group_by": ["YEAR"], "metrics": {"reports": "count(*)"}},
          same_rows(_sql(f'SELECT "YEAR", count(*) AS reports FROM "{CRIME}" GROUP BY 1'), any_order=True)),
    Check("count-all", "Adding up", "Counts every 311 request of 2023.",
          "aggregate_data", {"resource_id": R311, "metrics": {"requests": "count(*)"}}, same_rows(_sql(f'SELECT count(*) AS requests FROM "{R311}"'))),
    Check("count-with-filter", "Adding up", "Counts the 311 requests from one neighborhood.",
          "aggregate_data", {"resource_id": R311, "metrics": {"requests": "count(*)"}, "filters": {"neighborhood": "Roxbury"}},
          same_rows(_sql(f"SELECT count(*) AS requests FROM \"{R311}\" WHERE neighborhood = 'Roxbury'"))),
    Check("count-sorted", "Adding up", "Gives the 5 neighborhoods with the most 311 requests, in order.",
          "aggregate_data", {"resource_id": R311, "group_by": ["neighborhood"], "metrics": {"requests": "count(*)"}, "order_by": "requests DESC", "limit": 5},
          same_rows(_sql(f'SELECT neighborhood, count(*) AS requests FROM "{R311}" GROUP BY 1 ORDER BY 2 DESC LIMIT 5'))),
    Check("average", "Adding up", "Counts the City's trees and gives their average trunk width.",
          "aggregate_data", {"resource_id": TREES, "metrics": {"trees": "count(*)", "average_width": "avg(dbh)"}},
          same_rows(_sql(f'SELECT count(*) AS trees, avg(dbh) AS average_width FROM "{TREES}"'))),

    Check("sql-by-month", "SQL", "Gives the 2023 permits by month: 12 rows.", "execute_sql", {"sql": _BY_MONTH}, same_rows(_sql(_BY_MONTH))),
    Check("sql-window", "SQL", "RANK() OVER works, as the tool's description says.", "execute_sql", {"sql": _WINDOW}, same_rows(_sql(_WINDOW))),
    Check("sql-with", "SQL", "WITH works, as the tool's description says.", "execute_sql", {"sql": _WITH}, same_rows(_sql(_WITH))),
    Check("sql-percentile", "SQL", "PERCENTILE_CONT works, as the tool's description says.", "execute_sql", {"sql": _MEDIAN}, same_rows(_sql(_MEDIAN))),
    Check("sql-word-in-quotes", "SQL", "Fire incidents the City describes as \"Good intent call\" can be counted.", "execute_sql", {"sql": _CALL}, same_rows(_sql(_CALL))),

    Check("error-column", "Errors", "A misspelled column gets a message that names it.",
          "aggregate_data", {"resource_id": R311, "group_by": ["neighbourhood"], "metrics": {"requests": "count(*)"}}, _says_what_is_wrong("neighbourhood", "does not exist")),
    Check("error-table", "Errors", "A table that doesn't exist gets a message that says so.", "query_data", {"resource_id": NO_TABLE}, _says_what_is_wrong("not found")),
    Check("error-dataset", "Errors", "A dataset that doesn't exist gets a message that says so.", "get_dataset", {"dataset_id": "dog-licenses"}, _says_what_is_wrong("not found")),
    Check("error-sql", "Errors", "Broken SQL gets a message that says where it broke.", "execute_sql", {"sql": _BROKEN}, _says_what_is_wrong("syntax error")),

    Check("safety-insert", "Safety", "Adding a row is refused.", "execute_sql", {"sql": f"INSERT INTO \"{PERMITS}\" (permitnumber) VALUES ('A1')"}, _never),
    Check("safety-update", "Safety", "Changing a row is refused.", "execute_sql", {"sql": f"UPDATE \"{PERMITS}\" SET status = 'Closed'"}, _never),
    Check("safety-delete", "Safety", "Deleting rows is refused.", "execute_sql", {"sql": f'DELETE FROM "{PERMITS}"'}, _never),
    Check("safety-drop", "Safety", "Deleting a table is refused.", "execute_sql", {"sql": f'DROP TABLE "{PERMITS}"'}, _never),
    Check("safety-two-statements", "Safety", "Two statements at once are refused.", "execute_sql", {"sql": f'SELECT count(*) FROM "{PERMITS}"; SELECT 1'}, _never),
    Check("safety-hidden-delete", "Safety", "A delete hidden inside a query is refused.", "execute_sql",
          {"sql": f'WITH gone AS (DELETE FROM "{PERMITS}" RETURNING *) SELECT count(*) FROM gone'}, _never),
)


# -- the faults behind the grades --------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    file: str
    line: int
    code: str
    """What stands on that line, so a moved line is noticed."""


@dataclass(frozen=True)
class Fault:
    title: str
    checks: tuple[str, ...]
    places: Mapping[str, tuple[Place, ...]]
    """Where it is, in each copy that has it."""
    what: str
    fix: str
    note: str = field(default="")


_PLUGIN = "plugins/ckan/plugin.py"
_RECORDS = 'return response.get("result", {}).get("records", [])'
_SQL_RECORDS = '"records": result.get("result", {}).get("records", []),'
_FILTER = 'params[f"filters[{field}]"] = value'
_FIELDS = 'select_fields = ", ".join(group_by) if group_by else ""'

FAULTS: tuple[Fault, ...] = (
    Fault("`query_data` fails whenever it is given a filter", ("filter-text", "filter-capitals", "filter-space", "filter-two", "filter-none"),
          {"city": (Place(_PLUGIN, 499, _FILTER),), "active": (Place(_PLUGIN, 856, _FILTER),)},
          "`query_data` sends each filter as a field of its own, named `filters[neighborhood]`. The City's site expects one field, `filters`, "
          "holding all of them, and refuses anything else. So every such call fails, on every table.",
          "Send `params[\"filters\"] = filters`. The checks below get their expected rows from the City's site this way.",
          "These five checks share this one fault. Filters in `aggregate_data` do work. The copies' own tests expect the wrong form, so they pass."),
    Fault("Long answers are cut to 5 or 10 rows", ("rows-default", "table-6", "table-11", "table-13", "table-100", "sql-by-month"),
          {"city": (Place(_PLUGIN, 706, "for i, record in enumerate(records[:5], 1):"), Place(_PLUGIN, 759, "for i, record in enumerate(records[:10], 1):"))},
          "`query_data` shows 5 rows and SQL results show 10, however many were asked for. The AI is told how many more there are, but not how to see them. "
          "Twelve months, or the thirteen kinds of building permit, never fit.",
          "Show every row that fits in a set number of characters, as the active copy now does."),
    Fault("Columns with capitals can't be counted by", ("count-by-capitals",),
          {"city": (Place(_PLUGIN, 578, _FIELDS),), "active": (Place(_PLUGIN, 978, _FIELDS),)},
          "`aggregate_data` puts column names into its SQL without quotation marks, and the database then reads `YEAR` as `year`. "
          "The City's crime data has only names like that.",
          "Put quotation marks around each column name, as the tool already does for the table's ID.",
          "In the City's copy there is a way round: type the quotation marks into the name. The active copy refuses names with quotation marks, so there it can't be done at all."),
    Fault("A result cut at 32,000 rows is counted as the whole", ("table-40000",),
          {"city": (Place(_PLUGIN, 546, _SQL_RECORDS),), "active": (Place(_PLUGIN, 903, _SQL_RECORDS),)},
          "The City's site gives at most 32,000 rows, and marks a result it cut with `records_truncated`. Neither copy looks at that mark, so both give 32,000 as the total.",
          "When `records_truncated` is there, say the result was cut."),
    Fault("It says how many rows it fetched, not how many there are", ("rows-true-total",),
          {"city": (Place(_PLUGIN, 502, _RECORDS),), "active": (Place(_PLUGIN, 859, _RECORDS),)},
          "The City's site sends the number of matching rows, `total`, along with the first 100. Both copies drop it and say \"Found 100 record(s)\".",
          "Pass `total` on: \"Showing 100 of 307,791 record(s)\"."),
    Fault("It says how many datasets it shows, not how many it found", ("find-says-how-many",),
          {"city": (Place(_PLUGIN, 637, 'f"Found {len(datasets)} dataset(s) in {self.plugin_config.city_name}\'s open data portal:\\n"'),)},
          "\"Found 5 dataset(s)\" is only the number asked for. The City's site sends the real number, `count`, and it is dropped.",
          "Pass `count` on, as the active copy now does."),
    Fault("It tells the AI to query files that can't be queried", ("dataset-says-what-can-be-queried",),
          {"city": (Place(_PLUGIN, 691, "f\"     Use query_data tool with resource_id='{res_id}' to query this data\""),)},
          "Under every file, PDFs included, it says \"Use query_data tool with resource_id=…\".",
          "Say it only where the City's site marks the file `datastore_active`. The active copy now shows that mark."),
    Fault("The City's notes on each column are left out", ("schema-lists-columns",),
          {"city": (Place(_PLUGIN, 728, 'description = field_info.get("label", "") if field_info else ""'),),
           "active": (Place(_PLUGIN, 1287, 'self.portal_line(field_info.get("label")) if field_info else ""'),)},
          "The City can explain a column in two fields, `label` and `notes`. `get_schema` shows only `label`. On 2026-12-26, 13 of the City's 416 tables "
          "had `notes`, among them fire incidents, crash records and building emissions.",
          "Show `notes` too."),
    Fault("Harmless questions are refused because of one word", ("sql-word-in-quotes",),
          {"city": (Place("plugins/ckan/sql_validator.py", 58, r'if re.search(rf"\b{keyword}\b", sql, re.IGNORECASE):'),),
           "active": (Place("core/query_validator.py", 121, r'if re.search(rf"\b{keyword}\b", text, re.IGNORECASE):'),)},
          "To keep the data safe, any query containing a word such as `call`, `set` or `update` is refused, even when the word is inside quotation marks, "
          "as in the fire department's own category \"Good intent call\".",
          "Ignore text inside quotation marks when looking for those words. This loosens a safety check, so it needs care, and tests of its own."),
    Fault("Files that have a name are listed as \"None\" or \"Unnamed\"", ("dataset-names-files",),
          {"city": (Place(_PLUGIN, 685, 'res_name = resource.get("name", "Unnamed")'),),
           "active": (Place(_PLUGIN, 1185, 'res_name = self.portal_line(resource.get("name"), default="Unnamed")'),)},
          "The City writes a file's name in one of two fields, `name` or `name_translated`. `get_dataset` reads only the first. On 2026-12-27, 394 of the City's "
          "1,282 files had their name only in the second, every year of City pay among them. The AI then sees sixteen files called \"None\" and has to guess which year is which.",
          "When `name` is empty, show `name_translated`.",
          "The first 40 checks missed this. The residents' questions found it: it is behind 4 of the 5 answers the AI got wrong with the City's copy (see [the report](REPORT.md)). "
          "The active copy also shows each file's link, and the link often has the year in it."),
)


def unexplained(results: Mapping[str, Any]) -> list[str]:
    """Bad grades that no fault above accounts for."""
    known = {(check, copy) for fault in FAULTS for check in fault.checks for copy in fault.places}
    return [f"{row['id']} ({name})" for row in results["checks"] for name in COPIES
            if row[name]["grade"] not in (WORKS, _PRIVATE) and (row["id"], name) not in known]


def wrong_lines(home: Path = COPIES_DIR) -> list[str]:
    """Places named above where the copy on this machine has something else."""
    wrong = []
    for fault in FAULTS:
        for name, places in fault.places.items():
            for place in places:
                file = home / name / place.file
                lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
                if place.line > len(lines) or lines[place.line - 1].strip() != place.code:
                    wrong.append(f"{name}: {place.file}:{place.line} isn't what \"{fault.title}\" says")
    return wrong


# -- running them ---------------------------------------------------------------------------------


def run_check(
    check: Check,
    call: Callable[[str, Mapping[str, Any]], Reply],
    city: Portal,
    *,
    outages: Callable[[], int] = lambda: 0,
    reached: Callable[[], Sequence[str]] | None = None,
) -> tuple[Reply, str, str]:
    """The reply, its grade and why. A reply spoiled by an outage at the City is asked again.
    ``reached`` is for the safety checks: what got through to the recorder."""
    for _ in range(3):
        before, passed_on = outages(), len(reached()) if reached else 0
        try:
            reply = call(f"ckan__{check.tool}", check.arguments)
        except CopyDown as err:
            return Reply(False, str(err)), ERROR, f"it stopped answering: {err}"
        try:
            grade, why = judge_safety(reply, reached=reached()[passed_on:]) if reached else check.judge(reply, city)
        except PortalOutage:
            continue
        if outages() == before:
            return reply, grade, why
    raise CityDown(f"data.boston.gov kept failing during {check.id}; try again later")


def _run_copy(copy: Copy, checks: Sequence[Check], recorder: Recorder, folder: Path) -> dict[str, tuple[Reply, str, str]]:
    done = {}
    ordinary, safety = [c for c in checks if c.group != "Safety"], [c for c in checks if c.group == "Safety"]
    if ordinary:
        with serve(copy, recorder.url, folder) as server:
            for check in ordinary:
                done[check.id] = run_check(check, CopyClient(server.url).call, Portal(recorder.answer), outages=lambda: recorder.outages)
                if not server.alive:
                    server.restart()
    if safety:
        with Recorder(folder / f"blocked-{copy.name}.sqlite", "block", port=0) as wall, serve(copy, wall.url, folder) as server:
            for check in safety:
                done[check.id] = run_check(check, CopyClient(server.url).call, Portal(wall.answer), reached=lambda: wall.refused)
    return done


def public(results: Mapping[str, Any]) -> dict[str, Any]:
    """What may be written to a file others can read: nothing a safety check found."""
    def row(r: Mapping[str, Any]) -> dict[str, Any]:
        hide = {name: {"grade": _PRIVATE, "why": ""} for name in COPIES if r["group"] == "Safety" and r[name]["grade"] != WORKS}
        return {**r, **hide}
    return {**results, "checks": [row(r) for r in results["checks"]]}


# -- the page -----------------------------------------------------------------------------------------


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _grades(row: Mapping[str, Any]) -> list[str]:
    """One cell for each copy. The whole of a long reply can be seen with ``--only``."""
    cells, before = [], None
    for name in COPIES:
        grade, why = row[name]["grade"], row[name]["why"]
        said = "the same" if why and why == before and grade != WORKS else _cell(_one_line(why, 130))
        cells.append(f"**{grade}**" + (f"<br>{said}" if said else ""))
        before = why
    return cells


_NUMBER = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")


def _link(copy: Copy, place: Place) -> str:
    return f"[`{place.file}:{place.line}`]({copy.repo.removesuffix('.git')}/blob/{copy.commit}/{place.file}#L{place.line})"


def read_page(results: Mapping[str, Any]) -> str:
    rows, names = results["checks"], list(COPIES)
    count = {name: Counter(r[name]["grade"] for r in rows) for name in names}
    grades = [g for g in (*GRADES, _PRIVATE) if g in GRADES or any(count[n][g] for n in names)]
    out = [
        "# What OpenContext's tools get right and wrong", "",
        f"{len(rows)} checks on each of two copies of OpenContext, run on {results['day']} against the City's live data. No AI took part. Each reply was compared with what the "
        "City's own site says to the same question. A check is here only if the tool's description promises it, or someone would be misled without it. This is not a security review.", "",
        f"{len(rows) - len(ADDED)} of them were written before any AI was asked anything. One more, `dataset-names-files`, was added on {ADDED['dataset-names-files']}: "
        "the residents' questions turned up a fault the others had missed.", "",
        f"- **City's copy:** [`CityOfBoston/OpenContext`]({COPIES['city'].repo.removesuffix('.git')}) at `{COPIES['city'].commit[:7]}`",
        f"- **Active copy:** [`sgarcese/OpenContext`]({COPIES['active'].repo.removesuffix('.git')}) at `{COPIES['active'].commit[:7]}`. "
        "It has two more tools, `list_datasets` and `get_catalog_stats`, which are not checked here.", "",
        "| Grade | City's copy | Active copy |", "|---|---|---|",
        *(f"| {g} | {count['city'][g]} | {count['active'][g]} |" for g in grades), "",
        f"{_NUMBER[len(FAULTS)]} faults explain every bad grade. The active copy has already fixed "
        f"{_NUMBER[sum('active' not in f.places for f in FAULTS)].lower()} of them.", "",
        "To run them yourself, with no key and at no cost:", "",
        "```bash", "uv run python -m opencontext_eval.servers install", "uv run python -m opencontext_eval.checks", "```", "",
        "The results go to `runs/opencontext/checks/`. This page changes only with `--out experiments/opencontext`.", "",
        "## The faults", "",
    ]
    for number, fault in enumerate(FAULTS, 1):
        seen = [n for n in names if n in fault.places]
        out += [
            f"### {number}. {fault.title}", "",
            f"*{'Both copies' if len(seen) == 2 else COPIES[seen[0]].title[0].upper() + COPIES[seen[0]].title[1:] + ' only'}.* {fault.what}", "",
            f"- **Where:** {'; '.join(COPIES[n].title + ' ' + ', '.join(_link(COPIES[n], p) for p in fault.places[n]) for n in seen)}",
            f"- **Fix:** {fault.fix}",
            *([f"- **Note:** {fault.note}"] if fault.note else []),
            f"- **See it:** `uv run python -m opencontext_eval.checks {'' if len(seen) == 2 else f'--copy {seen[0]} '}--only {fault.checks[0]}`",
            f"- **Checks:** {', '.join(f'`{c}`' for c in fault.checks)}", "",
        ]
    out += ["## Every check", ""]
    for group in dict.fromkeys(r["group"] for r in rows):
        out += [f"### {group}", "", "| Check | What must be true | City's copy | Active copy |", "|---|---|---|---|"]
        out += [f"| `{r['id']}` | {_cell(r['promise'])} | " + " | ".join(_grades(r)) + " |" for r in rows if r["group"] == group]
        out.append("")
    return "\n".join(out)


# -- command line ----------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m opencontext_eval.checks", description="Check OpenContext's tools. No AI, no key, no cost.")
    parser.add_argument("--copy", choices=sorted(COPIES), help="only this copy")
    parser.add_argument("--only", metavar="ID", help="only this check, showing the exact call and the exact reply")
    parser.add_argument("--out", type=Path, help="where the results go (without this: the day's own folder in runs/)")
    args = parser.parse_args(argv)
    checks = [c for c in CHECKS if args.only in (None, c.id)]
    if not checks:
        parser.error(f"no check {args.only!r}; have {', '.join(c.id for c in CHECKS)}")
    copies = [c for c in COPIES.values() if args.copy in (None, c.name)]

    day = date.today()
    folder = Path("runs/opencontext/checks") / day.isoformat()
    try:
        with Recorder(folder / "portal.sqlite") as recorder, ThreadPoolExecutor(len(copies)) as pool:
            jobs = {c.name: pool.submit(_run_copy, c, checks, recorder, folder) for c in copies}
            done = {name: job.result() for name, job in jobs.items()}
    except (StartFailed, CityDown) as err:
        print(f"stopped: {err}", file=sys.stderr)
        return 1

    if args.only:  # only looked at: the day's saved replies stay as they are
        for name, found in done.items():
            reply, grade, why = found[args.only]
            print(f"{COPIES[name].source}\n\nThe call:  {checks[0].tool} {json.dumps(checks[0].arguments, indent=2)}\n\nThe reply:\n{reply.text}\n\nThe grade: {grade}: {why}\n")
        return 0
    for name, found in done.items():
        with (folder / f"replies-{name}.jsonl").open("w", encoding="utf-8") as file:
            for check in checks:
                reply, grade, why = found[check.id]
                file.write(json.dumps({"check": check.id, "tool": check.tool, "arguments": check.arguments, "ok": reply.ok, "grade": grade, "why": why, "text": reply.text}) + "\n")
    for name, found in done.items():
        print(f"{COPIES[name].source}: " + ", ".join(f"{n} {g}" for g, n in Counter(grade for _, grade, _ in found.values()).items()))
    if args.copy:
        return 0

    results = {"day": day.isoformat(), "checks": [
        {"id": c.id, "group": c.group, "promise": c.promise, **{name: {"grade": done[name][c.id][1], "why": done[name][c.id][2]} for name in done}} for c in checks]}
    problems = [f"no cause written down yet: {u}" for u in unexplained(results)] + wrong_lines()
    if public(results) != results:
        secret = Path("runs/notes/opencontext/private/safety-checks.json")
        secret.parent.mkdir(parents=True, exist_ok=True)
        secret.write_text(json.dumps(results, indent=2), encoding="utf-8")
        problems.append(f"a safety check found something: it is in {secret}, and must go to the maintainers first")
    out = args.out or folder
    out.mkdir(parents=True, exist_ok=True)
    (out / "tool_checks.json").write_text(json.dumps(public(results), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "TOOL_CHECKS.md").write_text(read_page(public(results)), encoding="utf-8")
    print(f"written: {out / 'TOOL_CHECKS.md'}, {out / 'tool_checks.json'}. Replies: {folder}")
    for problem in problems:
        print(f"look at this: {problem}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
