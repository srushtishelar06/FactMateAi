"""Compare the specific values that sources state (dates, figures, names)."""
import re

from .sources import _MONTHS
from .textmatch import tokens

SCALE = {"thousand": 1e3, "k": 1e3, "lakh": 1e5, "lakhs": 1e5, "million": 1e6, "mn": 1e6, "m ": 1e6, "crore": 1e7, "crores": 1e7,
         "billion": 1e9, "bn": 1e9, "trillion": 1e12}
UNITS = {
    "length": {"mm": .001, "cm": .01, "m": 1, "metre": 1, "metres": 1, "meter": 1, "meters": 1, "km": 1000, "kilometre": 1000,
               "kilometres": 1000, "kilometer": 1000, "kilometers": 1000, "ft": .3048, "feet": .3048, "foot": .3048,
               "mile": 1609.34, "miles": 1609.34, "mi": 1609.34, "inches": .0254, "inch": .0254},
    "mass": {"g": .001, "gram": .001, "grams": .001, "kg": 1, "kilogram": 1, "kilograms": 1, "tonne": 1000, "tonnes": 1000,
             "ton": 907.18, "tons": 907.18, "lb": .4536, "lbs": .4536, "pounds": .4536},
    "share": {"%": 1, "percent": 1, "per cent": 1},
}


def parse_calendar(text):
    """(year, month, day) with None for missing parts, or None if this is not a date."""
    year = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b(?!\s*(?:%|[a-z]*(?:met|feet|ft|km|kg|people|mile)))", text.lower())
    if not year or re.search(r"\d[\d,]*\.?\d*\s*(?:million|billion|crore|lakh|%|percent)", text.lower()):
        return None
    month = next((_MONTHS[w[:3]] for w in re.findall(r"[a-z]{3,9}", text.lower()) if w[:3] in _MONTHS), None)
    rest = text[:year.start()] + " " + text[year.end():]
    day = re.search(r"\b([0-3]?\d)(?:st|nd|rd|th)?\b", rest) if month else None
    if not month and re.search(r"\d", rest):
        return None
    return int(year[1]), month, int(day[1]) if day else None


def parse_quantity(text):
    """(value, dimension) in a base unit, or None."""
    match = re.search(QUANTITY, text.lower())
    return _quantity(match)[:2] if match else None


def rounds_to(stated, claim):
    """True if a source's more exact figure rounds to a figure in the claim, as 8,848.86 m rounds to 8,849 m."""
    exact = parse_quantity(stated)
    if not exact or parse_calendar(stated):
        return False
    return any(dimension == exact[1] and 0 < abs(value - exact[0]) <= step / 2
               for value, dimension, step in map(_quantity, re.finditer(QUANTITY, claim.lower())))


QUANTITY = r"(-?\d[\d,]*(?:\.\d+)?)\s*(%|[a-z]+(?:\s+cent)?)?(?:\s+([a-z]+))?"


def _quantity(match):
    """(value, dimension, size of the last digit written)"""
    value = float(match[1].replace(",", ""))
    step = 10.0 ** -len(match[1].partition(".")[2])
    dimension = "count"
    for word in (match[2], match[3]):
        if not word:
            continue
        if word in SCALE:
            value, step = value * SCALE[word], step * SCALE[word]
            continue
        for name, units in UNITS.items():
            if word in units:
                value, step, dimension = value * units[word], step * units[word], name
        break
    return value, dimension, step


def compare(a, b):
    """Return (relation, kind): relation is same | close | different | unknown."""
    if not a or not b:
        return "unknown", "fact"
    da, db = parse_calendar(a), parse_calendar(b)
    if da and db:
        known = [(x, y) for x, y in zip(da, db) if x and y]
        return ("same" if all(x == y for x, y in known) else "different"), "date"
    qa, qb = parse_quantity(a), parse_quantity(b)
    if qa and qb:
        if qa[1] != qb[1]:
            return "unknown", "figure"
        gap = abs(qa[0] - qb[0]) / max(abs(qa[0]), abs(qb[0]), 1e-9)
        return ("same" if gap < 0.001 else "close" if gap <= 0.02 else "different"), "figure"
    ta, tb = set(tokens(a)), set(tokens(b))
    if ta and tb and (ta <= tb or tb <= ta):
        return "same", "fact"
    return ("different" if ta and tb and not ta & tb else "unknown"), "fact"
