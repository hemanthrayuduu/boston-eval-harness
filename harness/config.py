"""Run configuration and run identity.

Two identifiers, deliberately distinct:

``config_hash``
    Hashes only the knobs that define *what the system under test is*. Stable
    across replicates, so five variance runs of the same setup group together.

``run_id``
    Hashes the config together with everything else that can move a number:
    the data snapshot, the code, the scorer, the claim corpus, and the replicate
    index. Two runs that differ in any of those get different IDs.

The v2 roadmap used ``run_id = sha256(config)`` alone, which collides on exactly
the case Phase 9 needs -- five identical runs at temperature 0 to measure
variance would all share one ID. Splitting the two fixes that and makes
"why did this number move?" answerable by diffing identity components.

Note that ``model`` must be a *dated* model ID. Aliases are repointed by
providers without notice, so an alias silently breaks reproducibility.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

__all__ = ["FIXED_CLAUDE_MODELS", "RetrieverConfig", "RunConfig", "RunIdentity", "canonical_json", "sha256_of", "require_publishable"]

# A pinned hosted model carries an explicit date: claude-opus-5-2026-01-15,
# gpt-5-20260114. A bare version suffix does not count -- "claude-opus-5" ends in
# a digit but is an alias that providers repoint. Self-hosted models have no date,
# so they pin via `model_digest` instead.
_DATED_MODEL = re.compile(r"\d{4}-\d{2}-\d{2}$|\d{8}$")

# The exceptions, by name: Claude IDs with no date that Anthropic documents as fixed
# versions, not aliases (checked 2026-12-25).
# https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions
FIXED_CLAUDE_MODELS = frozenset({"claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"})


def canonical_json(payload: Any) -> str:
    """Deterministic JSON: sorted keys, no incidental whitespace."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RetrieverConfig(BaseModel):
    """Retrieval spec. Part of the config hash, so changing it forks the run ID."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["none", "bm25", "dense", "hybrid"] = "none"
    embedding_model: str | None = None
    top_k: int = Field(default=5, ge=1, le=100)
    chunker: Literal["table", "column", "hybrid"] = "table"
    rerank: bool = False
    # Exact search by default: at a few thousand chunks ANN buys no speed and
    # conflates index recall loss with retriever quality in the ablation.
    exact_search: bool = True


class RunConfig(BaseModel):
    """Everything that defines the system under test for one run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str
    model_digest: str | None = None
    """What pins the version when `model` carries no date: the content hash of a
    self-hosted model (e.g. an Ollama digest), or the provider's own permanent, dated
    name for it (OpenRouter's ``canonical_slug``)."""
    temperature: float | None = Field(default=0.0, ge=0.0, le=2.0)
    """None means it is not sent: the Claude 5 models reject it."""
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    """Claude's control over how much the model thinks and writes, in place of temperature."""
    max_tokens: int = Field(default=4096, gt=0)
    scaffold: Literal["single_shot", "react", "plan_execute"] = "react"
    step_budget: int = Field(default=12, ge=1, le=100)
    prompt_template_id: str = "default"
    retriever: RetrieverConfig = RetrieverConfig()
    tools_enabled: tuple[str, ...] = (
        "list_tables",
        "describe_table",
        "query",
        "read_limitation_doc",
        "submit_verdict",
    )
    purpose: Literal["publish", "shakedown"] = "publish"
    """``shakedown`` runs exist to break the harness, not to produce results. They
    may use unpinned models (free endpoints have no dated IDs), and
    `require_publishable` refuses them. Hashed like every field, so a shakedown run
    can never share an ID with a publishable one."""
    provider: str | None = None
    """Who serves the model. The same model ID on two providers is two systems
    under test: different hardware, quantization and serving stack."""
    context_window: int | None = Field(default=None, gt=0)
    """For self-hosted models: the context the server allocates (Ollama
    ``num_ctx``). It changes behavior, so it is part of the identity."""

    @model_validator(mode="after")
    def _require_pinned_model(self) -> RunConfig:
        pinned = _DATED_MODEL.search(self.model) or self.model_digest or self.model in FIXED_CLAUDE_MODELS
        if self.purpose == "publish" and not pinned:
            raise ValueError(
                f"model {self.model!r} is not pinned: it carries no date and no "
                "model_digest. Provider aliases are repointed without notice, which "
                "silently breaks reproducibility and leaves no trace of why a "
                "number moved. Use a dated ID or supply model_digest (or set "
                "purpose='shakedown' for a run whose numbers are never published)."
            )
        return self

    @model_validator(mode="after")
    def _sampling_matches_the_provider(self) -> RunConfig:
        """The record must say what was sent, not what would have been."""
        if self.provider == "anthropic":
            if self.temperature is not None:
                raise ValueError("Claude takes no temperature; set temperature=None, and effort instead")
            if self.effort is None:
                raise ValueError("effort is required for provider 'anthropic': its default differs by model")
        elif self.effort is not None:
            raise ValueError(f"effort is only for provider 'anthropic', not {self.provider!r}")
        return self

    @property
    def publishable(self) -> bool:
        return self.purpose == "publish"

    @field_validator("tools_enabled")
    @classmethod
    def _normalize_tools(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        # Sorted so that tool *order* never changes the hash, only tool *set*.
        return tuple(sorted(set(value)))

    def config_hash(self) -> str:
        return sha256_of(canonical_json(self.model_dump(mode="json")))


class RunIdentity(BaseModel):
    """Full provenance of one run. ``run_id`` is derived from all of it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    config: RunConfig
    snapshot_sha256: str
    git_sha: str
    scorer_version: str
    corpus_version: str
    replicate_index: int = Field(default=0, ge=0)
    git_dirty: bool = False
    tool_source: str | None = None
    """For a run on someone else's tools: whose, and which version ("city@5549481")."""
    data_day: str | None = None
    """For a run on live data: the day it was read. ``snapshot_sha256`` is then the
    hash of that day's answers."""

    @property
    def config_hash(self) -> str:
        return self.config.config_hash()

    @property
    def run_id(self) -> str:
        # Only when set, so the ID of every run made before these existed is unchanged.
        live = {k: v for k, v in (("tool_source", self.tool_source), ("data_day", self.data_day)) if v is not None}
        return sha256_of(
            canonical_json(
                {
                    **live,
                    "config_hash": self.config_hash,
                    "snapshot_sha256": self.snapshot_sha256,
                    "git_sha": self.git_sha,
                    "git_dirty": self.git_dirty,
                    "scorer_version": self.scorer_version,
                    "corpus_version": self.corpus_version,
                    "replicate_index": self.replicate_index,
                }
            )
        )

    @property
    def short_run_id(self) -> str:
        return self.run_id[:12]

    def comparable_with(self, other: RunIdentity) -> bool:
        """Whether two runs may be diffed without ``--force``.

        Scores computed against different corpora or scorers are not comparable,
        and silently comparing them is how a regression gate lies to you.
        """
        return (
            self.corpus_version == other.corpus_version
            and self.scorer_version == other.scorer_version
            and self.snapshot_sha256 == other.snapshot_sha256
        )


def require_publishable(identity: RunIdentity) -> None:
    """Call before anything that publishes a number: a leaderboard, a README
    table, a baseline."""
    if not identity.config.publishable:
        raise ValueError(
            f"run {identity.run_id[:12]} is a {identity.config.purpose} run: its numbers "
            "are harness diagnostics and are never published"
        )
