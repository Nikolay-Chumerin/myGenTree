"""Single-administrator login, session handling and CSRF protection."""

import logging
import secrets
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from . import i18n

bp = Blueprint("auth", __name__)
log = logging.getLogger("mygentree.auth")

PUBLIC_ENDPOINTS = {"auth.login", "auth.desktop_login", "auth.prefs", "healthz", "static"}


def local_url(target, default):
    """``target`` if it is a path on this site, else ``default`` — guards every redirect taken from a form."""
    # browsers treat "\" like "/" and drop tabs/newlines, so "/\evil.com" or "/\t/evil.com" leave the site
    parts = urlsplit((target or "").replace("\\", "/"))
    if parts.scheme or parts.netloc or not parts.path.startswith("/"):
        return default
    return target


def web_url(url):
    """``url`` if it is an http(s) link that is safe to render as ``href``, else ''."""
    return url if urlsplit((url or "").strip()).scheme.lower() in ("http", "https") else ""


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@bp.before_app_request
def enforce_auth_and_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, i18n._("Invalid or missing CSRF token. Reload the page and try again."))
    if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint is None:
        return None
    if not session.get("user"):
        return redirect(url_for("auth.login", next=request.path if request.method == "GET" else None))
    return None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect(url_for("people.home"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        expected_user = current_app.config["ADMIN_USERNAME"]
        pw_hash = current_app.config["ADMIN_PASSWORD_HASH"]
        ok = bool(pw_hash) and secrets.compare_digest(username, expected_user) and check_password_hash(pw_hash, password)
        if ok:
            session.clear()
            session["user"] = username
            csrf_token()
            log.info("login succeeded from %s", request.remote_addr)
            return redirect(local_url(request.form.get("next"), url_for("people.home")))
        log.warning("login failed from %s", request.remote_addr)
        error = i18n._("Invalid username or password.")
    return render_template("login.html", error=error, next=request.args.get("next", "")), (401 if error else 200)


@bp.get("/desktop-login")
def desktop_login():
    """Sign in with the per-run token of the desktop launcher (``desktop.py``)."""
    token = current_app.config.get("DESKTOP_TOKEN")
    if not token or not secrets.compare_digest(request.args.get("token", ""), token):
        abort(404)
    session.clear()
    session["user"] = current_app.config["ADMIN_USERNAME"]
    csrf_token()
    return redirect(url_for("people.home"))


@bp.post("/logout")
def logout():
    session.clear()
    flash(i18n._("You have been signed out."))
    return redirect(url_for("auth.login"))


@bp.post("/prefs")
def prefs():
    """Store UI language / theme in long-lived cookies and return to the previous page."""
    resp = redirect(local_url(request.form.get("back"), url_for("people.home")))
    year = 365 * 24 * 3600
    lang = request.form.get("lang")
    if lang in i18n.LANGUAGES:
        resp.set_cookie("lang", lang, max_age=year, samesite="Lax", httponly=True)
    theme = request.form.get("theme")
    if theme in i18n.THEMES:
        resp.set_cookie("theme", theme, max_age=year, samesite="Lax", httponly=True)
    return resp
