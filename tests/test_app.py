"""Accounts, pages, reports, uploads, privacy and failure handling."""
import io
import json
import re

import fitz
import pytest
from conftest import PASSWORD, TEXT, make_pdf, register

from factmate import create_app
from factmate.errors import ServiceError
from factmate.extensions import db
from factmate.models import User, Verification

PAGES = ["/dashboard", "/ask", "/check", "/pdf", "/reports", "/settings"]


def data_in(html, key="report-data"):
    return json.loads(re.search(rf'id="{key}">(.*?)</script>', html, re.S)[1])


def upload(client, data, name="paper.pdf"):
    return client.post("/api/pdf", data={"file": (io.BytesIO(data), name), "depth": "quick"}, content_type="multipart/form-data")


# --- accounts ---
def test_signup_hashes_password_and_signs_in(app, user):
    assert user.get("/dashboard").status_code == 200
    with app.app_context():
        assert PASSWORD not in User.query.one().password_hash


@pytest.mark.parametrize("field,value,message", [("email", "nope", "valid email"), ("password", "short", "8 characters"), ("password", "1234567890", "harder to guess"), ("name", " ", "Enter your name")])
def test_signup_validation(anon, field, value, message):
    response = anon.post("/signup", data={"name": "Asha", "email": "a@b.co", "password": PASSWORD, field: value})
    assert response.status_code == 422 and message in response.text


def test_duplicate_email_is_rejected(user, anon):
    response = anon.post("/signup", data={"name": "Copy", "email": "ASHA@example.com", "password": PASSWORD})
    assert response.status_code == 422 and "already exists" in response.text


def test_login_logout(user, anon):
    assert anon.post("/login", data={"email": "asha@example.com", "password": "wrong"}).status_code == 422
    assert anon.post("/login?next=/reports", data={"email": "asha@example.com", "password": PASSWORD}).location == "/reports"
    anon.post("/logout")
    assert anon.get("/dashboard").status_code == 302


def test_login_never_redirects_to_another_site(user, anon):
    assert anon.post("/login?next=//evil.example", data={"email": "asha@example.com", "password": PASSWORD}).location == "/dashboard"


def test_repeated_failures_are_blocked(user, anon):
    codes = [anon.post("/login", data={"email": "asha@example.com", "password": "x"}).status_code for _ in range(9)]
    assert codes[-1] == 429


def test_password_change_signs_out_other_devices(app, user):
    second = app.test_client()
    second.post("/login", data={"email": "asha@example.com", "password": PASSWORD})
    assert second.get("/dashboard").status_code == 200
    assert user.post("/settings", data={"action": "password", "current_password": PASSWORD, "new_password": "another-good-one"}).status_code == 302
    assert user.get("/dashboard").status_code == 200
    assert second.get("/dashboard").status_code == 302


def test_delete_account_removes_everything(app, user, report):
    assert user.post("/settings", data={"action": "delete", "delete_password": "wrong"}).status_code == 422
    user.post("/settings", data={"action": "delete", "delete_password": PASSWORD})
    with app.app_context():
        for table in ("users", "verifications", "claims", "evidence", "sources"):
            assert db.session.execute(db.text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


# --- access ---
@pytest.mark.parametrize("path", PAGES)
def test_pages_need_sign_in(anon, user, path):
    assert anon.get(path).status_code == 302
    assert user.get(path).status_code == 200


def test_api_needs_sign_in(anon):
    assert anon.post("/api/verify", json={"text": TEXT}).status_code == 401


def test_forged_requests_are_rejected(tmp_path, llm, search):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'c.db').as_posix()}"}, llm, search)
    assert app.test_client().post("/login", data={"email": "a@b.co", "password": "x"}).status_code == 400


