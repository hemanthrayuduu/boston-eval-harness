"""Run identity must fork on exactly the things that can move a number, and
nothing else."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from harness.config import RetrieverConfig, RunConfig, RunIdentity, require_publishable

MODEL = "claude-opus-5-2026-01-15"


def make_identity(**overrides) -> RunIdentity:
    base = {
        "config": RunConfig(model=MODEL),
        "snapshot_sha256": "a" * 64,
        "git_sha": "abc1234",
        "scorer_version": "1.0.0",
        "corpus_version": "2026-07-01",
        "replicate_index": 0,
    }
    config_overrides = overrides.pop("config_overrides", None)
    if config_overrides:
        base["config"] = RunConfig(model=MODEL, **config_overrides)
    base.update(overrides)
    return RunIdentity(**base)


class TestConfigHash:
    def test_is_stable_across_instances(self) -> None:
        assert RunConfig(model=MODEL).config_hash() == RunConfig(model=MODEL).config_hash()

    def test_tool_order_does_not_matter_but_tool_set_does(self) -> None:
        a = RunConfig(model=MODEL, tools_enabled=("query", "list_tables"))
        b = RunConfig(model=MODEL, tools_enabled=("list_tables", "query"))
        c = RunConfig(model=MODEL, tools_enabled=("list_tables",))
        assert a.config_hash() == b.config_hash()
        assert a.config_hash() != c.config_hash()

    @pytest.mark.parametrize(
        "overrides",
        [
            {"temperature": 0.7},
            {"scaffold": "single_shot"},
            {"step_budget": 25},
            {"prompt_template_id": "caveat_loaded"},
            {"retriever": RetrieverConfig(kind="hybrid")},
            {"retriever": RetrieverConfig(top_k=20)},
            {"retriever": RetrieverConfig(rerank=True)},
        ],
        ids=lambda o: next(iter(o)) + "=" + str(next(iter(o.values())))[:24],
    )
    def test_changes_when_any_knob_changes(self, overrides) -> None:
        assert RunConfig(model=MODEL, **overrides).config_hash() != RunConfig(
            model=MODEL
        ).config_hash()


class TestModelPinning:
    @pytest.mark.parametrize("alias", ["claude-opus-5", "gpt-5", "llama3", "sonnet"])
    def test_undated_alias_rejected(self, alias: str) -> None:
        # Aliases get repointed by providers. Accepting one means a run is not
        # reproducible and nothing in the trace would reveal why.
        with pytest.raises(ValidationError):
            RunConfig(model=alias)

    @pytest.mark.parametrize("pinned", ["claude-opus-5-2026-01-15", "gpt-5-20260114"])
    def test_dated_id_accepted(self, pinned: str) -> None:
        assert RunConfig(model=pinned).model == pinned

    def test_undated_model_accepted_when_digest_supplied(self) -> None:
        # Self-hosted models have no release date; the digest is the pin.
        config = RunConfig(model="qwen3-32b-instruct", model_digest="sha256:abc123")
        assert config.model_digest == "sha256:abc123"

    def test_digest_participates_in_config_hash(self) -> None:
        a = RunConfig(model="qwen3-32b-instruct", model_digest="sha256:aaa")
        b = RunConfig(model="qwen3-32b-instruct", model_digest="sha256:bbb")
        assert a.config_hash() != b.config_hash()


class TestRunId:
    @pytest.mark.parametrize(
        "overrides",
        [
            {"snapshot_sha256": "b" * 64},
            {"git_sha": "def5678"},
            {"git_dirty": True},
            {"scorer_version": "1.1.0"},
            {"corpus_version": "2026-08-01"},
            {"replicate_index": 1},
            {"config_overrides": {"temperature": 0.7}},
        ],
        ids=lambda o: next(iter(o)),
    )
    def test_forks_on_every_identity_component(self, overrides) -> None:
        assert make_identity().run_id != make_identity(**overrides).run_id

    def test_is_stable_when_nothing_changes(self) -> None:
        assert make_identity().run_id == make_identity().run_id

    def test_replicates_differ_in_run_id_but_share_config_hash(self) -> None:
        """The variance experiment needs both halves of this.

        v2's `run_id = sha256(config)` made five identical runs collide on one ID,
        so run-to-run stddev could not be recorded at all.
        """
        replicates = [make_identity(replicate_index=i) for i in range(5)]
        assert len({r.run_id for r in replicates}) == 5
        assert len({r.config_hash for r in replicates}) == 1


class TestComparability:
    def test_same_provenance_is_comparable(self) -> None:
        assert make_identity().comparable_with(make_identity(config_overrides={"step_budget": 3}))

    @pytest.mark.parametrize(
        "overrides",
        [{"corpus_version": "2026-08-01"}, {"scorer_version": "2.0.0"}, {"snapshot_sha256": "c" * 64}],
        ids=lambda o: next(iter(o)),
    )
    def test_shifted_ground_truth_is_not_comparable(self, overrides) -> None:
        # Diffing across these silently compares scores computed against
        # different answer keys. That is how a regression gate lies.
        assert not make_identity().comparable_with(make_identity(**overrides))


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


class TestLiveData:
    """A run against live data also records whose tools it used, and on which day."""

    def test_run_ids_without_the_new_fields_are_what_they_were(self) -> None:
        # Printed before the fields existed (2026-12-26). Every older run depends on it.
        assert make_identity().run_id == "b9d18b706fbeca48d22b17c4af8c541e46dec6015ed1803b667d898b295625a7"

    def test_the_copy_and_the_day_are_part_of_the_run_id(self) -> None:
        ids = {make_identity(tool_source=copy, data_day=day).run_id
               for copy in ("city@5549481", "active@fa3d7ff") for day in ("2026-12-26", "2026-12-27")}
        assert len(ids | {make_identity().run_id}) == 5

    def test_a_fixed_claude_id_may_be_published_and_an_alias_may_not(self) -> None:
        """Anthropic documents these IDs, which carry no date, as fixed versions."""
        claude = dict(provider="anthropic", temperature=None, effort="medium")
        assert RunConfig(model="claude-haiku-5-5", **claude).publishable
        with pytest.raises(ValidationError, match="not pinned"):
            RunConfig(model="claude-opus-5", **claude)
