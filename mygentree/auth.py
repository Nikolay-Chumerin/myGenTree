"""Login (administrator account or Synology DSM accounts), session handling and CSRF protection."""

import json
import logging
import secrets
import threading
import time
import urllib.request
from urllib.parse import urlencode, urlsplit

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from . import i18n

bp = Blueprint("auth", __name__)
log = logging.getLogger("mygentree.auth")

PUBLIC_ENDPOINTS = {"auth.login", "auth.desktop_login", "auth.prefs", "healthz", "static"}
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 300


class LoginThrottle:
    """Failed sign-ins per client address; blocks an address after ``limit`` failures within ``window`` seconds."""

    def __init__(self, limit=MAX_FAILED_LOGINS, window=LOCKOUT_SECONDS):
        self.limit, self.window = limit, window
        self._failures = {}
        self._lock = threading.Lock()

    def _recent(self, key, now):
        recent = [t for t in self._failures.get(key, []) if now - t < self.window]
        self._failures[key] = recent
        return recent

    def blocked(self, key):
        with self._lock:
            return len(self._recent(key, time.monotonic())) >= self.limit

    def failed(self, key):
        with self._lock:
            now = time.monotonic()
            self._recent(key, now).append(now)

    def succeeded(self, key):
        with self._lock:
            self._failures.pop(key, None)


def local_url(target, default):
    """``target`` if it is a path on this site, else ``default`` — guards every redirect taken from a form."""
    # browsers treat "\" like "/" and drop tabs/newlines, so "/\evil.com" or "/\t/evil.com" leave the site
    parts = urlsplit((target or "").replace("\\", "/"))
    if parts.scheme or parts.netloc or not parts.path.startswith("/"):
        return default
    return target


def referrer_url(default):
    """The referring page when it is on this site (and not the current page), else ``default``."""
    parts = urlsplit(request.referrer or "")
    if parts.netloc != request.host or parts.path == request.path:
        return default
    return local_url(parts.path + ("?" + parts.query if parts.query else ""), default)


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


def dsm_login(base_url, username, password, otp_code=""):
    """Check credentials with the Synology DSM login API; returns True, False or "otp" (code needed)."""
    endpoint = base_url.rstrip("/") + "/webapi/entry.cgi"

    def call(**params):
        data = urlencode({"api": "SYNO.API.Auth", "version": "6", "session": "myGenTree", **params}).encode()
        with urllib.request.urlopen(endpoint, data=data, timeout=10) as resp:
            return json.load(resp)

    try:
        reply = call(method="login", account=username, passwd=password, otp_code=otp_code, format="sid")
    except (OSError, ValueError) as exc:
        log.error("DSM login check at %s failed: %s", base_url, exc)
        return False
    if not reply.get("success"):
        code = (reply.get("error") or {}).get("code")
        log.info("DSM refused login for %r (error %s)", username, code)
        return "otp" if code in (403, 404) else False
    try:
        call(method="logout", _sid=reply.get("data", {}).get("sid", ""))
    except (OSError, ValueError):
        pass
    return True


def dsm_user_allowed(username):
    allowed = current_app.config.get("DSM_ALLOWED_USERS") or []
    return not allowed or username.lower() in allowed


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect(url_for("people.home"))
    error = None
    throttle = current_app.extensions["login_throttle"]
    client = request.remote_addr or ""
    if request.method == "POST" and throttle.blocked(client):
        log.warning("login blocked for %s after repeated failures", client)
        error = i18n._("Too many failed sign-in attempts. Try again in a few minutes.")
        return render_template("login.html", error=error, next=request.form.get("next", ""),
                               dsm=bool(current_app.config.get("DSM_URL"))), 429
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        expected_user = current_app.config["ADMIN_USERNAME"]
        pw_hash = current_app.config["ADMIN_PASSWORD_HASH"]
        ok = bool(pw_hash) and secrets.compare_digest(username, expected_user) and check_password_hash(pw_hash, password)
        dsm_url = current_app.config.get("DSM_URL")
        if not ok and dsm_url and username and password and dsm_user_allowed(username):
            ok = dsm_login(dsm_url, username, password, request.form.get("otp_code", "").strip())
            if ok == "otp":
                error = i18n._("Enter the current 2-step verification code of your NAS account.")
                ok = False
        if ok:
            throttle.succeeded(client)
            session.clear()
            session["user"] = username
            csrf_token()
            log.info("login succeeded from %s", client)
            return redirect(local_url(request.form.get("next"), url_for("people.home")))
        throttle.failed(client)
        log.warning("login failed from %s", client)
        error = error or i18n._("Invalid username or password.")
    return (render_template("login.html", error=error, next=request.args.get("next", ""),
                            dsm=bool(current_app.config.get("DSM_URL"))), (401 if error else 200))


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


@bp.post("/quit")
def quit_desktop():
    """Stop the desktop app (``desktop.py`` sets ``DESKTOP_QUIT``); it has no window to close."""
    stop = current_app.config.get("DESKTOP_QUIT")
    if not stop:
        abort(404)
    stop()
    return render_template("closed.html")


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
