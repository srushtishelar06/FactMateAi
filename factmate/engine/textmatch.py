"""Deterministic text matching: find quotes, pick relevant passages."""
import math
import re

_SWAP = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                       "\u2212": "-", "\u00a0": " ", "\u202f": " ", "\u00ad": " "})
STOPWORDS = set("a an and are as at be been by for from had has have in into is it its of on or that the their there these "
                "this to was were which who will with than then over under about also not no only but he she they we you".split())


def normalise_with_map(text):
    """Lower-case, straighten quotes and collapse whitespace, keeping a map back
    to the original character positions."""
    out, index = [], []
    for i, ch in enumerate(text.translate(_SWAP)):
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                index.append(i)
        else:
            out.append(ch.lower() if len(ch.lower()) == 1 else ch)
            index.append(i)
    return "".join(out), index


def find_span(text, quote, _prepared=None):
    """Locate `quote` in `text`. Returns (start, end) in the original text or None.
    An ellipsis in the quote matches any gap of up to 300 characters."""
    norm, index = _prepared or normalise_with_map(text)
    parts = [normalise_with_map(p)[0].strip(" .,;:\"'") for p in re.split(r"\.{3,}|…|\[\.\.\.\]", quote or "")]
    parts = [p for p in parts if len(p) > 1]
    if not parts:
        return None
    start = norm.find(parts[0])
    if start < 0:
        return None
    end = start + len(parts[0])
    for part in parts[1:]:
        nxt = norm.find(part, end, end + 300 + len(part))
        if nxt < 0:
            return None
        end = nxt + len(part)
    return index[start], index[end - 1] + 1


def tokens(text):
    return [t for t in re.findall(r"[^\W_]+(?:[.,]\d+)*", text.lower()) if t not in STOPWORDS]


def best_passage(raw, snippet, claim, limit=1300):
    """Combine the search snippet with the most relevant parts of the full page.

    Windows of the page are ranked by how many claim words they contain, with rare
    words counting for more, so a name or figure outweighs a common term."""
    snippet = " ".join(snippet.split())[:limit // 2 if raw else limit]
    sentences = [" ".join(s.split()) for s in re.split(r"(?<=[.!?])\s+|\n+", raw)]
    sentences = [s for s in sentences if len(s) > 25]
    windows = [" ".join(sentences[i:i + 3])[:600] for i in range(0, len(sentences), 2)]
    wanted = set(tokens(claim))
    if not windows or not wanted:
        return snippet or " ".join(raw.split())[:limit]
    bags = [set(tokens(w)) for w in windows]
    rarity = {t: math.log(1 + len(bags) / (1 + sum(t in b for b in bags))) for t in wanted}
    ranked = sorted(range(len(windows)), key=lambda i: -sum(rarity[t] for t in wanted & bags[i]))
    chosen = snippet
    for i in ranked[:3]:
        if not wanted & bags[i] or windows[i][:80] in chosen:
            continue
        if len(chosen) + len(windows[i]) > limit:
            break
        chosen += (" … " if chosen else "") + windows[i]
    return chosen
