"""The deterministic parts of the Evidence Intelligence Engine."""
from datetime import date

import pytest

from factmate.engine import conflicts
from factmate.engine.sources import assign_independence_groups, assess_quality, publication_date, registrable_domain, site_type
from factmate.engine.textmatch import best_passage, find_span
from factmate.engine.types import ClaimResult, EvidenceItem, SourceDoc
from factmate.engine.values import compare, rounds_to
from factmate.engine.verdict import assess_confidence, combine, overall_verdict, rule_verdict, weigh

NEWS = "The agency said on Monday that the new bridge will open to traffic next spring after four years of work and two long delays caused by floods. "


def item(domain, stance="supports", directness="direct", group=1, value="", quality="strong", raw="", published=None):
    source = SourceDoc(f"https://{domain}/a", domain, domain, site_type(domain), raw or domain, published, "stated on page")
    return EvidenceItem(source, raw, .9, group, stance, directness, "a quote", True, stated_value=value, quality=quality)


# --- matching quotes back to the text ---
def test_quote_is_found_despite_spacing_and_quote_marks():
    text = "He said:  “It’s\n 330 metres” tall."
    start, end = find_span(text, "it's 330 metres")
    assert text[start:end] == "It’s\n 330 metres"


def test_quote_with_ellipsis_spans_the_gap():
    text = "The tower, which is popular, was built in 1889 by engineers."
    assert text[slice(*find_span(text, "The tower ... built in 1889"))] == "The tower, which is popular, was built in 1889"


def test_invented_quote_is_not_found():
    assert find_span("The tower is tall.", "The tower is the tallest in the world") is None


def test_passage_selection_finds_the_relevant_part_of_a_long_page():
    page = "Welcome to our travel site with many pages. " * 60 + "The summit of Kangchenjunga stands at 8,586 metres above sea level. " + "Subscribe to our newsletter for more. " * 60
    assert "8,586" in best_passage(page, "", "Kangchenjunga is 8,586 metres tall")


# --- sources ---
@pytest.mark.parametrize("url,domain", [("https://www.bbc.co.uk/news/1", "bbc.co.uk"), ("https://en.wikipedia.org/wiki/X", "wikipedia.org"), ("https://pib.gov.in/x", "pib.gov.in")])
def test_registrable_domain(url, domain):
    assert registrable_domain(url) == domain


def test_publication_date_uses_only_labelled_dates():
    today = date(2026, 12, 1)
    assert publication_date("https://a.com/x", "Last updated: March 4, 2025. Text", today=today) == ("2025-03-04", "stated on page")
    assert publication_date("https://a.com/2023/07/14/story", "Text", today=today) == ("2023-07-14", "page address")
    assert publication_date("https://a.com/x", "Apollo 11 landed on July 20, 1999.", today=today) == (None, None)


def test_reprinted_story_counts_as_one_source():
    items = [item("paper-a.com", raw=NEWS * 2), item("paper-b.com", raw="Breaking. " + NEWS), item("other.org", raw="A completely different report about the bridge opening, written by our own staff after visiting the site.")]
    assign_independence_groups(items)
    assert items[0].group == items[1].group != items[2].group


def test_two_pages_from_one_site_count_once():
    items = [item("a.com", raw="one"), item("a.com", raw="two"), item("b.com", raw="three")]
    assign_independence_groups(items)
    assert len({i.group for i in items}) == 2


def test_no_domain_gets_a_trust_bonus():
    claim, grades = ClaimResult("x"), []
    for domain in ("nasa.gov", "mit.edu", "smallblog.net"):
        e = item(domain)
        assess_quality(e, claim, [e])
        grades.append(sum(f["effect"] for f in e.quality_factors))
    assert len(set(grades)) == 1


def test_open_platforms_are_rated_lower():
    e, f = item("reddit.com"), item("news.com")
    for x in (e, f):
        assess_quality(x, ClaimResult("x"), [x])
    assert sum(k["effect"] for k in e.quality_factors) < sum(k["effect"] for k in f.quality_factors)


# --- comparing stated values ---
@pytest.mark.parametrize("a,b,relation,kind", [
    ("330 metres", "1,083 feet", "same", "figure"), ("324 m", "330 m", "close", "figure"), ("1.2 billion", "1,476,625,576", "different", "figure"),
    ("1889", "1899", "different", "date"), ("March 31, 1889", "1889", "same", "date"), ("29 May 1953", "May 1953", "same", "date"),
    ("Canberra", "Canberra, ACT", "same", "fact"), ("Canberra", "Sydney", "different", "fact"), ("14 lakh", "1.4 million", "same", "figure"), ("", "1889", "unknown", "fact")])
def test_compare_values(a, b, relation, kind):
    assert compare(a, b) == (relation, kind)


