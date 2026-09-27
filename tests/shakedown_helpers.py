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
