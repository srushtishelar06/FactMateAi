"""Database schema.

User ─┬─< Verification ─┬─< Claim ─┬─< Evidence >── Source
      │                 │          └─< Conflict (pairs of Evidence)
      │                 ├─< Source
      │                 └── UploadedFile
      └─< Conversation ──< Message
"""
import uuid
from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id():
    return uuid.uuid4().hex


def fk(target, **kw):
    return db.Column(db.ForeignKey(target, ondelete="CASCADE"), index=True, **kw)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(254), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    # Rotated on password change, which signs out every other device.
    session_token = db.Column(db.String(32), nullable=False, unique=True, default=new_id)
    default_depth = db.Column(db.String(10), nullable=False, default="standard")
    auto_verify = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime)

    verifications = db.relationship("Verification", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    conversations = db.relationship("Conversation", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)

    def get_id(self):
        return self.session_token

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        self.session_token = new_id()

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def initials(self):
        parts = self.name.split()
        return ((parts[0][:1] + (parts[-1][:1] if len(parts) > 1 else "")) or "?").upper()


class Verification(db.Model):
    """One run of the Evidence Intelligence Engine, and the report it produced."""
    __tablename__ = "verifications"
    id = db.Column(db.String(32), primary_key=True, default=new_id)
    user_id = fk("users.id", nullable=False)
    kind = db.Column(db.String(12), nullable=False)        # answer | pdf | question
    title = db.Column(db.String(200), nullable=False)
    origin = db.Column(db.String(200))                     # "ChatGPT", a file name, ...
    depth = db.Column(db.String(10), nullable=False, default="standard")
    input_text = db.Column(db.Text, nullable=False, default="")

    status = db.Column(db.String(10), nullable=False, default="queued", index=True)  # queued|running|done|failed
    progress = db.Column(db.JSON, nullable=False, default=dict)
    error = db.Column(db.Text)

    verdict = db.Column(db.String(16), index=True)
    summary = db.Column(db.Text)
    corrected_text = db.Column(db.Text)
    internal_conflicts = db.Column(db.JSON, nullable=False, default=list)
    stats = db.Column(db.JSON, nullable=False, default=dict)
    imported = db.Column(db.Boolean, nullable=False, default=False)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime)

    user = db.relationship("User", back_populates="verifications")
    claims = db.relationship("Claim", back_populates="verification", order_by="Claim.position", cascade="all, delete-orphan", passive_deletes=True)
    sources = db.relationship("Source", back_populates="verification", order_by="Source.number", cascade="all, delete-orphan", passive_deletes=True)
    upload = db.relationship("UploadedFile", uselist=False, cascade="all, delete-orphan", passive_deletes=True)


class UploadedFile(db.Model):
    __tablename__ = "uploaded_files"
    verification_id = db.Column(db.ForeignKey("verifications.id", ondelete="CASCADE"), primary_key=True)
    filename = db.Column(db.String(200), nullable=False)
    page_count = db.Column(db.Integer, nullable=False, default=0)
    used_ocr = db.Column(db.Boolean, nullable=False, default=False)
    data = db.deferred(db.Column(db.LargeBinary, nullable=False))


class Claim(db.Model):
    __tablename__ = "claims"
    id = db.Column(db.Integer, primary_key=True)
    verification_id = fk("verifications.id", nullable=False)
    position = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=False)
    quote = db.Column(db.Text)                 # verbatim span in the submitted text
    span_start = db.Column(db.Integer)
    span_end = db.Column(db.Integer)
    page = db.Column(db.Integer)
    claim_type = db.Column(db.String(16))
    time_sensitive = db.Column(db.Boolean, nullable=False, default=False)
    entities = db.Column(db.JSON, nullable=False, default=list)
    queries = db.Column(db.JSON, nullable=False, default=list)

    verdict = db.Column(db.String(16), nullable=False, default="UNVERIFIABLE", index=True)
    explanation = db.Column(db.Text)
    correction = db.Column(db.Text)
    uncertainty = db.Column(db.Text)
    confidence = db.Column(db.String(12), nullable=False, default="none")  # high|moderate|low|none
    confidence_factors = db.Column(db.JSON, nullable=False, default=list)
    decision_trace = db.Column(db.JSON, nullable=False, default=list)

    verification = db.relationship("Verification", back_populates="claims")
    evidence = db.relationship("Evidence", back_populates="claim", order_by="Evidence.id", cascade="all, delete-orphan", passive_deletes=True)
    conflicts = db.relationship("Conflict", back_populates="claim", order_by="Conflict.id", cascade="all, delete-orphan", passive_deletes=True)


