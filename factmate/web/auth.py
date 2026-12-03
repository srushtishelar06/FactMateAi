"""Sign up, sign in, sign out and account settings."""
import re
import time
from collections import defaultdict

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from ..engine.pipeline import DEPTHS
from ..extensions import db
from ..models import User, utcnow

bp = Blueprint("auth", __name__)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
DUMMY_HASH = generate_password_hash("not a real password")
MAX_FAILURES, WINDOW = 8, 600
_failures = defaultdict(list)


def safe_next(target):
    """Only ever redirect to a path on this site."""
    return target if target and re.match(r"^/(?![/\\])", target) else None


def login_redirect():
    target = request.full_path.rstrip("?") if request.method == "GET" and request.path != "/" else None
    return redirect(url_for("auth.login", next=target))


def password_problem(password, *personal):
    if len(password) < 8:
        return "Use at least 8 characters."
    if len(password) > 200:
        return "Use 200 characters or fewer."
    if password.isdigit() or password.lower() in {"password", "password1", "password123", "qwertyui", "factmate"} or password.lower() in personal:
        return "Choose a password that is harder to guess."
    return None


def name_problem(name):
    return None if 2 <= len(name) <= 80 else "Enter your name."


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard"))
    form, errors = {"name": "", "email": ""}, {}
    if request.method == "POST":
        form = {"name": " ".join(request.form.get("name", "").split()), "email": request.form.get("email", "").strip().lower()}
        password = request.form.get("password", "")
        errors = {"name": name_problem(form["name"]), "password": password_problem(password, form["email"], form["name"].lower()),
                  "email": None if EMAIL.match(form["email"]) and len(form["email"]) <= 254 else "Enter a valid email address."}
        errors = {k: v for k, v in errors.items() if v}
        if not errors:
            user = User(name=form["name"], email=form["email"], last_login_at=utcnow())
            user.set_password(password)
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                errors["email"] = "An account with this email already exists."
            else:
                login_user(user)
                return redirect(url_for("pages.dashboard"))
    return render_template("auth.html", mode="signup", form=form, errors=errors), 422 if errors else 200


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard"))
    form, errors = {"email": ""}, {}
    if request.method == "POST":
        form["email"] = request.form.get("email", "").strip().lower()
        key, now = (request.remote_addr, form["email"]), time.monotonic()
        _failures[key] = [t for t in _failures[key] if now - t < WINDOW]
        if len(_failures[key]) >= MAX_FAILURES:
            abort(429)
        user = User.query.filter_by(email=form["email"]).first()
        # Always run a hash check so response time does not reveal which emails exist.
        valid = check_password_hash(user.password_hash if user else DUMMY_HASH, request.form.get("password", ""))
        if user and valid:
            _failures.pop(key, None)
            user.last_login_at = utcnow()
            db.session.commit()
            login_user(user, remember=bool(request.form.get("remember")))
            return redirect(safe_next(request.args.get("next")) or url_for("pages.dashboard"))
        _failures[key].append(now)
        errors["form"] = "That email and password do not match."
    return render_template("auth.html", mode="login", form=form, errors=errors), 422 if errors else 200


@bp.post("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    errors, user = {}, current_user._get_current_object()
    action = request.form.get("action")
    if action == "profile":
        name, email = " ".join(request.form.get("name", "").split()), request.form.get("email", "").strip().lower()
        errors = {"name": name_problem(name), "email": None if EMAIL.match(email) and len(email) <= 254 else "Enter a valid email address."}
        if email != user.email and not user.check_password(request.form.get("password", "")):
            errors["confirm_email"] = "Enter your current password to change your email."
        errors = {k: v for k, v in errors.items() if v}
        if not errors:
            user.name, user.email = name, email
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                errors["email"] = "An account with this email already exists."
    elif action == "preferences":
        depth = request.form.get("default_depth")
        user.default_depth = depth if depth in DEPTHS else "standard"
        user.auto_verify = bool(request.form.get("auto_verify"))
        db.session.commit()
    elif action == "password":
        new = request.form.get("new_password", "")
        if not user.check_password(request.form.get("current_password", "")):
            errors["current_password"] = "That is not your current password."
        elif problem := password_problem(new, user.email, user.name.lower()):
            errors["new_password"] = problem
        else:
            user.set_password(new)
            db.session.commit()
            login_user(user)
    elif action == "delete":
        if user.check_password(request.form.get("delete_password", "")):
            logout_user()
            db.session.delete(user)
            db.session.commit()
            flash("Your account and all of its data have been deleted.")
            return redirect(url_for("auth.login"))
        errors["delete_password"] = "That is not your current password."
    elif request.method == "POST":
        abort(400)
    if request.method == "POST" and not errors:
        flash({"profile": "Profile saved.", "preferences": "Preferences saved.", "password": "Password changed. Other devices have been signed out."}[action])
        return redirect(url_for("auth.settings"))
    return render_template("settings.html", errors=errors), 422 if errors else 200
