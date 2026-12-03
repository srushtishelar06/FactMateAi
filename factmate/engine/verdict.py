"""Verdict rules and the explainable confidence assessment.

Nothing here calls a language model. Given the same classified evidence, the
result is always the same, and every step is written to a trace the user can read.
"""
from dataclasses import dataclass

from .sources import age_in_years
from .types import FALSE, PARTIAL, TRUE, UNVERIFIABLE

DIRECTNESS = {"direct": 1.0, "partial": 0.6, "indirect": 0.25}
QUALITY = {"strong": 1.1, "fair": 0.9, "weak": 0.5}
MIXED, INSUFFICIENT = "MIXED", "INSUFFICIENT"
DECISIVE = 0.7    # share of total evidence weight one side needs


def plural(n, word="source"):
    return f"{n} independent {word}{'' if n == 1 else 's'}"


@dataclass
class Balance:
    support: float
    against: float
    support_groups: int
    against_groups: int
    direct_support: bool

    @property
    def share(self):
        total = self.support + self.against
        return self.support / total if total else 0.5


def weigh(evidence):
    """Add up each side, counting every independent group once (its best item)."""
    best = {"supports": {}, "contradicts": {}}
    solid = {"supports": set(), "contradicts": set()}
    for item in evidence:
        if item.stance not in best:
            continue
        weight = DIRECTNESS[item.directness] * QUALITY[item.quality]
        best[item.stance][item.group] = max(weight, best[item.stance].get(item.group, 0))
        if item.directness != "indirect":
            solid[item.stance].add(item.group)
    return Balance(sum(best["supports"].values()), sum(best["contradicts"].values()),
                   len(solid["supports"]), len(solid["contradicts"]),
                   any(i.stance == "supports" and i.directness == "direct" for i in evidence))


def rule_verdict(balance):
    """First opinion: the evidence rules. Returns (verdict, reason)."""
    if balance.support_groups + balance.against_groups == 0:
        return INSUFFICIENT, "No source directly addressed this claim."
    if balance.share >= DECISIVE:
        if balance.support_groups < 2:
            return INSUFFICIENT, "Only one independent source supports this, and two are required."
        if not balance.direct_support:
            return PARTIAL, "Sources confirm parts of the claim, but none confirms all of it."
        return TRUE, f"{plural(balance.support_groups)} support this and the evidence clearly leans that way."
    if balance.share <= 1 - DECISIVE:
        if balance.against_groups < 2:
            return INSUFFICIENT, "Only one independent source contradicts this, and two are required."
        return FALSE, f"{plural(balance.against_groups)} contradict this and the evidence clearly leans that way."
    return MIXED, f"Evidence is split: {balance.support_groups} independent for, {balance.against_groups} against."


def combine(rule, judge, conflicts, balance):
    """Combine the rules with the AI reviewer's separate reading of the evidence.

    TRUE or FALSE needs both to agree. When they differ, the more cautious result wins."""
    if rule == INSUFFICIENT:
        return UNVERIFIABLE, "There is not enough independent evidence to decide."
    if judge is None:
        return (UNVERIFIABLE if rule == MIXED else rule), "AI review was unavailable, so the evidence rules decided alone."
    if rule == judge:
        return rule, "The evidence rules and the AI review agree."
    if judge == UNVERIFIABLE:
        return UNVERIFIABLE, "The AI review found the evidence too weak to settle the claim."
    if rule == MIXED:
        if judge == PARTIAL:
            return PARTIAL, "Sources are split because the claim is only partly right."
        leaning = balance.share > 0.5 if judge == TRUE else balance.share < 0.5
        if leaning and all(c.nature == "context" for c in conflicts):
            return judge, "The disagreement between sources is explained by context."
        return UNVERIFIABLE, "Sources genuinely disagree and neither side is strong enough."
    if (rule, judge) == (TRUE, PARTIAL) and not balance.against_groups:
        return TRUE, "No independent source contradicts any part of the claim."
    if (rule, judge) == (TRUE, PARTIAL) and balance.against_groups == 1 and balance.share >= 0.85:
        return TRUE, "Only one source objects, and the rest clearly support the claim."
    if judge == PARTIAL or (rule, judge) == (PARTIAL, TRUE):
        return PARTIAL, "Part of the claim holds, but not all of it."
    return UNVERIFIABLE, "The evidence rules and the AI review disagree, so no verdict is given."