def test_users_cannot_reach_each_others_data(user, other, report):
    chat = user.post("/api/ask", json={"question": "Capital of Australia?"}).json
    for path in (f"/reports/{report}", f"/reports/{report}/pdf", f"/reports/{report}/document", f"/reports/{report}/pages/1",
                 f"/api/reports/{report}/status", f"/api/reports/{report}/pages", f"/ask/{chat['conversation']}", f"/ask/{chat['conversation']}/pdf"):
        assert other.get(path).status_code == 404, path
    for path in (f"/api/reports/{report}/retry", f"/api/messages/{chat['message']}/verify"):
        assert other.post(path).status_code == 404, path
    for path in (f"/api/reports/{report}", f"/api/conversations/{chat['conversation']}"):
        assert other.delete(path).status_code == 404, path
    assert other.post("/api/ask", json={"question": "And now?", "conversation": chat["conversation"]}).status_code == 404
    assert "Canberra" not in other.get("/reports").text + other.get("/dashboard").text + other.get("/ask").text


def test_responses_carry_security_headers(user):
    headers = user.get("/dashboard").headers
    assert "script-src 'self'" in headers["Content-Security-Policy"] and headers["Cache-Control"] == "private, no-store"


# --- verification ---
def test_verification_produces_claims_evidence_and_corrections(user, report):
    data = data_in(user.get(f"/reports/{report}").text)
    first, second = data["claims"]
    assert (first["verdict"], second["verdict"], data["verdict"]) == ("TRUE", "FALSE", "PARTIALLY TRUE")
    assert TEXT[slice(*second["span"])] == "The Eiffel Tower was completed in 1899"
    assert second["correction"] == "The Eiffel Tower was completed in 1889."
    assert {e["stance"] for e in second["evidence"]} == {"contradicts"} and second["evidence"][0]["value"] == "1889"
    assert "[S99]" not in first["explanation"]                      # invented citation removed
    assert second["factors"] and second["trace"] and second["queries"]
    assert ["-", "1899."] in data["corrected"] and ["+", "1889."] in data["corrected"]
    assert data["sources"][0]["date"] == "2024-03-12"


def test_dashboard_counts_come_from_the_database(user, report):
    html = user.get("/dashboard").text
    assert re.search(r"<strong>2</strong><span class=\"soft\">claims checked across 1 verification<", html)


def test_reports_search_and_filters(user, report):
    def found(query):
        return f"/reports/{report}" in user.get("/reports?" + query).text
    assert found("") and found("q=eiffel") and found("verdict=PARTIALLY+TRUE") and found("kind=answer&period=1")
    assert not found("q=nothing") and not found("verdict=TRUE") and not found("kind=pdf") and not found("q=%25%25%25")


def test_report_pdf_handles_markup_and_unicode(user):
    text = "Is <b>this</b> & that worth ₹500? " + TEXT
    rid = user.post("/api/verify", json={"text": text}).json["id"]
    with fitz.open(stream=user.get(f"/reports/{rid}/pdf").data) as doc:
        content = " ".join("".join(p.get_text() for p in doc).split())
    assert "<b>this</b> & that" in content and "FALSE" in content and "site0-tower.example" in content


def test_delete_report(user, report):
    assert user.delete(f"/api/reports/{report}").status_code == 200
    assert user.get(f"/reports/{report}").status_code == 404


@pytest.mark.parametrize("payload", [{"text": "short"}, {"text": "x" * 20001}, {"text": 5}, {}, [1]])
def test_bad_text_is_rejected(user, payload):
    assert user.post("/api/verify", json=payload).status_code == 400


# --- PDF ---
def test_pdf_verification_marks_claims_on_the_page(user):
    rid = upload(user, make_pdf()).json["id"]
    data = data_in(user.get(f"/reports/{rid}").text)
    assert [c["page"] for c in data["claims"]] == [1, 1]
    marks = user.get(f"/api/reports/{rid}/pages").json["pages"][0]["marks"]
    assert {m["verdict"] for m in marks} == {"TRUE", "FALSE"}
    assert user.get(f"/reports/{rid}/pages/1").data.startswith(b"\x89PNG")
    assert user.get(f"/reports/{rid}/pages/9").status_code == 404
    with fitz.open(stream=user.get(f"/reports/{rid}/document").data) as doc:
        notes = [a.info["content"] for a in doc[0].annots()]
    assert len(notes) == 2 and any("1889" in n for n in notes)


