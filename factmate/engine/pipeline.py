"""Evidence Intelligence Engine.

decompose -> retrieve -> classify -> detect conflicts -> judge -> explain confidence
"""
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..errors import InputError, ServiceError
from . import analyst, conflicts
from .sources import assess_quality, assign_independence_groups, canonical_url, publication_date, registrable_domain, site_type
from .textmatch import best_passage, find_span, normalise_with_map
from .types import FALSE, PARTIAL, UNVERIFIABLE, EngineResult, EvidenceItem, SourceDoc
from .verdict import INSUFFICIENT, MIXED, assess_confidence, combine, overall_verdict, rule_verdict, summarise, weigh

log = logging.getLogger("factmate.engine")

DEPTHS = {
    "quick": {"claims": 3, "queries": 1, "sources": 6},
    "standard": {"claims": 6, "queries": 2, "sources": 8},
    "deep": {"claims": 10, "queries": 2, "sources": 9},
}
MAX_CHARS = 120_000


class EvidenceEngine:
    def __init__(self, llm, search, depth="standard", on_progress=None):
        self.llm, self.search = llm, search
        self.depth = DEPTHS.get(depth, DEPTHS["standard"])
        self.notify = on_progress or (lambda **_: None)

    def run(self, text, page_starts=None, rewrite=True):
        """Verify `text`. `page_starts` holds the offset where each PDF page begins."""
        started, searches, ai_calls = time.monotonic(), self.search.calls, self.llm.calls
        self.notify(stage="decompose")
        claims, internal = analyst.decompose(self.llm, text[:MAX_CHARS], self.depth["claims"])
        if not claims:
            raise InputError("No checkable factual claims were found. Opinions, advice and instructions cannot be verified.")
        prepared = normalise_with_map(text)
        for claim in claims:
            claim.span = find_span(text, claim.quote, prepared) or find_span(text, claim.text, prepared)
            claim.quote = text[slice(*claim.span)] if claim.span else ""
            if claim.span and page_starts:
                claim.page = sum(start <= claim.span[0] for start in page_starts)

        self.notify(stage="retrieve", claims=[c.text for c in claims], searched=0, classified=0)
        sources = self._gather(claims)
        self.notify(stage="judge")
        self._judge(claims)

        corrected = ""
        if rewrite and len(text) <= 12_000 and len(claims) > 1:
            self.notify(stage="correct")
            try:
                corrected = analyst.rewrite(self.llm, text, claims)
            except ServiceError as exc:
                log.warning("Rewrite skipped: %s", exc.code)

        return EngineResult(
            claims=claims, sources=sources, verdict=overall_verdict(claims), summary=summarise(claims),
            corrected_text=corrected, internal_conflicts=internal,
            stats={"searches": self.search.calls - searches, "ai_calls": self.llm.calls - ai_calls, "sources": len(sources),
                   "seconds": round(time.monotonic() - started), "model": self.llm.last_model, "truncated": len(text) > MAX_CHARS})

    # --- evidence ------------------------------------------------------------
    def _gather(self, claims):
        """Search and read for every claim at once. A claim's sources are read as soon as its searches finish."""
        registry, lock = {}, threading.Lock()
        search_errors, reading_errors, searched, read = [], [], [], []
        searchers = ThreadPoolExecutor(8)

        def find(query):
            try:
                return self.search.search(query)
            except ServiceError as exc:
                return exc

        def work(claim):
            found = {}
            for result in searchers.map(find, claim.queries[:self.depth["queries"]]):
                if isinstance(result, ServiceError):
                    search_errors.append(result)
                    claim.problem = result.message
                    continue
                for r in result:
                    key = canonical_url(r["url"])
                    if key not in found or r["score"] > found[key]["score"]:
                        found[key] = r
            if found:
                claim.problem = ""
            best = sorted(found.items(), key=lambda kv: -kv[1]["score"])[:self.depth["sources"]]
            with lock:
                for key, r in best:
                    if key not in registry:
                        domain = registrable_domain(r["url"])
                        published, basis = publication_date(r["url"], r["raw"], r["published"])
                        registry[key] = SourceDoc(r["url"], r["title"], domain, site_type(domain), r["raw"] or r["content"],
                                                  published, basis, len(registry) + 1)
                    claim.evidence.append(EvidenceItem(registry[key], best_passage(r["raw"], r["content"], claim.text), r["score"]))
                searched.append(claim)
                self.notify(stage="classify" if len(searched) == len(claims) else "retrieve", searched=len(searched), sources=len(registry))
            assign_independence_groups(claim.evidence)
            if claim.evidence:
                try:
                    analyst.classify(self.llm, claim)
                except ServiceError as exc:
                    claim.problem = exc.message
                    reading_errors.append(exc)
            with lock:
                read.append(claim)
                self.notify(classified=len(read))

        with searchers, ThreadPoolExecutor(5) as pool:
            list(pool.map(work, claims))
        if search_errors and not registry:
            raise search_errors[0]
        if reading_errors and len(reading_errors) == sum(bool(c.evidence) for c in claims):
            raise reading_errors[0]

        # Number the sources in the order the claims use them.
        ordered = list(dict.fromkeys(id(e.source) for c in claims for e in c.evidence))
        sources = sorted(registry.values(), key=lambda s: ordered.index(id(s)))
        for number, source in enumerate(sources, 1):
            source.number = number
        for claim in claims:
            for item in claim.evidence:
                assess_quality(item, claim, claim.evidence)
            claim.conflicts = conflicts.detect(claim)
        return sources

    # --- verdicts -----------------------------------------------------------
    def _judge(self, claims):
        ready = [c for c in claims if any(e.stance != "inconclusive" for e in c.evidence)]
        opinions = {}
        for i in range(0, len(ready), 5):
            batch = ready[i:i + 5]
            try:
                for index, opinion in analyst.judge(self.llm, batch).items():
                    opinions[id(batch[index])] = opinion
            except ServiceError as exc:
                log.warning("AI review unavailable: %s", exc.code)

        for claim in claims:
            opinion = opinions.get(id(claim))
            judged = opinion["verdict"] if opinion else None
            balance = weigh(claim.evidence)
            rule, rule_reason = rule_verdict(balance)
            claim.verdict, reason = combine(rule, judged, claim.conflicts, balance)
            claim.decision_trace = [
                {"step": "Evidence rules", "result": {MIXED: "SPLIT", INSUFFICIENT: "NOT ENOUGH"}.get(rule, rule), "detail": rule_reason},
                {"step": "AI review", "result": judged or "NOT RUN",
                 "detail": "Read the same evidence without seeing the rule result." if judged else "There was no evidence to review, or the AI service was unavailable."},
                {"step": "Final verdict", "result": claim.verdict, "detail": reason},
            ]
            assess_confidence(claim, balance, rule, judged)
            self._explain(claim, opinion, rule_reason, reason)

    @staticmethod
    def _explain(claim, opinion, rule_reason, reason):
        known = {e.source.number for e in claim.evidence}

        def clean(text):
            """Write [S1, S2] as [S1] [S2] and remove citations to sources that were never retrieved."""
            text = re.sub(r"\[(S\d+(?:\s*[,;]\s*S\d+)+)\]", lambda m: " ".join(f"[{s}]" for s in re.findall(r"S\d+", m[1])), text or "")
            return re.sub(r"\s*\[S(\d+)\]", lambda m: m[0] if int(m[1]) in known else "", text).strip()

        if claim.problem:
            claim.explanation = f"This claim could not be fully checked. {claim.problem}"
        elif not claim.evidence:
            claim.explanation = "The web search returned no sources for this claim."
        elif not opinion:
            claim.explanation = rule_reason
        elif opinion["verdict"] == claim.verdict:
            claim.explanation = clean(opinion["explanation"])
        else:
            lead = rule_reason if claim.verdict == UNVERIFIABLE and "agree" not in reason else reason
            claim.explanation = f"{lead} {clean(opinion['explanation'])}"
        if opinion:
            claim.uncertainty = clean(opinion["uncertainty"])
            if claim.verdict in (FALSE, PARTIAL):
                claim.correction = re.sub(r"\s*\[S\d+\]", "", opinion["correction"]).strip()
