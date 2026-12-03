"""Ask FactMate: answers a question from live web sources, with checked citations."""
import re
from datetime import date

from ..engine.analyst import GUARD
from ..engine.sources import publication_date, registrable_domain
from ..engine.textmatch import best_passage
from ..errors import ServiceError
from .gemini import STR, arr, obj


def answer(llm, search, question, history=()):
    """`history` is a list of (role, text). Returns answer, caveat, followups and sources."""
    query = question
    if history:
        recent = "\n".join(f"{role}: {text[:900]}" for role, text in history[-6:])
        query = llm.generate(
            f"Rewrite the last question as one standalone web search query, resolving references such as 'it' or 'they' from the conversation.\n\n"
            f"<document>\n{recent}\n</document>\n\nLast question: {question}", obj(query=STR), system=GUARD)["query"].strip() or question
    results = sorted(search.search(query), key=lambda r: -r["score"])[:7]
    if not results:
        raise ServiceError("The web search returned no sources for this question. Try rephrasing it.", "no_results")

    sources = []
    for n, r in enumerate(results, 1):
        published, _ = publication_date(r["url"], r["raw"], r["published"])
        sources.append({"number": n, "title": r["title"][:200], "url": r["url"], "domain": registrable_domain(r["url"]),
                        "published_on": published, "passage": best_passage(r["raw"], r["content"], query)})
    evidence = "\n\n".join(f'<passage source="{s["number"]}" title="{s["title"]}" date="{s["published_on"] or "unknown"}">\n{s["passage"]}\n</passage>' for s in sources)
    context = "\n".join(f"{role}: {text[:900]}" for role, text in history[-6:])
    data = llm.generate(
        f"""Today is {date.today():%d %B %Y}. Answer the question using only the passages. Do not use prior knowledge.

- answer: lead with the direct answer, then the detail that helps. Use short paragraphs, and bullet points ("- ") only for real lists. Use **bold** sparingly. Cite every factual sentence like [1] or [2][3]. If sources disagree, say so and give both positions. If the passages do not answer the question, say that plainly.
- caveat: one short sentence about an important limit of this answer, or an empty string.
- followups: three short, specific questions the reader might ask next.

{"Conversation so far:" if context else ""}
{context}

Question: {question}

{evidence}""",
        obj(answer=STR, caveat=STR, followups=arr(STR)), system=GUARD, temperature=0.2)

    text = re.sub(r"\[(\d+(?:\s*,\s*\d+)+)\]", lambda m: "".join(f"[{n}]" for n in re.findall(r"\d+", m[1])), data["answer"])
    text = re.sub(r"\s*\[(\d+)\]", lambda m: m[0] if 1 <= int(m[1]) <= len(sources) else "", text).strip()
    return {"answer": text, "caveat": data["caveat"].strip(), "followups": [f.strip() for f in data["followups"] if f.strip()][:3], "sources": sources}


def plain_text(markdown):
    """The answer without citations or formatting, ready for the Evidence Engine."""
    return re.sub(r"\*\*|^#+\s*", "", re.sub(r"\s*\[\d+\]", "", markdown), flags=re.M)
