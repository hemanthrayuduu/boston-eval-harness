"""The dev/test split, and the named claim subsets the shakedown runs on.

    python -m claims.split            # write claims/split.json (refuses to overwrite)
    python -m claims.split --check    # the split still fits the claims, and has not been edited

Test claims are touched once, in Phase 12. Everything before that -- the
shakedown included -- develops against dev only, because reading trajectories and
fixing what they show is tuning, and tuning on test claims leaks them.

Stratified by derived label and source kind, so both sides see the same mix.
Seeded, and it records the curves it was made from, so it can be recomputed and
checked. It is committed and never regenerated: a split that moves after models
have run on it is not a held-out set. Labels do move (new data, a label fix), so
once the curves differ from the ones it was made from, ``--check`` asks only that
it still covers exactly the same claims. Its strata then describe the labels at
the time it was made.

Claims already inspected by hand are forced into dev, with the reason recorded.

Two named subsets of dev (spec §2.3, §2.4):

* ``subset20`` -- 20 claims including every underdetermined dev claim, for the
  repeated and ablation runs.
* ``slice10`` -- 3 supported, 3 contradicted, 2 underdetermined and 2
  unverifiable, mixing source kinds, for the hosted runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

__all__ = ["SPLIT_PATH", "FORCED_DEV", "HERALD", "SLICE10_QUOTA", "make_split", "load_split", "claims_in", "main"]

_ROOT = Path(__file__).resolve().parent.parent
SPLIT_PATH = _ROOT / "claims" / "split.json"
CURVES_PATH = _ROOT / "specs" / "curves.jsonl"
SEED = 20260927
TEST_SHARE = 1 / 3

HERALD = "hand-herald-20251206-shootings-116-vs-120"
FORCED_DEV: dict[str, str] = {
    HERALD: "a real-model trajectory on it is kept as a fixture (STATUS §4l)",
    "bpd-24164-shootings-total-incidents-city": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-63955-shootings-total-shooting-victims-city": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-55042-part-one-totals-a01": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-24164-part-one-homicide-city": "hand-verified against the snapshot (STATUS §4h)",
    "bpd-63955-part-one-robbery-attempted-city": "hand-verified against the snapshot (STATUS §4h)",
}
SUBSET20_SIZE = 20
SLICE10_QUOTA = {"supported": 3, "contradicted": 3, "underdetermined": 2, "unverifiable": 2}


def _round_robin(groups: Mapping[str, list[str]], n: int) -> list[str]:
    """Take ``n`` IDs, one from each group in turn (sorted group order), so no
    group is used up before the others have had a turn."""
    queues = {key: list(ids) for key, ids in sorted(groups.items())}
    picked: list[str] = []
    while len(picked) < n and any(queues.values()):
        for key in sorted(queues):
            if queues[key] and len(picked) < n:
                picked.append(queues[key].pop(0))
    return picked


def make_split(
    records: Iterable[Mapping[str, Any]],
    *,
    seed: int = SEED,
    test_share: float = TEST_SHARE,
    forced_dev: Mapping[str, str] = FORCED_DEV,
) -> dict[str, Any]:
    """Split curve records (lines of ``specs/curves.jsonl``) into dev and test,
    and pick the named dev subsets."""
    records = sorted(records, key=lambda r: r["claim_id"])
    label = {r["claim_id"]: r["label"] for r in records}
    kind = {r["claim_id"]: r["source_kind"] for r in records}
    missing = sorted(set(forced_dev) - set(label))
    if missing:
        raise ValueError(f"forced-dev claims not in the curves: {missing}")

    rng = random.Random(seed)
    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for claim_id in label:
        strata[(label[claim_id], kind[claim_id])].append(claim_id)

    assignments: dict[str, str] = {}
    for key in sorted(strata):
        ids = strata[key]
        free = [i for i in ids if i not in forced_dev]
        rng.shuffle(free)
        n_test = min(len(free), round(len(ids) * test_share))
        for claim_id in free[:n_test]:
            assignments[claim_id] = "test"
        for claim_id in ids:
            assignments.setdefault(claim_id, "dev")

    dev = [i for i in label if assignments[i] == "dev"]

    under = [i for i in dev if label[i] == "underdetermined"]
    rest: dict[str, list[str]] = defaultdict(list)
    for claim_id in dev:
        if label[claim_id] != "underdetermined":
            rest[label[claim_id]].append(claim_id)
    for ids in rest.values():
        rng.shuffle(ids)
    subset20 = sorted(under + _round_robin(rest, SUBSET20_SIZE - len(under)))

    slice10: list[str] = []
    for lab, quota in SLICE10_QUOTA.items():
        pinned = [i for i in dev if label[i] == lab and i == HERALD]
        by_kind: dict[str, list[str]] = defaultdict(list)
        for claim_id in dev:
            if label[claim_id] == lab and claim_id not in pinned:
                by_kind[kind[claim_id]].append(claim_id)
        for ids in by_kind.values():
            rng.shuffle(ids)
        slice10 += pinned + _round_robin(by_kind, quota - len(pinned))
    slice10.sort()

    counts = {
        side: dict(sorted(Counter(label[i] for i in label if assignments[i] == side).items()))
        for side in ("dev", "test")
    }
    return {
        "version": 1,
        "seed": seed,
        "test_share": round(test_share, 4),
        "forced_dev": dict(sorted(forced_dev.items())),
        "assignments": dict(sorted(assignments.items())),
        "subsets": {"subset20": subset20, "slice10": slice10},
        "counts": counts,
    }


def load_split(path: str | Path = SPLIT_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def claims_in(selection: str, split: Mapping[str, Any]) -> list[str]:
    """Claim IDs for ``dev``, ``test``, ``all``, or a named subset."""
    assignments = split["assignments"]
    if selection == "all":
        return sorted(assignments)
    if selection in ("dev", "test"):
        return sorted(i for i, side in assignments.items() if side == selection)
    if selection in split.get("subsets", {}):
        return list(split["subsets"][selection])
    raise KeyError(f"unknown claim selection {selection!r}; have dev, test, all, {sorted(split.get('subsets', {}))}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make, or check, the committed dev/test split.")
    parser.add_argument("--curves", type=Path, default=CURVES_PATH)
    parser.add_argument("--out", type=Path, default=SPLIT_PATH)
    parser.add_argument("--check", action="store_true", help="exit 1 if --out no longer fits the claims, or was edited")
    parser.add_argument("--force", action="store_true", help="overwrite an existing split (only before any model has run on it)")
    args = parser.parse_args(argv)

    raw = args.curves.read_bytes()
    records = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    split = make_split(records)
    split["curves_sha256"] = hashlib.sha256(raw).hexdigest()
    text = json.dumps(split, indent=2, sort_keys=True) + "\n"

    if args.check:
        if not args.out.exists():
            print(f"{args.out} does not exist", file=sys.stderr)
            return 1
        committed = load_split(args.out)
        if committed["curves_sha256"] == split["curves_sha256"]:
            if args.out.read_text(encoding="utf-8") != text:
                print(f"{args.out} differs from a split recomputed from {args.curves}", file=sys.stderr)
                return 1
            print(f"{args.out} matches {args.curves}")
            return 0
        changed = sorted(set(committed["assignments"]) ^ set(split["assignments"]))
        if changed:
            print(f"{args.out} and {args.curves} cover different claims: {changed}", file=sys.stderr)
            return 1
        print(f"{args.out} covers {args.curves}; labels have moved since it was made, the split has not")
        return 0
    if args.out.exists() and not args.force:
        print(f"{args.out} exists, and a split is fixed once made. Use --check, or --force "
              "before any model has run on it.", file=sys.stderr)
        return 1
    args.out.write_text(text, encoding="utf-8")
    print(json.dumps(split["counts"], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
