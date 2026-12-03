"""Application configuration. Every credential comes from the environment."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"


def _int(name, default):
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _list(name, default):
    return [x.strip() for x in (os.getenv(name) or default).split(",") if x.strip()]


def database_url():
    """SQLite locally; any SQLAlchemy URL (for example Postgres) through DATABASE_URL."""
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        return "sqlite:///" + (INSTANCE_DIR / "factmate_app.db").as_posix()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def secret_key():
    """Use SECRET_KEY if set. Locally, create one on first run and keep it out of git."""
    key = (os.getenv("SECRET_KEY") or "").strip()
    if key:
        return key
    if os.getenv("FACTMATE_ENV") == "production":
        raise RuntimeError("Set SECRET_KEY before running FactMate AI in production.")
    path = INSTANCE_DIR / "secret_key"
    if not path.exists():
        INSTANCE_DIR.mkdir(exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


class Config:
    def __init__(self):
        production = os.getenv("FACTMATE_ENV") == "production"
        self.PRODUCTION = production
        self.SECRET_KEY = secret_key()
        self.SQLALCHEMY_DATABASE_URI = database_url()
        self.SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
        self.MAX_CONTENT_LENGTH = 12 * 1024 * 1024
        self.MAX_PDF_PAGES = _int("MAX_PDF_PAGES", 80)

        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SAMESITE = "Lax"
        self.SESSION_COOKIE_SECURE = production
        self.REMEMBER_COOKIE_HTTPONLY = True
        self.REMEMBER_COOKIE_SAMESITE = "Lax"
        self.REMEMBER_COOKIE_SECURE = production
        self.REMEMBER_COOKIE_DURATION = timedelta(days=14)
        self.PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
        self.WTF_CSRF_TIME_LIMIT = None  # valid for the whole session

        self.GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
        self.TAVILY_API_KEY = (os.getenv("TAVILY_API_KEY") or "").strip()
        primary = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
        fallbacks = _list("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite,gemini-3.5-flash,gemini-3.6-flash")
        self.GEMINI_MODELS = [primary] + [m for m in fallbacks if m != primary]
        self.GEMINI_RPM = _int("GEMINI_RPM", 14)

        self.WORKER_THREADS = _int("WORKER_THREADS", 2)
        self.MAX_ACTIVE_RUNS = 2          # per user
        self.DAILY_RUN_LIMIT = _int("DAILY_RUN_LIMIT", 60)  # per user, protects API quota
        self.JOBS_INLINE = False          # tests run jobs synchronously
