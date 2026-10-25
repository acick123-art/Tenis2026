import time

from flask import Blueprint, current_app, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.forms import LoginForm
from app.models import User

auth_bp = Blueprint("auth", __name__)

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 15 * 60


def _login_attempts():
    """Per-app in-memory failed-login tracker, keyed by client IP.

    The legacy app had no throttling at all on its login form, making
    password guessing free. This is a lightweight, dependency-free guard
    against that - not a substitute for a shared store in a multi-process
    deployment, but enough for a small single-process club app.
    """
    return current_app.config.setdefault("_LOGIN_ATTEMPTS", {})


def _is_locked_out(ip):
    attempts = _login_attempts()
    record = attempts.get(ip)
    if record is None:
        return False
    count, locked_since = record
    if count < MAX_FAILED_ATTEMPTS:
        return False
    if time.monotonic() - locked_since > LOCKOUT_SECONDS:
        del attempts[ip]
        return False
    return True


def _record_failed_attempt(ip):
    attempts = _login_attempts()
    count, _ = attempts.get(ip, (0, time.monotonic()))
    attempts[ip] = (count + 1, time.monotonic())


def _clear_attempts(ip):
    _login_attempts().pop(ip, None)


def _post_login_redirect(user):
    if user.role == User.ROLE_REFEREE:
        return redirect(url_for("referee.dashboard"))
    return redirect(url_for("tournaments.list_tournaments"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return _post_login_redirect(current_user)

    form = LoginForm()
    ip = request.remote_addr or "unknown"

    if form.validate_on_submit():
        if _is_locked_out(ip):
            form.password.errors.append(
                "Příliš mnoho neúspěšných pokusů. Zkus to prosím znovu za pár minut."
            )
        else:
            user = User.query.filter_by(username=form.username.data.strip()).first()
            if user is not None and user.check_password(form.password.data):
                _clear_attempts(ip)
                login_user(user)
                return _post_login_redirect(user)
            _record_failed_attempt(ip)
            form.password.errors.append("Nesprávné přihlašovací jméno nebo heslo.")

    return render_template("auth/login.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("tournaments.list_tournaments"))
