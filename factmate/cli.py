"""Maintenance commands: flask --app app <command>"""
import json
import sqlite3
from datetime import datetime, timedelta

import click

from .config import BASE_DIR
from .engine.sources import registrable_domain, site_type
from .engine.verdict import overall_verdict
from .extensions import db
from .models import Claim, Conversation, Evidence, Message, Source, User, Verification

VERDICT = {"Supported": "TRUE", "Partly supported": "PARTIALLY TRUE", "Contradicted": "FALSE"}


def register_commands(app):
    @app.cli.command("import-legacy")
    @click.argument("email")
    @click.option("--file", "path", default=str(BASE_DIR / "factmate.db"), show_default=True)
    def import_legacy(email, path):
        """Copy reports from the original single-user version into one account."""
        user = User.query.filter_by(email=email.strip().lower()).first()
        if not user:
            raise click.ClickException("No account uses that email. Sign up first.")
        if Verification.query.filter_by(user_id=user.id, imported=True).first():
            raise click.ClickException("The old reports have already been imported into this account.")
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
            con.row_factory = sqlite3.Row
            rows = con.execute("SELECT * FROM reports ORDER BY id").fetchall()
        for row in rows:
            details = json.loads(row["details"])
            # The old app stored local time. Everything is stored as UTC now.
            local = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M")
            when = local - (datetime.now().astimezone().utcoffset() or timedelta())
            (import_answer if details.get("answer") else import_report)(user, row, details, when)
        db.session.commit()
        click.echo(f"Imported {len(rows)} reports.")

    @app.cli.command("reset-password")
    @click.argument("email")
    @click.password_option()
    def reset_password(email, password):
        """Set a new password for an account."""
        user = User.query.filter_by(email=email.strip().lower()).first()
        if not user:
            raise click.ClickException("No account uses that email.")
        user.set_password(password)
        db.session.commit()
        click.echo("Password changed.")


def import_answer(user, row, details, when):
    sources = [{"number": n, "title": s.get("title") or s["url"], "url": s["url"], "domain": registrable_domain(s["url"]), "published_on": None,
                "passage": s.get("snippet") or ""} for n, s in enumerate(details.get("sources", []), 1)]
    chat = Conversation(user_id=user.id, title=row["title"][:120], created_at=when, updated_at=when)
    chat.messages = [Message(role="user", content=row["title"], created_at=when),
                     Message(role="assistant", content=details["answer"], caveat=row["summary"], sources=sources, created_at=when)]
    db.session.add(chat)


def import_report(user, row, details, when):
    report = Verification(user_id=user.id, kind="answer", title=row["title"][:200], status="done", imported=True, summary=row["summary"],
                          origin="First version", created_at=when, updated_at=when, completed_at=when)
    db.session.add(report)
    sources = {s["url"]: Source(verification=report, number=n, url=s["url"], title=s.get("title") or s["url"], domain=registrable_domain(s["url"]),
                                site_type=site_type(registrable_domain(s["url"]))) for n, s in enumerate(details.get("sources", []), 1) if s.get("url")}
    db.session.add_all(sources.values())
    for n, c in enumerate(details.get("claims", []), 1):
        claim = Claim(verification=report, position=n, text=c["claim"], verdict=VERDICT.get(c.get("status"), "UNVERIFIABLE"), explanation=c.get("explanation"))
        db.session.add(claim)
        for url in dict.fromkeys(c.get("source_urls", [])):
            if url in sources:
                # The old version never recorded whether a source agreed, so none is claimed here.
                db.session.add(Evidence(claim=claim, source=sources[url], stance="unclassified"))
    report.verdict = overall_verdict(report.claims)
