"""Server-rendered pages. Every query is limited to the signed-in user."""
from datetime import timedelta
from io import BytesIO

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, or_

from ..engine.types import VERDICTS
from ..extensions import db
from ..models import Claim, Conflict, Conversation, Message, Source, Verification, utcnow
from ..services.documents import annotate_pdf, render_page
from ..services.present import report_data, report_markdown
from ..services.report_pdf import conversation_pdf, verification_pdf
from ..services.runner import expire_stale

bp = Blueprint("pages", __name__)
PER_PAGE = 12


@bp.app_context_processor
def shared():
    return {"VERDICTS": VERDICTS}


def my_reports():
    return Verification.query.filter_by(user_id=current_user.id)


def my_report(vid):
    """404 for someone else's report, so its existence is not revealed."""
    return my_reports().filter_by(id=vid).first() or abort(404)


def my_conversation(cid):
    return Conversation.query.filter_by(id=cid, user_id=current_user.id).first() or abort(404)


def claim_counts(reports):
    """{report id: {verdict: count}} in one query."""
    ids, out = [r.id for r in reports], {}
    for vid, verdict, n in db.session.query(Claim.verification_id, Claim.verdict, func.count()).filter(Claim.verification_id.in_(ids)).group_by(Claim.verification_id, Claim.verdict):
        out.setdefault(vid, {})[verdict] = n
    return out


@bp.get("/")
@login_required
def home():
    return redirect(url_for("pages.dashboard"))


@bp.get("/dashboard")
@login_required
def dashboard():
    expire_stale(my_reports())
    uid = current_user.id
    by_verdict = dict(db.session.query(Claim.verdict, func.count()).join(Verification).filter(Verification.user_id == uid).group_by(Claim.verdict).all())
    since = utcnow() - timedelta(days=15)
    recent = my_reports().order_by(Verification.created_at.desc()).limit(6).all()
    return render_template(
        "dashboard.html", recent=recent, counts=claim_counts(recent),
        totals={v: by_verdict.get(v, 0) for v in VERDICTS},
        checks=my_reports().filter_by(status="done").count(),
        usage={
            "sources": db.session.query(func.count(Source.id)).join(Verification).filter(Verification.user_id == uid).scalar(),
            "searches": sum((s or {}).get("searches", 0) for (s,) in db.session.query(Verification.stats).filter_by(user_id=uid)),
            "conflicts": db.session.query(func.count(Conflict.id)).join(Claim, Conflict.claim_id == Claim.id).join(Verification).filter(Verification.user_id == uid).scalar(),
            "questions": db.session.query(func.count(Message.id)).join(Conversation).filter(Conversation.user_id == uid, Message.role == "user").scalar(),
        },
        activity=[r.created_at.strftime("%Y-%m-%dT%H:%M:%SZ") for r in my_reports().filter(Verification.created_at >= since, Verification.status == "done")])


@bp.get("/ask")
@bp.get("/ask/<cid>")
@login_required
def ask(cid=None):
    history = Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).limit(40).all()
    chat = my_conversation(cid) if cid else None
    messages = [{"id": m.id, "role": m.role, "answer": m.content, "caveat": m.caveat, "followups": m.followups, "sources": m.sources,
                 "report": {"id": m.verification_id, "url": url_for("pages.report", vid=m.verification_id)} if m.verification_id else None}
                for m in (chat.messages if chat else [])]
    return render_template("ask.html", history=history, chat=chat, chat_messages=messages, prefill=request.args.get("q", "")[:500])


@bp.get("/ask/<cid>/pdf")
@login_required
def ask_pdf(cid):
    chat = my_conversation(cid)
    return send_file(BytesIO(conversation_pdf(chat)), as_attachment=True, download_name="FactMate_Research.pdf", mimetype="application/pdf")


@bp.get("/check")
@login_required
def check():
    recent = my_reports().filter(Verification.kind != "pdf").order_by(Verification.created_at.desc()).limit(5).all()
    return render_template("check.html", recent=recent, counts=claim_counts(recent))


@bp.get("/pdf")
@login_required
def pdf():
    recent = my_reports().filter_by(kind="pdf").order_by(Verification.created_at.desc()).limit(5).all()
    return render_template("pdf.html", recent=recent, counts=claim_counts(recent), max_pages=current_app.config["MAX_PDF_PAGES"])


@bp.get("/reports")
@login_required
def reports():
    expire_stale(my_reports())
    f = {k: request.args.get(k, "").strip() for k in ("q", "verdict", "kind", "period", "sort")}
    query = my_reports()
    if f["q"]:
        like = "%" + f["q"][:100].replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        query = query.filter(or_(Verification.title.ilike(like, escape="\\"), Verification.summary.ilike(like, escape="\\"),
                                 Verification.claims.any(Claim.text.ilike(like, escape="\\"))))
    if f["verdict"] in VERDICTS:
        query = query.filter_by(verdict=f["verdict"])
    elif f["verdict"] == "failed":
        query = query.filter_by(status="failed")
    if f["kind"] in ("answer", "pdf", "question"):
        query = query.filter_by(kind=f["kind"])
    if f["period"] in ("1", "7", "30"):
        query = query.filter(Verification.created_at >= utcnow() - timedelta(days=int(f["period"])))
    query = query.order_by(Verification.created_at.asc() if f["sort"] == "oldest" else Verification.created_at.desc())
    page = query.paginate(page=max(1, request.args.get("page", 1, type=int)), per_page=PER_PAGE, error_out=False)
    return render_template("reports.html", page=page, f=f, counts=claim_counts(page.items), total=my_reports().count())


@bp.get("/reports/<vid>")
@login_required
def report(vid):
    expire_stale(my_reports())
    item = my_report(vid)
    return render_template("report.html", r=item, data=report_data(item) if item.status == "done" else None,
                           markdown=report_markdown(item) if item.status == "done" else "")


@bp.get("/reports/<vid>/pdf")
@login_required
def report_pdf(vid):
    item = my_report(vid)
    if item.status != "done":
        abort(404)
    return send_file(BytesIO(verification_pdf(item)), as_attachment=True, download_name=f"FactMate_Report_{item.id[:8]}.pdf", mimetype="application/pdf")


@bp.get("/reports/<vid>/document")
@login_required
def annotated_document(vid):
    item = my_report(vid)
    if not item.upload:
        abort(404)
    return send_file(BytesIO(annotate_pdf(item.upload.data, item.claims)), as_attachment=True, mimetype="application/pdf",
                     download_name=item.upload.filename.rsplit(".", 1)[0] + "_checked.pdf")


@bp.get("/reports/<vid>/pages/<int:number>")
@login_required
def document_page(vid, number):
    item = my_report(vid)
    image = render_page(item.upload.data, number) if item.upload else None
    if not image:
        abort(404)
    return Response(image, mimetype="image/png")
