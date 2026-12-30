"""Flask application factory."""

import logging
import os
import secrets

from flask import Flask, jsonify, render_template, request, session
from werkzeug.security import generate_password_hash

from . import i18n, model
from .dates import display_date
from .credentials import CredentialStore, default_dir as default_credentials_dir
from .storage import Storage

__version__ = "0.17.0"
__release_date__ = "2026-12-30T15:21:32Z"


def _env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def config_from_env():
    cfg = {
        "SECRET_KEY": os.environ.get("SECRET_KEY", ""),
        "DATA_DIR": os.environ.get("DATA_DIR", "data"),
        "ADMIN_USERNAME": os.environ.get("ADMIN_USERNAME", "admin"),
        "ADMIN_PASSWORD_HASH": os.environ.get("ADMIN_PASSWORD_HASH", ""),
        "SESSION_COOKIE_SECURE": _env_bool("SESSION_COOKIE_SECURE", False),
        "MAX_CONTENT_LENGTH": int(os.environ.get("MAX_UPLOAD_MB", "64")) * 1024 * 1024,
        "MAX_ZIP_UNCOMPRESSED": int(os.environ.get("MAX_ZIP_UNCOMPRESSED_MB", "1024")) * 1024 * 1024,
        "LOG_LEVEL": os.environ.get("LOG_LEVEL", "INFO"),
        "DSM_URL": os.environ.get("DSM_URL", "").strip(),
        "DATA_REPO_URL": os.environ.get("DATA_REPO_URL", "").strip(),
        "DATA_REPO_BRANCH": os.environ.get("DATA_REPO_BRANCH", "").strip(),
        "DATA_REPO_SSH_KEY": os.environ.get("DATA_REPO_SSH_KEY", "").strip(),
        "DATA_REPO_USERNAME": os.environ.get("DATA_REPO_USERNAME", ""),
        "DATA_REPO_PASSWORD": os.environ.get("DATA_REPO_PASSWORD", ""),
        "CREDENTIALS_DIR": os.environ.get("CREDENTIALS_DIR", "").strip(),
        "DSM_ALLOWED_USERS": [u.strip().lower() for u in os.environ.get("DSM_ALLOWED_USERS", "").split(",") if u.strip()],
    }
    plain = os.environ.get("ADMIN_PASSWORD")
    if plain and not cfg["ADMIN_PASSWORD_HASH"]:
        cfg["ADMIN_PASSWORD_HASH"] = generate_password_hash(plain)
    return cfg


# without JavaScript a person picker is a <select> of everyone up to this many people
PICKER_SELECT_MAX = 300


def create_app(config=None):
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.update(config_from_env())
    if config:
        app.config.update(config)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_FORM_MEMORY_SIZE=2 * 1024 * 1024,
    )
    logging.basicConfig(level=app.config["LOG_LEVEL"], format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("mygentree")

    if not app.config["SECRET_KEY"]:
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        log.warning("SECRET_KEY not set; using a random key, sessions will not survive a restart")
    if not (app.config["ADMIN_PASSWORD_HASH"] or app.config.get("DSM_URL") or app.config.get("DESKTOP_TOKEN")):
        log.error("No ADMIN_PASSWORD_HASH, ADMIN_PASSWORD or DSM_URL configured; login is impossible")

    app.extensions["storage"] = Storage(app.config["DATA_DIR"])
    app.extensions["credentials"] = CredentialStore(app.config.get("CREDENTIALS_DIR") or default_credentials_dir())

    from . import auth, forms, views_data, views_people

    app.extensions["login_throttle"] = auth.LoginThrottle()
    app.register_blueprint(auth.bp)
    app.register_blueprint(views_people.bp)
    app.register_blueprint(views_data.bp)

    @app.url_defaults
    def static_version(endpoint, values):
        # mtime query string so browsers fetch changed CSS/JS instead of a stale cached copy
        if endpoint == "static" and "filename" in values:
            try:
                values["v"] = int(os.path.getmtime(os.path.join(app.static_folder, values["filename"])))
            except OSError:
                pass

    @app.after_request
    def security_headers(resp):
        # no script-src CSP: templates still use inline scripts and handlers
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
        return resp

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok", version=__version__, schema_version=model.SCHEMA_VERSION)

    @app.errorhandler(413)
    def too_large(_e):
        limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return render_template("error.html", title=i18n._("Upload too large"),
                               message=i18n._("The upload exceeds the configured limit of {mb} MB.", mb=limit_mb)), 413

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", title=i18n._("Not found"),
                               message=i18n._("That page or record does not exist.")), 404

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", title=i18n._("Request rejected"), message=e.description), 400

    @app.context_processor
    def inject_helpers():
        return {
            "app_version": __version__,
            "release_date": __release_date__.replace("T", " ")[:16] + " UTC",
            "schema_version": model.SCHEMA_VERSION,
            "current_user": session.get("user"),
            "request_path": request.path,
            "lang": i18n.current_lang(),
            "theme": i18n.current_theme(),
            "LANGUAGES": i18n.LANGUAGES,
        }

    def display_name(person, other=False):
        """Name in the UI's preferred script; ``other=True`` gives the secondary spelling (or '')."""
        native = i18n.prefer_native()
        if other:
            alt = model.join_name(person, not native)
            primary = model.join_name(person, native)
            return alt if alt and primary and alt != primary else ""
        return model.display_name(person, native, i18n.date_words())

    def surname_first(person):
        return model.surname_first(person, i18n.prefer_native(), i18n.date_words())

    def by_surname(people):
        native = i18n.prefer_native()
        return sorted(people, key=lambda p: model.surname_sort_key(p, native))

    def initials(person):
        if not (model.join_name(person) or model.join_name(person, True)):
            return "?"
        words = [w for w in display_name(person).replace("(", "").split() if w[:1].isalpha()]
        return "".join(w[0].upper() for w in words[:2]) or "·"

    settings = i18n.display_settings

    def life_label(living, deceased, sex):
        """'living' / 'deceased' (sex-agreed) as allowed by the life_status setting, else ''."""
        mode = settings()["life_status"]
        if deceased and mode != "none":
            return i18n.deceased_label(sex)
        return i18n.living_label(sex) if living and mode == "both" else ""

    # macros imported from _macros.html need these as globals, not context variables
    app.jinja_env.globals.update(
        _=i18n._, _n=i18n._n, living_label=i18n.living_label, life_label=life_label, settings=settings, status_label=i18n.status_label,
        csrf_token=auth.csrf_token, web_url=auth.web_url, referrer_url=auth.referrer_url,
        error_attrs=forms.error_attrs, error_text=forms.error_text, display_name=display_name, initials=initials,
        surname_first=surname_first, by_surname=by_surname, PICKER_SELECT_MAX=PICKER_SELECT_MAX,
        portrait_crop=model.portrait_crop, PORTRAIT_ZOOM_MAX=model.PORTRAIT_ZOOM_MAX,
        portrait_style=lambda p: model.portrait_style(p["crop"] if "crop" in p else model.portrait_crop(p)),
        display_date=lambda value: display_date(value, i18n.date_words()),
        event_of=model.event_of, EVENT_LABELS=model.EVENT_LABELS, SEX_LABELS=model.SEX_LABELS,
        PERSON_EVENT_TYPES=model.PERSON_EVENT_TYPES, FAMILY_EVENT_TYPES=model.FAMILY_EVENT_TYPES,
    )

    return app
