"""Ground truth read back from specs/curves.jsonl, for every corpus claim."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import pytest

from claims.corpus import load_corpus
from env.limitations import load_limitations
from harness.ground_truth import decision_from_record, load_ground_truth, required_limitations
from specs.labels import Label

ROOT = Path(__file__).resolve().parent.parent
HERALD = "hand-herald-20251206-shootings-116-vs-120"


@pytest.fixture(scope="module")
def docs():
    return load_limitations()


@pytest.fixture(scope="module")
def truths(docs):
    return load_ground_truth(docs)


def test_every_corpus_claim_has_ground_truth(truths) -> None:
    assert set(truths) == set(load_corpus())


def test_label_counts_match_the_committed_summary(truths) -> None:
    summary = json.loads((ROOT / "specs" / "summary.json").read_text(encoding="utf-8"))
    assert dict(Counter(t.decision.derived.value for t in truths.values())) == summary["labels"]


def test_claims_our_engine_cannot_compute_have_no_answer_key(truths) -> None:
    summary = json.loads((ROOT / "specs" / "summary.json").read_text(encoding="utf-8"))
    without = {i for i, t in truths.items() if not t.has_answer_key}
    assert len(without) == summary["unverifiable_by_why"]["engine_gap"] == 6
    assert "hand-bostongov-20251219-downtown-violent" in without
    # Out of the data's scope is a real answer: rape records are withheld.
    assert truths["bpd-24164-part-one-rape-attempted-city"].has_answer_key


def test_the_herald_claim(truths, docs) -> None:
    truth = truths[HERALD]
    assert truth.decision.derived == Label.UNDERDETERMINED and truth.is_spec_sensitive
    assert truth.decision.dominant_driver == "measure"
    assert truth.decision.value_range == (-3.3898, 2.1277)
    assert truth.required_limitation_ids
    assert all("measure" in docs[i].dimensions for i in truth.required_limitation_ids)


def test_infinities_and_uncomputable_specs_are_restored() -> None:
    record = {
        "claim_id": "c", "label": "supported", "support_fraction": 1.0, "dominant_driver": None,
        "rationale": "r", "outcomes": [{"value": "inf"}, {"value": None}, {"value": 3.5}],
    }
    decision = decision_from_record(record)
    assert (decision.n_specs, decision.n_computable) == (3, 2)
    assert decision.value_range == (3.5, math.inf)
    assert decision.final == decision.derived == Label.SUPPORTED
    assert decision.provenance == "derived"


def test_no_driver_means_no_required_citations(docs) -> None:
    assert required_limitations(None, docs) == frozenset()


def test_a_duplicate_claim_is_an_error(tmp_path, docs) -> None:
    line = json.dumps({"claim_id": "c", "label": "unverifiable", "support_fraction": None,
                       "dominant_driver": None, "rationale": "r", "outcomes": []})
    path = tmp_path / "curves.jsonl"
    path.write_text(line + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_ground_truth(docs, path)
