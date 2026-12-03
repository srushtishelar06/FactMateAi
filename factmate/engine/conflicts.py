"""Contradiction detection: find where sources disagree with each other."""
from .types import ConflictPair
from .values import compare
from .verdict import DIRECTNESS, QUALITY


def detect(claim, limit=3):
    """Return the strongest conflicting pairs. Each source appears in at most one pair.

    A conflict is either one source supporting what another contradicts, or two
    sources stating clearly different dates or figures. Sources in the same
    independence group repeat each other, so they are never paired."""
    items = sorted((e for e in claim.evidence if e.stance in ("supports", "contradicts") and e.directness != "indirect"),
                   key=lambda e: -DIRECTNESS[e.directness] * QUALITY[e.quality])
    pairs, seen = [], set()
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a.group == b.group:
                continue
            relation, kind = compare(a.stated_value, b.stated_value)
            opposed = a.stance != b.stance
            # Two supporters can still give different figures, which only matters when the claim is about a figure.
            differs = relation == "different" and a.stance == "supports" and claim.claim_type in ("date", "statistic")
            if relation == "same" or not (opposed or differs) or {id(a), id(b)} & seen:
                continue
            seen |= {id(a), id(b)}
            pairs.append(ConflictPair(a, b, kind if relation in ("different", "close") else "fact"))
    return pairs[:limit]
