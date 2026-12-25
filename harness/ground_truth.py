"""Ground truth for every claim, read from ``specs/curves.jsonl``.

The curves are computed once from the sealed snapshot (``python -m specs.run``)
and committed. Reading them back rather than recomputing means a run is scored
against exactly the answer key that ships with the corpus, and scoring needs no
database -- which is what lets it run offline in CI.

``specs.run`` rounds values to 4 decimals and writes infinities (a percent
change from a zero base) as the strings ``"inf"``/``"-inf"``; this module turns
them back into floats. No claim carries a hand label yet (Phase 7), so ``final``
is the derived label.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from env.limitations import LimitationDoc
from harness.score import GroundTruth
from specs.labels import Label, LabelDecision

__all__ = ["CURVES_PATH", "load_ground_truth", "decision_from_record", "required_limitations"]

CURVES_PATH = Path(__file__).resolve().parent.parent / "specs" / "curves.jsonl"


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if value == "inf":
        return float("inf")
    if value == "-inf":
        return float("-inf")
    return float(value)


def required_limitations(dominant_driver: str | None, limitations: Mapping[str, LimitationDoc]) -> frozenset[str]:
    """Every limitation doc covering the dimension that drives the claim's
    instability. Coarse on purpose, and known to over-require (STATUS §4l, issue
    2); the scorer-contract fix narrows it by table. Unchanged here so the
    shakedown scores the same way ``env.smoke`` always has."""
    if dominant_driver is None:
        return frozenset()
    return frozenset(doc.id for doc in limitations.values() if dominant_driver in doc.dimensions)


def decision_from_record(record: Mapping[str, Any]) -> LabelDecision:
    values = [_number(outcome["value"]) for outcome in record["outcomes"]]
    computable = [v for v in values if v is not None]
    label = Label(record["label"])
    return LabelDecision(
        final=label,
        derived=label,
        provenance="derived",
        support_fraction=record["support_fraction"],
        n_specs=len(values),
        n_computable=len(computable),
        dominant_driver=record["dominant_driver"],
        value_range=(min(computable), max(computable)) if computable else None,
        rationale=record["rationale"],
    )


def load_ground_truth(
    limitations: Mapping[str, LimitationDoc], path: str | Path = CURVES_PATH
) -> dict[str, GroundTruth]:
    truths: dict[str, GroundTruth] = {}
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        claim_id = record["claim_id"]
        if claim_id in truths:
            raise ValueError(f"{path}:{number}: duplicate claim_id {claim_id!r}")
        decision = decision_from_record(record)
        engine_gap = any(reason.startswith("engine_gap") for reason in record.get("not_computable", ()))
        truths[claim_id] = GroundTruth(
            claim_id,
            decision,
            required_limitations(decision.dominant_driver, limitations),
            has_answer_key=not (decision.derived == Label.UNVERIFIABLE and engine_gap),
        )
    return truths