@pytest.mark.parametrize("stated,claim,expected", [
    ("8,848.86 m", "Mount Everest is 8,849 metres tall.", True), ("1,428,627,663", "India has 1.4 billion people.", True),
    ("8,848 m", "Mount Everest is 8,849 metres tall.", False), ("1.4 billion", "India has 1.2 billion people.", False),
    ("1953", "Everest was first climbed in 1953.", False), ("330 feet", "The tower is 330 metres tall.", False)])
def test_exact_figures_that_round_to_the_claim(stated, claim, expected):
    assert rounds_to(stated, claim) is expected


# --- conflicts ---
def claim_with(*evidence, kind="statistic"):
    return ClaimResult("x", claim_type=kind, evidence=list(evidence))


def test_opposing_sources_are_reported_as_a_conflict():
    pairs = conflicts.detect(claim_with(item("a.com", value="330 m", group=1), item("b.com", "contradicts", value="300 m", group=2)))
    assert len(pairs) == 1 and pairs[0].kind == "figure" and pairs[0].nature == "unresolved"


def test_reprints_and_agreeing_sources_do_not_conflict():
    assert not conflicts.detect(claim_with(item("a.com", value="330 m", group=1), item("b.com", "contradicts", value="300 m", group=1)))
    assert not conflicts.detect(claim_with(item("a.com", "contradicts", value="1889", group=1), item("b.com", "contradicts", value="1887", group=2), kind="date"))


# --- verdict rules ---
def decide(*evidence):
    return rule_verdict(weigh(evidence))[0]


def test_two_source_rule():
    assert decide(item("a.com")) == "INSUFFICIENT"
    assert decide(item("a.com", group=1), item("b.com", group=1)) == "INSUFFICIENT"   # the same material twice
    assert decide(item("a.com", group=1), item("b.com", group=2)) == "TRUE"
    assert decide(item("a.com", "contradicts", group=1), item("b.com", "contradicts", group=2)) == "FALSE"


def test_split_and_partial_evidence():
    assert decide(item("a.com", group=1), item("b.com", "contradicts", group=2)) == "MIXED"
    assert decide(item("a.com", directness="partial", group=1), item("b.com", directness="partial", group=2)) == "PARTIALLY TRUE"
    assert decide(item("a.com", "inconclusive")) == "INSUFFICIENT"


def test_rules_and_ai_review_must_agree():
    strong = weigh([item("a.com", group=1), item("b.com", group=2)])
    assert combine("TRUE", "TRUE", [], strong)[0] == "TRUE"
    assert combine("TRUE", "FALSE", [], strong)[0] == "UNVERIFIABLE"
    assert combine("TRUE", "UNVERIFIABLE", [], strong)[0] == "UNVERIFIABLE"
    assert combine("INSUFFICIENT", "TRUE", [], strong)[0] == "UNVERIFIABLE"   # the model cannot override missing evidence
    assert combine("TRUE", "PARTIALLY TRUE", [], strong)[0] == "TRUE"          # nothing contradicts any part
    one_objection = weigh([item(f"{i}.com", group=i) for i in range(4)] + [item("z.com", "contradicts", "partial", group=9)])
    assert combine("TRUE", "PARTIALLY TRUE", [], one_objection)[0] == "TRUE"
    assert combine("FALSE", "PARTIALLY TRUE", [], strong)[0] == "PARTIALLY TRUE"
    assert combine("FALSE", None, [], strong)[0] == "FALSE"


def test_confidence_lists_its_reasons_and_never_gives_a_percentage():
    claim = claim_with(*(item(f"s{i}.com", group=i) for i in range(4)))
    claim.verdict = "TRUE"
    assess_confidence(claim, weigh(claim.evidence), "TRUE", "TRUE")
    assert claim.confidence == "high"
    assert {"Independent sources", "Strength of evidence", "Agreement"} <= {f["label"] for f in claim.confidence_factors}
    assert "%" not in str(claim.confidence_factors)


def test_old_sources_lower_confidence_only_when_the_fact_can_change():
    def score(sensitive):
        claim = claim_with(*(item(f"s{i}.com", group=i, published="2015-01-01") for i in range(2)))
        claim.verdict, claim.time_sensitive = "TRUE", sensitive
        assess_confidence(claim, weigh(claim.evidence), "TRUE", "TRUE", today=date(2026, 1, 1))
        return sum(f["effect"] for f in claim.confidence_factors)
    assert score(True) < score(False)


def test_overall_verdict():
    def of(*verdicts):
        return overall_verdict([ClaimResult("x", verdict=v) for v in verdicts])
    assert of("TRUE", "TRUE", "UNVERIFIABLE") == "TRUE"
    assert of("TRUE", "FALSE") == "PARTIALLY TRUE"
    assert of("UNVERIFIABLE") == "UNVERIFIABLE"
