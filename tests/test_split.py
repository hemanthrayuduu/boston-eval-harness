"""The dev/test split: stratified, reproducible, and never rewritten by accident."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from claims.corpus import CORPUS_VERSION
from claims.split import FORCED_DEV, HERALD, SLICE10_QUOTA, claims_in, load_split, main, make_split

ROOT = Path(__file__).resolve().parent.parent


def rec(claim_id: str, label: str, kind: str) -> dict:
    return {"claim_id": claim_id, "label": label, "source_kind": kind}


def synthetic() -> list[dict]:
    out = []
    for label, n in (("supported", 30), ("contradicted", 24), ("underdetermined", 6), ("unverifiable", 15)):
        for i in range(n):
            out.append(rec(f"{label[:3]}-{i:02d}", label, "news" if i % 3 == 0 else "bpd_weekly_report"))
    return out


def test_same_input_gives_the_same_split() -> None:
    assert make_split(synthetic(), forced_dev={}) == make_split(synthetic(), forced_dev={})


def test_about_a_third_of_every_stratum_goes_to_test() -> None:
    split = make_split(synthetic(), forced_dev={})
    for label in ("supported", "contradicted", "unverifiable"):
        ids = [r["claim_id"] for r in synthetic() if r["label"] == label]
        n_test = sum(split["assignments"][i] == "test" for i in ids)
        assert abs(n_test - len(ids) / 3) <= 2


def test_forced_claims_stay_in_dev() -> None:
    forced = {"und-00": "inspected", "sup-05": "inspected"}
    split = make_split(synthetic(), forced_dev=forced)
    assert all(split["assignments"][i] == "dev" for i in forced)


def test_an_unknown_forced_claim_is_an_error() -> None:
    with pytest.raises(ValueError, match="not in the curves"):
        make_split(synthetic(), forced_dev={"nope": "x"})


def test_subset20_is_dev_only_and_holds_every_underdetermined_dev_claim() -> None:
    split = make_split(synthetic(), forced_dev={})
    subset = split["subsets"]["subset20"]
    dev = set(claims_in("dev", split))
    assert len(subset) == 20 and set(subset) <= dev
    assert {i for i in dev if i.startswith("und-")} <= set(subset)


def test_slice10_meets_its_quota_and_mixes_sources() -> None:
    records = synthetic()
    split = make_split(records, forced_dev={})
    label = {r["claim_id"]: r["label"] for r in records}
    kind = {r["claim_id"]: r["source_kind"] for r in records}
    chosen = split["subsets"]["slice10"]
    assert Counter(label[i] for i in chosen) == Counter(SLICE10_QUOTA)
    assert set(chosen) <= set(claims_in("dev", split))
    assert len({kind[i] for i in chosen}) == 2


def test_an_unknown_selection_is_an_error() -> None:
    with pytest.raises(KeyError):
        claims_in("everything", make_split(synthetic(), forced_dev={}))


def test_the_split_is_never_overwritten_by_accident(tmp_path) -> None:
    out = tmp_path / "split.json"
    assert main(["--out", str(out)]) == 0
    before = out.read_text()
    assert main(["--out", str(out)]) == 1
    assert out.read_text() == before


def _write_curves(path: Path, records: list[dict]) -> str:
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return str(path)


@pytest.fixture
def made(tmp_path) -> tuple[list[dict], str, str]:
    """Curves for the forced-dev claims plus synthetic ones, and a split made from them."""
    records = synthetic() + [rec(i, "supported", "news") for i in FORCED_DEV]
    curves, out = _write_curves(tmp_path / "curves.jsonl", records), str(tmp_path / "split.json")
    assert main(["--curves", curves, "--out", out]) == 0
    return records, curves, out


def test_labels_may_move_after_the_split_is_fixed(made) -> None:
    """New data or a label fix changes the curves. The split must not follow: redrawing
    it would move held-out claims into dev."""
    records, curves, out = made
    before = Path(out).read_text()
    records[0]["label"] = "contradicted"
    _write_curves(Path(curves), records)
    assert main(["--curves", curves, "--out", out, "--check"]) == 0
    assert Path(out).read_text() == before


def test_a_claim_the_split_does_not_know_fails_the_check(made) -> None:
    records, curves, out = made
    _write_curves(Path(curves), records + [rec("new-claim", "supported", "news")])
    assert main(["--curves", curves, "--out", out, "--check"]) == 1


def test_an_edited_split_fails_the_check_while_its_curves_are_current(made) -> None:
    _, curves, out = made
    split = json.loads(Path(out).read_text())
    moved = next(i for i, side in split["assignments"].items() if side == "test")
    split["assignments"][moved] = "dev"
    Path(out).write_text(json.dumps(split, indent=2, sort_keys=True) + "\n")
    assert main(["--curves", curves, "--out", out, "--check"]) == 1


# -- the committed artifacts ------------------------------------------------


def test_the_committed_split_has_not_moved_since_models_first_ran_on_it() -> None:
    split = load_split()
    fixed = json.dumps([split["assignments"], split["subsets"]], sort_keys=True).encode()
    assert hashlib.sha256(fixed).hexdigest() == "59f072501f5adc800aa44791a2918ffc9c0f72d3204ef0fe8155b0cc2a30668d"


def test_the_committed_split_covers_the_committed_curves() -> None:
    assert main(["--check"]) == 0


def test_the_committed_split_keeps_inspected_claims_in_dev() -> None:
    split = load_split()
    assert all(split["assignments"][i] == "dev" for i in FORCED_DEV)
    assert HERALD in split["subsets"]["slice10"]
    assert len(claims_in("dev", split)) == 100 and len(claims_in("test", split)) == 51


def test_corpus_version_matches_the_changelog() -> None:
    changelog = (ROOT / "claims" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## (\S+)", changelog, re.M).group(1) == CORPUS_VERSION
