"""JSON endpoints used by the interface. All require sign-in and a CSRF token."""
import re
from datetime import timedelta

from flask import Blueprint, current_app, jsonify, request, url_for
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

from ..engine.pipeline import DEPTHS
from ..errors import InputError, ServiceError
from ..extensions import db
from ..models import Conversation, Message, Verification, utcnow
from ..services import assistant
from ..services.documents import open_pdf, page_marks
from ..services.runner import create_verification, expire_stale
from .pages import my_conversation, my_report, my_reports

bp = Blueprint("api", __name__, url_prefix="/api")
MAX_TEXT = 20_000


@bp.errorhandler(InputError)
def bad_input(exc):
    return jsonify(error=str(exc)), 400


@bp.errorhandler(ServiceError)
def service_down(exc):
    return jsonify(error=exc.message, code=exc.code), 429 if exc.code == "quota" else 502


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise InputError("That request could not be understood.")
    return data


def text_field(data, name):
    value = data.get(name)
    return value.strip() if isinstance(value, str) else ""


def check_allowance():
    """Protect the shared API quota from runaway use."""
    expire_stale(my_reports())
    if my_reports().filter(Verification.status.in_(("queued", "running"))).count() >= current_app.config["MAX_ACTIVE_RUNS"]:
        raise InputError("You already have checks running. Wait for one to finish.")
    if my_reports().filter(Verification.created_at >= utcnow() - timedelta(days=1)).count() >= current_app.config["DAILY_RUN_LIMIT"]:
        raise InputError("You have reached today's limit for checks. Try again tomorrow.")


def launch(report):
    current_app.runner.submit(report.id)
    return jsonify(id=report.id, url=url_for("pages.report", vid=report.id)), 202


@bp.get("/status")
@login_required
def status():
    return jsonify(gemini_configured=current_app.llm.configured, tavily_configured=current_app.search.configured)


@bp.post("/verify")
@login_required
def verify():
    data = body()
    text = text_field(data, "text")
    if len(text) < 15:
        raise InputError("Paste at least one full sentence to check.")
    if len(text) > MAX_TEXT:
        raise InputError(f"That is {len(text):,} characters. The limit is {MAX_TEXT:,}.")
    check_allowance()
    title = re.split(r"(?<=[.!?])\s|\n", text, maxsplit=1)[0]
    return launch(create_verification(current_user, "answer", title[:160], text, text_field(data, "origin")[:40], depth(data.get("depth"))))


@bp.post("/pdf")
@login_required
def verify_pdf():
    file = request.files.get("file")
    if not file or not file.filename:
        raise InputError("Choose a PDF file.")
    if not file.filename.lower().endswith(".pdf"):
        raise InputError("Only PDF files can be checked.")
    data = file.read()
    with open_pdf(data) as doc:
        pages = doc.page_count
    if pages > current_app.config["MAX_PDF_PAGES"]:
        raise InputError(f"This PDF has {pages} pages. The limit is {current_app.config['MAX_PDF_PAGES']}.")
    check_allowance()
    name = secure_filename(file.filename) or "document.pdf"
    title = re.sub(r"[\x00-\x1f]", "", file.filename.replace("\\", "/").rsplit("/", 1)[-1])
    return launch(create_verification(current_user, "pdf", title, "", title, depth(request.form.get("depth")), upload=(name, data, pages)))


def depth(value):
    return value if value in DEPTHS else current_user.default_depth


@bp.get("/reports/<vid>/status")
@login_required
def report_status(vid):
    expire_stale(my_reports())
    item = my_report(vid)
    return jsonify(status=item.status, progress=item.progress, error=item.error, verdict=item.verdict)


@bp.post("/reports/<vid>/retry")
@login_required
def retry(vid):
    item = my_report(vid)
    if item.status != "failed" or item.imported:
        raise InputError("Only a check that failed can be run again.")
    check_allowance()
    item.status, item.error, item.progress = "queued", None, {}
    db.session.commit()
    return launch(item)


@bp.delete("/reports/<vid>")
@login_required
def delete_report(vid):
    db.session.delete(my_report(vid))
    db.session.commit()
    return jsonify(url=url_for("pages.reports"))


@bp.get("/reports/<vid>/pages")
@login_required
def report_pages(vid):
    item = my_report(vid)
    return jsonify(pages=page_marks(item.upload.data, item.claims) if item.upload else [])


@bp.post("/ask")
@login_required
def ask():
    data = body()
    question = text_field(data, "question")
    if len(question) < 3:
        raise InputError("Type a question first.")
    if len(question) > 2000:
        raise InputError("Keep the question under 2,000 characters.")
    chat = my_conversation(str(data["conversation"])) if data.get("conversation") else None
    history = [(m.role, m.content) for m in chat.messages] if chat else []
    if data.get("verify"):
        check_allowance()

    result = assistant.answer(current_app.llm, current_app.search, question, history)
    if not chat:
        chat = Conversation(user_id=current_user.id, title=question[:120])
        db.session.add(chat)
    chat.updated_at = utcnow()
    reply = Message(role="assistant", content=result["answer"], sources=result["sources"], followups=result["followups"], caveat=result["caveat"])
    chat.messages += [Message(role="user", content=question), reply]
    db.session.commit()
    report = start_answer_check(reply, question) if data.get("verify") else None
    return jsonify(conversation=chat.id, message=reply.id, title=chat.title, url=url_for("pages.ask", cid=chat.id), report=report, **result)


def start_answer_check(message, question):
    report = create_verification(current_user, "question", question, assistant.plain_text(message.content), "Ask FactMate")
    message.verification_id = report.id
    db.session.commit()
    current_app.runner.submit(report.id)
    return {"id": report.id, "url": url_for("pages.report", vid=report.id)}


@bp.post("/messages/<int:mid>/verify")
@login_required
def verify_message(mid):
    """Run the Evidence Engine on one of the assistant's own answers."""
    message = Message.query.join(Conversation).filter(Message.id == mid, Conversation.user_id == current_user.id, Message.role == "assistant").first_or_404()
    if message.verification_id:
        return jsonify(id=message.verification_id, url=url_for("pages.report", vid=message.verification_id))
    check_allowance()
    question = Message.query.filter(Message.conversation_id == message.conversation_id, Message.id < mid, Message.role == "user").order_by(Message.id.desc()).first()
    return jsonify(start_answer_check(message, question.content if question else message.content[:120])), 202


@bp.delete("/conversations/<cid>")
@login_required
def delete_conversation(cid):
    db.session.delete(my_conversation(cid))
    db.session.commit()
    return jsonify(url=url_for("pages.ask"))
