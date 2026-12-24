"""The shakedown CLI: plan parsing, digest lookup, and the report."""

from __future__ import annotations

import json
import os
import time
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
from harness.cache import ResponseCache
from harness.quota import load_limits
from harness.shakedown import build_model, load_plan, ollama_digest, report, run_dirs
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


CLAUDE_PLAN = """
[[run]]
name = "haiku"
provider = "anthropic"
model = "claude-haiku-5-5"
effort = "low"
claims = "slice10"
"""


def test_a_claude_run_records_its_effort_and_that_no_temperature_is_sent(tmp_path) -> None:
    config = plan(tmp_path, CLAUDE_PLAN)[0].identity.config
    assert (config.provider, config.effort, config.temperature) == ("anthropic", "low", None)
    with pytest.raises(ValueError, match="effort is required"):
        plan(tmp_path, CLAUDE_PLAN.replace('effort = "low"\n', ""))
    with pytest.raises(ValueError, match="only for provider"):
        plan(tmp_path, CLAUDE_PLAN.replace("anthropic", "openrouter"))


def test_the_claude_plan_climbs_from_haiku_and_is_apart_from_the_free_runs() -> None:
    kwargs = dict(split=load_split(), snapshot_sha256="s" * 64, git_sha="abc", git_dirty=False, digest_for=lambda m: DIGEST)
    paid = load_plan(ROOT / "experiments" / "shakedown-claude.toml", **kwargs)
    models = list(dict.fromkeys(r.identity.config.model for r in paid))
    assert models == ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"]
    # Above Haiku, a run of more than ten claims is a spending decision: list it here once approved.
    large = {r.name for r in paid if r.identity.config.model != "claude-haiku-5-5" and len(r.claim_ids) > 10}
    assert large == {"sonnet-react-dev"}
    free = load_plan(ROOT / "experiments" / "shakedown.toml", **kwargs)
    assert not any(r.identity.config.provider == "anthropic" for r in free)


def test_claude_is_capped_below_the_ten_dollar_budget() -> None:
    assert 0 < load_limits("anthropic", "claude-opus-5-6").max_usd < 10


def test_a_built_claude_model_declares_its_tools_and_shares_one_ledger(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("harness.shakedown.ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    env = make_env(tmp_path / "boston.duckdb")
    planned = plan(tmp_path, CLAUDE_PLAN)[0]
    model = build_model(planned, ResponseCache(tmp_path / "c.sqlite"), env.specs())
    assert [t.name for t in model.inner.toolset] == [t.name for t in env.specs()]
    fewer = build_model(planned, ResponseCache(tmp_path / "c.sqlite"), env.specs(("submit_verdict",)))
    assert model.identity != fewer.identity  # the forced turn is a different request with different tools
    assert (tmp_path / "budget" / "anthropic.sqlite").exists()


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
    assert "| demo r0 x@abc1234 | test / scripted | 2 | none |" in text
    assert "| test | request | infra:transient | 1 |" in text
    assert "Unexplained (unknown or harness classes): 0." in text
    assert "| demo r0 x@abc1234 | 2/2 | 0 | 2/2 |" in text  # both episodes read a doc; both citations exist
    assert "read_csv" in text  # the guard rejection is in the audit sample


def test_run_dirs_keeps_only_each_runs_latest_directory(tmp_path) -> None:
    root = tmp_path / "shakedown"

    def write(rel: str, replicate: int) -> Path:
        path = root / rel / "run.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"run_id": "r", "identity": {"replicate_index": replicate, "git_sha": "abc"}}))
        return path

    old = write("name/old", 0)
    new = write("name/new", 0)
    other = write("other/x", 1)
    stale = time.time() - 1000
    os.utime(old, (stale, stale))

    assert run_dirs(root) == sorted([new.parent, other.parent])
    assert run_dirs(root, latest_only=False) == sorted([old.parent, new.parent, other.parent])