@pytest.mark.parametrize("name,data,message", [
    ("notes.txt", b"hello", "Only PDF"), ("fake.pdf", b"MZ not a pdf", "not a valid PDF"), ("broken.pdf", b"%PDF-1.7 garbage", "could not be opened"),
    ("locked.pdf", make_pdf(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y"), "password protected"), ("long.pdf", make_pdf(pages=81), "limit is 80")])
def test_bad_uploads_are_rejected(user, name, data, message):
    response = upload(user, data, name)
    assert response.status_code == 400 and message in response.json["error"]


def test_oversized_upload(user):
    response = upload(user, b"%PDF-" + b"0" * (13 * 1024 * 1024))
    assert response.status_code == 413 and "12 MB" in response.json["error"]


# --- Ask FactMate ---
def test_ask_answers_with_valid_citations_and_remembers(user):
    first = user.post("/api/ask", json={"question": "Capital of Australia?"}).json
    assert "[1]" in first["answer"] and "[9]" not in first["answer"] and len(first["sources"]) == 3
    second = user.post("/api/ask", json={"question": "How many people live there?", "conversation": first["conversation"]}).json
    assert second["conversation"] == first["conversation"]
    assert len(data_in(user.get(f"/ask/{first['conversation']}").text, "chat-data")["messages"]) == 4
    assert user.get(f"/ask/{first['conversation']}/pdf").data.startswith(b"%PDF")


def test_an_answer_can_be_verified(user):
    message = user.post("/api/ask", json={"question": "Capital of Australia?"}).json["message"]
    rid = user.post(f"/api/messages/{message}/verify").json["id"]
    assert user.get(f"/api/reports/{rid}/status").json["verdict"] == "TRUE"
    assert user.post(f"/api/messages/{message}/verify").json["id"] == rid   # not run twice


# --- failures ---
def test_quota_error_is_shown_and_can_be_retried(user, llm, quota_error):
    llm.error = quota_error
    rid = user.post("/api/verify", json={"text": TEXT}).json["id"]
    assert "free quota has been reached" in user.get(f"/reports/{rid}").text
    llm.error = None
    assert user.post(f"/api/reports/{rid}/retry").status_code == 202
    assert user.get(f"/api/reports/{rid}/status").json["status"] == "done"


def test_search_outage_fails_cleanly(user, search):
    search.error = ServiceError("Could not reach the web search service.", "network")
    rid = user.post("/api/verify", json={"text": TEXT}).json["id"]
    assert user.get(f"/api/reports/{rid}/status").json["error"] == "Could not reach the web search service."
    assert user.post("/api/ask", json={"question": "Capital of Australia?"}).status_code == 502


def test_opinions_are_not_given_a_verdict(user):
    rid = user.post("/api/verify", json={"text": "I think blue is the nicest colour of all."}).json["id"]
    assert "No checkable factual claims" in user.get(f"/api/reports/{rid}/status").json["error"]


def test_active_and_daily_limits(app, user):
    with app.app_context():
        uid = User.query.one().id
        db.session.add_all(Verification(user_id=uid, kind="answer", title="t", status="running") for _ in range(2))
        db.session.commit()
    assert "already have checks running" in user.post("/api/verify", json={"text": TEXT}).json["error"]


def test_unknown_page(user):
    assert user.get("/nope").status_code == 404 and "does not exist" in user.get("/nope").text


def test_register_helper_creates_separate_accounts(app, user):
    assert register(app, "third@example.com").get("/dashboard").status_code == 200
