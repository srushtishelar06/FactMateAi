"""Runs verifications in the background and stores the results."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import update

from ..engine.pipeline import EvidenceEngine
from ..engine.types import EngineResult
from ..errors import InputError, ServiceError
from ..extensions import db
from ..models import Claim, Conflict, Evidence, Source, UploadedFile, Verification, utcnow
from .documents import extract_pages, transcribe_scans

log = logging.getLogger("factmate.runner")
STALE_AFTER = timedelta(minutes=6)
INTERRUPTED = "This check was interrupted before it finished. Run it again to continue."


class Runner:
    def __init__(self, app, llm, search):
        self.app, self.llm, self.search = app, llm, search
        self.pool = ThreadPoolExecutor(app.config["WORKER_THREADS"], thread_name_prefix="verify")

    def submit(self, verification_id):
        if self.app.config["JOBS_INLINE"]:
            self._work(verification_id)
        else:
            self.pool.submit(self._work, verification_id)

    def _work(self, vid):
        with self.app.app_context():
            try:
                self._run(vid)
            except (InputError, ServiceError) as exc:
                self._fail(vid, str(exc))
            except Exception:
                log.exception("Verification %s failed", vid)
                self._fail(vid, "Something went wrong while checking this. Please run it again.")

    @staticmethod
    def _fail(vid, message):
        db.session.rollback()
        db.session.execute(update(Verification).where(Verification.id == vid).values(status="failed", error=message, updated_at=utcnow()))
        db.session.commit()

    def _run(self, vid):
        report = db.session.get(Verification, vid)
        if not report:
            return
        report.status = "running"
        db.session.commit()

        # Progress arrives from several threads, so it is written with its own connection.
        state, lock, engine = {}, threading.Lock(), db.engine

        def progress(**change):
            with lock:
                state.update(change)
                with engine.begin() as con:
                    con.execute(update(Verification).where(Verification.id == vid).values(progress=dict(state), updated_at=utcnow()))

        llm, search = self.llm.fork(), self.search.fork()
        starts = None
        if report.kind == "pdf":
            progress(stage="read")
            pages = self._document_text(report, llm)
            report.input_text, starts = join_pages(pages)
            db.session.commit()
        text, depth = report.input_text, report.depth
        db.session.rollback()   # hold no transaction open during the long API work

        result = EvidenceEngine(llm, search, depth, progress).run(text, starts, rewrite=report.kind != "pdf")
        report = db.session.get(Verification, vid, populate_existing=True)
        if report:              # it may have been deleted while running
            save_result(report, result)

    def _document_text(self, report, llm):
        data = report.upload.data
        pages = extract_pages(data, self.app.config["MAX_PDF_PAGES"])
        if len("".join(pages)) < 40:
            pages = transcribe_scans(data, llm)
            report.upload.used_ocr = True
        if len("".join(pages)) < 40:
            raise InputError("No readable text was found in this PDF.")
        return pages


def join_pages(pages):
    text, starts = "", []
    for page in pages:
        starts.append(len(text))
        text += page + "\n\n"
    return text.rstrip(), starts


def save_result(report, result: EngineResult):
    sources = {}
    for s in result.sources:
        sources[s.number] = Source(verification=report, number=s.number, url=s.url, domain=s.domain, title=s.title[:400],
                                   published_on=s.published_on, date_basis=s.date_basis, site_type=s.site_type)
    db.session.add_all(sources.values())
    for position, c in enumerate(result.claims, 1):
        claim = Claim(
            verification=report, position=position, text=c.text, quote=c.quote, page=c.page,
            span_start=c.span[0] if c.span else None, span_end=c.span[1] if c.span else None,
            claim_type=c.claim_type, time_sensitive=c.time_sensitive, entities=c.entities, queries=c.queries, verdict=c.verdict,
            explanation=c.explanation, correction=c.correction, uncertainty=c.uncertainty, confidence=c.confidence,
            confidence_factors=c.confidence_factors, decision_trace=c.decision_trace)
        rows = {}
        for e in c.evidence:
            rows[id(e)] = Evidence(
                claim=claim, source=sources[e.source.number], stance=e.stance, directness=e.directness, passage=e.passage, quote=e.quote,
                quote_verified=e.quote_verified, reason=e.reason, stated_value=e.stated_value, context=e.context,
                independence_group=e.group, quality=e.quality, quality_factors=e.quality_factors)
        db.session.add(claim)
        db.session.add_all(rows.values())
        db.session.add_all(Conflict(claim=claim, evidence_a=rows[id(x.a)], evidence_b=rows[id(x.b)], kind=x.kind, nature=x.nature,
                                    explanation=x.explanation) for x in c.conflicts)
    report.verdict, report.summary = result.verdict, result.summary
    report.corrected_text, report.internal_conflicts, report.stats = result.corrected_text, result.internal_conflicts, result.stats
    report.status, report.error, report.completed_at = "done", None, utcnow()
    db.session.commit()


def expire_stale(query):
    """A run that stopped reporting (server restart, crash) is marked as failed."""
    stale = query.filter(Verification.status.in_(("queued", "running")), Verification.updated_at < utcnow() - STALE_AFTER)
    if stale.update({"status": "failed", "error": INTERRUPTED}, synchronize_session=False):
        db.session.commit()


def create_verification(user, kind, title, text="", origin=None, depth=None, upload=None):
    report = Verification(user_id=user.id, kind=kind, title=" ".join(title.split())[:200] or "Untitled check", input_text=text,
                          origin=(origin or "")[:200] or None, depth=depth or user.default_depth)
    if upload:
        report.upload = UploadedFile(filename=upload[0][:200], data=upload[1], page_count=upload[2])
    db.session.add(report)
    db.session.commit()
    return report