class Source(db.Model):
    __tablename__ = "sources"
    id = db.Column(db.Integer, primary_key=True)
    verification_id = fk("verifications.id", nullable=False)
    number = db.Column(db.Integer, nullable=False)   # the [S3] shown to the reader
    url = db.Column(db.Text, nullable=False)
    domain = db.Column(db.String(255), nullable=False)
    title = db.Column(db.Text, nullable=False)
    published_on = db.Column(db.String(10))
    date_basis = db.Column(db.String(40))
    site_type = db.Column(db.String(24), nullable=False, default="website")

    verification = db.relationship("Verification", back_populates="sources")


class Evidence(db.Model):
    """What one source says about one claim."""
    __tablename__ = "evidence"
    id = db.Column(db.Integer, primary_key=True)
    claim_id = fk("claims.id", nullable=False)
    source_id = fk("sources.id", nullable=False)
    stance = db.Column(db.String(12), nullable=False)      # supports|contradicts|inconclusive|unclassified
    directness = db.Column(db.String(10), nullable=False, default="indirect")
    passage = db.Column(db.Text)
    quote = db.Column(db.Text)
    quote_verified = db.Column(db.Boolean, nullable=False, default=False)
    reason = db.Column(db.Text)
    stated_value = db.Column(db.String(200))
    context = db.Column(db.String(300))
    independence_group = db.Column(db.Integer, nullable=False, default=0)
    quality = db.Column(db.String(8), nullable=False, default="fair")      # strong|fair|weak
    quality_factors = db.Column(db.JSON, nullable=False, default=list)

    claim = db.relationship("Claim", back_populates="evidence")
    source = db.relationship("Source")


class Conflict(db.Model):
    """Two pieces of evidence for the same claim that do not agree."""
    __tablename__ = "conflicts"
    id = db.Column(db.Integer, primary_key=True)
    claim_id = fk("claims.id", nullable=False)
    evidence_a_id = fk("evidence.id", nullable=False)
    evidence_b_id = fk("evidence.id", nullable=False)
    kind = db.Column(db.String(12), nullable=False)        # figure|date|fact
    nature = db.Column(db.String(12), nullable=False)      # genuine|context|unresolved
    explanation = db.Column(db.Text)

    claim = db.relationship("Claim", back_populates="conflicts")
    evidence_a = db.relationship("Evidence", foreign_keys=[evidence_a_id])
    evidence_b = db.relationship("Evidence", foreign_keys=[evidence_b_id])


class Conversation(db.Model):
    __tablename__ = "conversations"
    id = db.Column(db.String(32), primary_key=True, default=new_id)
    user_id = fk("users.id", nullable=False)
    title = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", back_populates="conversations")
    messages = db.relationship("Message", back_populates="conversation", order_by="Message.id", cascade="all, delete-orphan", passive_deletes=True)


class Message(db.Model):
    __tablename__ = "messages"
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = fk("conversations.id", nullable=False)
    role = db.Column(db.String(10), nullable=False)        # user|assistant
    content = db.Column(db.Text, nullable=False)
    sources = db.Column(db.JSON, nullable=False, default=list)
    followups = db.Column(db.JSON, nullable=False, default=list)
    caveat = db.Column(db.Text)
    verification_id = db.Column(db.ForeignKey("verifications.id", ondelete="SET NULL"), index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    conversation = db.relationship("Conversation", back_populates="messages")
