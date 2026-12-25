"""The sandbox must contain what the guard would have caught, independently.

Two layers, deliberately not sharing assumptions: if a guard rule is wrong or a
new DuckDB function slips past it, ``enable_external_access=false`` and process
isolation still hold the line.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import pytest

from env.sandbox import execute


@pytest.fixture(scope="module")
def db(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("snapshot") / "boston.duckdb"
    conn = duckdb.connect(str(path))
    conn.execute(
        "CREATE TABLE crime_incidents AS "
        "SELECT * FROM (VALUES ('Roxbury', 3), ('Dorchester', 438)) AS t(nbhd, n)"
    )
    conn.close()
    return str(path)


@pytest.fixture(scope="module")
def secret(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("secrets") / "secret.csv"
    path.write_text("user,token\nadmin,hunter2\n")
    return str(path)


def test_valid_query_returns_rows(db: str) -> None:
    result = execute(db, "SELECT nbhd, n FROM crime_incidents ORDER BY n")
    assert result.ok
    assert result.row_count == 2
    assert result.columns == ["nbhd", "n"]
    assert result.rows[0][0] == "Roxbury"
    assert result.latency_ms > 0


def test_local_file_read_is_blocked_at_the_engine(db: str, secret: str) -> None:
    """The vulnerability this whole module exists for.

    On a plain ``read_only=True`` connection this returns ('admin', 'hunter2').
    """
    result = execute(db, f"SELECT * FROM read_csv('{secret}')")
    assert not result.ok
    assert "hunter2" not in (result.error or "")


def test_filesystem_write_is_blocked(db: str, tmp_path) -> None:
    target = tmp_path / "exfil.csv"
    result = execute(db, f"COPY (SELECT 1) TO '{target}'")
    assert not result.ok
    assert not target.exists()


def test_timeout_kills_runaway_query(db: str) -> None:
    # DuckDB has no statement_timeout, so this is the only mechanism there is.
    runaway = (
        "SELECT count(*) FROM range(100000000) a, range(100000000) b, range(100000000) c"
    )
    result = execute(db, runaway, timeout_s=2.0)
    assert not result.ok
    assert result.timed_out
    assert result.latency_ms < 10_000


def test_engine_memory_limit_is_set_on_every_platform(db: str) -> None:
    """The portable cap. On macOS it is the only one, so it must actually land."""
    result = execute(
        db, "SELECT current_setting('memory_limit')", max_memory_bytes=256 * 1024**2
    )
    assert result.ok
    # 75% of 256 MiB, rendered by DuckDB.
    assert result.rows[0][0] == "192.0 MiB"


@pytest.mark.skipif(
    sys.platform not in {"linux", "darwin"}, reason="rlimit behaviour is OS-specific"
)
def test_rlimit_is_reported_honestly(db: str) -> None:
    """Linux honours RLIMIT_AS; macOS rejects it. The result says which happened
    rather than silently claiming a hard cap that is not there."""
    result = execute(db, "SELECT 1")
    assert result.ok
    assert result.rlimit_applied is (sys.platform == "linux")


def test_syntax_error_is_classified_not_raised(db: str) -> None:
    result = execute(db, "SELECT FROM WHERE")
    assert not result.ok
    assert result.error_class in {"syntax_error", "sql_error"}


def test_missing_table_is_classified(db: str) -> None:
    result = execute(db, "SELECT * FROM does_not_exist")
    assert not result.ok
    assert result.error_class in {"catalog_error", "sql_error"}


def test_worker_failure_does_not_kill_the_harness(db: str) -> None:
    """Whatever happens in the subprocess, execute() returns a value."""
    for sql in ["SELECT 1/0", "SELECT * FROM range(1e18)", "SELECT abcdef"]:
        result = execute(db, sql, timeout_s=3.0)
        assert isinstance(result.ok, bool)
        if not result.ok:
            assert result.error_class


def test_snapshot_is_not_mutated(db: str) -> None:
    before = duckdb.connect(db, read_only=True).execute(
        "SELECT count(*) FROM crime_incidents"
    ).fetchone()[0]
    execute(db, "INSERT INTO crime_incidents VALUES ('Fenway', 1)")
    execute(db, "DROP TABLE crime_incidents")
    after = duckdb.connect(db, read_only=True).execute(
        "SELECT count(*) FROM crime_incidents"
    ).fetchone()[0]
    assert before == after == 2


def test_sandbox_settings_are_applied_and_the_scratch_dir_is_removed(tmp_path) -> None:
    db = tmp_path / "s.duckdb"
    duckdb.connect(str(db)).close()
    result = execute(db, "SELECT current_setting('threads'), current_setting('temp_directory'), "
                         "current_setting('enable_external_access')")
    assert result.ok, result.error
    threads, temp_dir, external = result.rows[0]
    assert threads == 1 and external is False
    # temp_directory is a subdirectory of the scratch dir that does not exist yet
    # (see test_model_sql_cannot_write_into_the_scratch_directory for why), so the
    # scratch dir itself is temp_dir's parent.
    assert Path(temp_dir).parent.name.startswith("duckdb-spill-")
    assert not Path(temp_dir).parent.exists()


def test_an_unordered_group_by_gives_the_same_rows_every_time(tmp_path) -> None:
    db = tmp_path / "g.duckdb"
    conn = duckdb.connect(str(db))
    conn.execute("CREATE TABLE t AS SELECT 'D' || (range % 13) AS k, 'I' || (range // 2) AS v FROM range(1000000)")
    conn.close()
    outputs = {json.dumps(execute(db, "SELECT k, count(DISTINCT v) FROM t GROUP BY k").rows) for _ in range(4)}
    assert len(outputs) == 1


def test_model_sql_cannot_change_the_settings(db: str) -> None:
    assert not execute(db, "SET threads = 8").ok


def test_model_sql_cannot_write_into_the_scratch_directory(db: str) -> None:
    """enable_external_access=false adds temp_directory to allowed_directories, so a
    write into it must be blocked some other way: pointing DuckDB at a subdirectory
    that does not exist yet, created lazily by DuckDB only for a real spill."""
    result = execute(db, "COPY (SELECT 1) TO (current_setting('temp_directory') || '/x.csv')")
    assert not result.ok


def test_the_temp_directory_size_cap_is_enforced(tmp_path) -> None:
    db = tmp_path / "big.duckdb"
    conn = duckdb.connect(str(db))
    conn.execute("CREATE TABLE t AS SELECT lpad(range::VARCHAR, 64, '0') AS h FROM range(2000000)")
    conn.close()
    sql = "SELECT count(*), max(c) FROM (SELECT h, count(*) c FROM t GROUP BY h)"

    capped = execute(db, sql, max_memory_bytes=80 * 1024**2, max_temp_bytes=1024**2)
    assert not capped.ok
    assert capped.error_class == "memory_exceeded"
    assert "offload" in (capped.error or "")
    # Only a query that actually spills makes this check meaningful.
    assert not (tmp_path / "big.duckdb.tmp").exists()

    uncapped = execute(db, sql, max_memory_bytes=80 * 1024**2)
    assert uncapped.ok
