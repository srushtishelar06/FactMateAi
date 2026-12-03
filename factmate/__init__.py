"""FactMate AI application factory."""
import logging
import sqlite3

from flask import Flask, jsonify, render_template, request
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import INSTANCE_DIR, Config
from .extensions import csrf, db, login_manager


@event.listens_for(Engine, "connect")
def _sqlite_settings(connection, _record):
    if isinstance(connection, sqlite3.Connection):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=15000")


def create_app(overrides=None, llm=None, search=None):
    """`llm` and `search` can be replaced in tests. The app itself always uses the live services."""
    app = Flask(__name__, template_folder="../templates", static_folder="../static", instance_path=str(INSTANCE_DIR))
    INSTANCE_DIR.mkdir(exist_ok=True)
    app.config.from_object(Config())
    app.config.update(overrides or {})
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if app.config["PRODUCTION"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = None
    login_manager.session_protection = "basic"

    from .models import User
    from .services.gemini import GeminiClient
    from .services.runner import Runner
    from .services.tavily import TavilyClient

    @login_manager.user_loader
    def load_user(token):
        return User.query.filter_by(session_token=token).first()

    @login_manager.unauthorized_handler
    def unauthorised():
        from .web.auth import login_redirect
        if request.path.startswith("/api/"):
            return jsonify(error="Your session has ended. Sign in again to continue."), 401
        return login_redirect()

    app.llm = llm or GeminiClient(app.config["GEMINI_API_KEY"], app.config["GEMINI_MODELS"], app.config["GEMINI_RPM"])
    app.search = search or TavilyClient(app.config["TAVILY_API_KEY"])
    app.runner = Runner(app, app.llm, app.search)

    from .cli import register_commands
    from .web import api, auth, pages
    for module in (auth, pages, api):
        app.register_blueprint(module.bp)
    register_commands(app)
    _register_errors(app)

    @app.after_request
    def secure_headers(response):
        response.headers.setdefault("Content-Security-Policy", (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"))
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if app.config["PRODUCTION"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if current_user.is_authenticated and request.endpoint != "static":
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.template_filter("iso")
    def iso(value):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else ""

    with app.app_context():
        db.create_all()
    return app


def _register_errors(app):
    messages = {400: "That request could not be understood.", 404: "This page does not exist, or you do not have access to it.",
                405: "That action is not available here.", 413: "That file is too large. The limit is 12 MB.",
                429: "Too many attempts. Wait a few minutes and try again."}

    def respond(code, message):
        if request.path.startswith("/api/"):
            return jsonify(error=message), code
        return render_template("error.html", code=code, message=message), code

    @app.errorhandler(CSRFError)
    def csrf_failed(_):
        return respond(400, "Your session has expired. Reload the page and try again.")

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return respond(exc.code, messages.get(exc.code, exc.description))

    @app.errorhandler(Exception)
    def unexpected(exc):
        app.logger.exception("Unhandled error")
        db.session.rollback()
        return respond(500, "Something went wrong on our side. Please try again.")
