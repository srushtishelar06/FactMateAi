"""Source intelligence: who published it, when, and is it really independent?"""
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from .textmatch import tokens

SECOND_LEVEL = {"co", "com", "org", "net", "gov", "gob", "gouv", "ac", "edu", "nic", "res", "or", "ne", "go", "mil"}
USER_GENERATED = {"reddit.com", "quora.com", "facebook.com", "x.com", "twitter.com", "instagram.com", "tiktok.com", "youtube.com",
                  "medium.com", "tumblr.com", "pinterest.com", "linkedin.com", "stackexchange.com", "answers.com", "brainly.com",
                  "brainly.in", "slideshare.net", "scribd.com", "blogspot.com", "wordpress.com", "fandom.com", "threads.net",
                  "substack.com", "coursehero.com", "quizlet.com", "wikihow.com"}


def registrable_domain(url):
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    parts = host.split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def canonical_url(url):
    parts = urlsplit(url)
    return (parts.hostname or "").removeprefix("www.").removeprefix("m.") + parts.path.rstrip("/").lower()


def site_type(domain):
    """A description of the kind of site, shown for context. Only user-generated
    sites affect the assessment; no domain is ever given extra trust."""
    if domain in USER_GENERATED:
        return "user-generated"
    if domain in ("wikipedia.org", "wikimedia.org", "wikidata.org", "wikivoyage.org"):
        return "wiki"
    if re.search(r"(^|\.)(gov|mil|gob|gouv|nic)(\.[a-z]{2})?$", domain) or domain.endswith(".int"):
        return "government"
    if re.search(r"(^|\.)(edu|ac)(\.[a-z]{2})?$", domain):
        return "academic"
    return "website"


# --- publication dates ------------------------------------------------------
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_DATE = (r"(\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Z][a-z]{2,8}\.?,?\s+\d{4}|[A-Z][a-z]{2,8}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})")
_LABELLED = re.compile(r"(?:published|updated|posted|last\s+modified|last\s+reviewed|last\s+edited|reviewed)(?:\s+(?:on|at|date))?\s*[:\-–|]?\s*" + _DATE, re.I)

_AS_OF = re.compile(r"as\s+of\s+(?:[A-Za-z]+day,?\s+)?" + _DATE, re.I)


def parse_date(text):
    text = text.strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    numbers = re.findall(r"\d+", text)
    month = next((_MONTHS[w[:3].lower()] for w in re.findall(r"[A-Za-z]{3,}", text) if w[:3].lower() in _MONTHS), None)
    if month and len(numbers) >= 2:
        try:
            return date(int(numbers[-1]), month, int(numbers[0]))
        except ValueError:
            return None
    return None


def publication_date(url, raw, reported=None, today=None):
    """Return (ISO date, where it came from), or (None, None). Only dates that are
    clearly labelled as publication or update dates are used."""
    today = today or date.today()

    def ok(d):
        return d and date(1995, 1, 1) <= d <= today

    if reported:
        found = parse_date(reported)
        if not found:
            try:
                found = parsedate_to_datetime(reported).date()
            except (TypeError, ValueError):
                found = None
        if ok(found):
            return found.isoformat(), "search provider"
    match = _LABELLED.search(raw[:6000]) or _LABELLED.search(raw[-3000:])
    if match and ok(found := parse_date(match.group(1))):
        return found.isoformat(), "stated on page"
    match = _AS_OF.search(raw[:2000])
    if match and ok(found := parse_date(match.group(1))):
        return found.isoformat(), "data as of"
    match = re.search(r"/((?:19|20)\d{2})[/-](0?[1-9]|1[0-2])(?:[/-](0?[1-9]|[12]\d|3[01]))?(?:[/-]|$)", urlsplit(url).path)
    if match:
        found = date(int(match[1]), int(match[2]), min(int(match[3] or 1), 28))
        if ok(found):
            return found.isoformat(), "page address"
    return None, None


# --- independence -----------------------------------------------------------
def shingles(text, size=7, cap=3000):
    words = tokens(text)[:cap]
    return {hash(tuple(words[i:i + size])) for i in range(len(words) - size + 1)}


def overlap(a, b):
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def assign_independence_groups(items, threshold=0.3):
    """Give evidence that repeats the same material the same group number.

    Two pages share a group when they come from the same site, or when a large
    part of one page's text also appears in the other (reprints, syndication)."""
    parent = list(range(len(items)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prints = [shingles(i.source.raw or i.passage) for i in items]
    for i in range(len(items)):
        for j in range(i):
            same_site = items[i].source.domain == items[j].source.domain
            if same_site or (min(len(prints[i]), len(prints[j])) >= 12 and overlap(prints[i], prints[j]) >= threshold):
                parent[root(i)] = root(j)
    numbers = {}
    for i, item in enumerate(items):
        item.group = numbers.setdefault(root(i), len(numbers) + 1)


# --- quality ----------------------------------------------------------------
def age_in_years(iso, today=None):
    return ((today or date.today()) - datetime.strptime(iso, "%Y-%m-%d").date()).days / 365.25


def assess_quality(item, claim, peers, today=None):
    """Grade one piece of evidence and record every reason for the grade."""
    factors, points = [], 0

    def note(effect, label, detail):
        nonlocal points
        points += effect
        factors.append({"effect": effect, "label": label, "detail": detail})

    if item.directness == "direct":
        note(2, "Directly on point", "States a position on the whole claim.")
    elif item.directness == "partial":
        note(1, "Partly on point", "Covers only part of the claim, or adds a condition.")
    else:
        note(0, "Indirect", "On the topic, but the claim has to be inferred.")
    if item.quote_verified:
        note(1, "Quote confirmed", "The quoted words were found in the page text.")
    else:
        note(-1, "No confirmed quote", "No exact wording could be matched to the page.")

    if item.source.published_on:
        age = age_in_years(item.source.published_on, today)
        if claim.time_sensitive and age > 3:
            note(-1, "May be outdated", f"Dated {item.source.published_on}, and this claim can change over time.")
        elif claim.time_sensitive and age <= 1:
            note(1, "Recent", f"Dated {item.source.published_on}.")
        else:
            note(0, "Dated", f"Dated {item.source.published_on} ({item.source.date_basis}).")
    else:
        note(0, "No date found", "Freshness could not be checked.")

    if item.source.site_type == "user-generated":
        note(-1, "Open platform", "Anyone can post here, so it needs support from elsewhere.")
    elif item.source.site_type == "wiki":
        note(0, "Community edited", "Check the references listed on the page.")

    others = {p.group for p in peers if p.group != item.group and p.stance == item.stance}
    if item.stance in ("supports", "contradicts"):
        note(0, "Agreement", f"{len(others)} other independent source{'' if len(others) == 1 else 's'} point{'s' if len(others) == 1 else ''} the same way.")
    item.quality = "strong" if points >= 3 else "fair" if points >= 1 else "weak"
    item.quality_factors = factors