def assess_confidence(claim, balance, rule, judge, today=None):
    """Grade how well the evidence backs the verdict. Each check adds or removes
    points and is shown to the user. This is a checklist, not a probability."""
    factors, points = [], 0

    def note(effect, label, detail):
        nonlocal points
        points += effect
        factors.append({"effect": effect, "label": label, "detail": detail})

    side = {TRUE: ("supports",), FALSE: ("contradicts",)}.get(claim.verdict, ("supports", "contradicts"))
    backing = [e for e in claim.evidence if e.stance in side and e.directness != "indirect"]
    groups = len({e.group for e in backing})
    repeats = len(backing) - groups
    detail = f"{plural(groups)} address{'es' if groups == 1 else ''} this claim."
    if repeats:
        detail += f" {repeats} more repeated the same material and {'was' if repeats == 1 else 'were'} not counted again."
    note(min(3, max(0, groups - 1)), "Independent sources", detail)

    strong = len({e.group for e in backing if e.quality == "strong"})
    note(min(2, strong), "Strength of evidence",
         f"{strong} of them {'is' if strong == 1 else 'are'} strong: on point, with a confirmed quote." if groups else "No direct evidence was found.")

    lean = max(balance.share, 1 - balance.share)
    if not groups:
        note(0, "Agreement", "There was nothing to compare.")
    elif lean >= 0.95:
        note(2, "Agreement", "The independent sources point the same way.")
    elif lean >= DECISIVE:
        note(1, "Agreement", "Most sources agree, with some evidence the other way.")
    else:
        note(0 if claim.verdict == PARTIAL else -1, "Agreement", "Sources are split.")

    if claim.time_sensitive:
        ages = [age_in_years(e.source.published_on, today) for e in backing if e.source.published_on]
        if not ages:
            note(-1, "Freshness", "This can change over time and no source gave a date.")
        elif min(ages) <= 1:
            note(1, "Freshness", "At least one source is less than a year old.")
        elif min(ages) > 3:
            note(-1, "Freshness", "The newest dated source is more than three years old.")
        else:
            note(0, "Freshness", "The newest dated source is one to three years old.")
    genuine = sum(c.nature == "genuine" for c in claim.conflicts)
    if genuine:
        note(-2, "Unresolved conflict", f"{genuine} genuine disagreement{'' if genuine == 1 else 's'} between sources.")
    if judge is not None and rule not in (MIXED, INSUFFICIENT) and rule != judge:
        note(-1, "Second opinion", "The evidence rules and the AI review read the evidence differently.")

    if claim.verdict == UNVERIFIABLE:
        claim.confidence = "none"
    else:
        claim.confidence = "high" if points >= 6 else "moderate" if points >= 4 else "low"
    claim.confidence_factors = factors


def overall_verdict(claims):
    """One verdict for the whole text. Claims that could not be settled do not vote."""
    verdicts = {c.verdict for c in claims} - {UNVERIFIABLE}
    if not verdicts:
        return UNVERIFIABLE
    return verdicts.pop() if len(verdicts) == 1 else PARTIAL


def summarise(claims):
    """A plain summary built from the results themselves, not written by a model."""
    if len(claims) == 1:
        return claims[0].explanation
    count = {v: sum(c.verdict == v for c in claims) for v in (TRUE, FALSE, PARTIAL, UNVERIFIABLE)}
    parts = []
    if count[TRUE]:
        parts.append(f"{count[TRUE]} held up")
    if count[FALSE]:
        parts.append(f"{count[FALSE]} {'is' if count[FALSE] == 1 else 'are'} contradicted by the evidence")
    if count[PARTIAL]:
        parts.append(f"{count[PARTIAL]} {'is' if count[PARTIAL] == 1 else 'are'} only partly right")
    if count[UNVERIFIABLE]:
        parts.append(f"{count[UNVERIFIABLE]} could not be settled")
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"Of {len(claims)} claims checked, {listed}."
