"""Media, the data page (GEDCOM import, exports, backup/restore), settings."""

import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template, request, session,
                   send_file, send_from_directory, url_for)

from . import __version__, data_repo, family_dates, gedcom, merge, model, report, report_formats, sync, tree_ops
from . import credentials as credentials_mod
from .auth import local_url
from .forms import clean, uploaded_file
from .i18n import _, current_lang, date_words, prefer_native
from .storage import SETTINGS, clean_settings, dumps, normalize_tree
from .validation import errors, validate_tree
from .views_people import get_or_404, load, name, remove_media_file, save, storage

bp = Blueprint("data", __name__)
log = logging.getLogger("mygentree.data")

ALLOWED_UPLOADS = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
    "webp": "image/webp", "pdf": "application/pdf",
}
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
SAMPLE_PATH = Path(__file__).resolve().parent / "sample_tree.json"


def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


# ---------- media ----------

@bp.post("/media/upload")
def media_upload():
    tree = load()
    owner_type, owner_id = request.form.get("owner_type"), request.form.get("owner_id", "")
    coll = {"person": "people", "family": "families"}.get(owner_type)
    if not coll:
        abort(400, "unknown owner type")
    owner = get_or_404(tree, coll, owner_id)
    file, ext = uploaded_file(request.files, ALLOWED_UPLOADS)
    media = model.new_media(path=f"{model.new_id()}.{ext}", mime_type=ALLOWED_UPLOADS[ext],
                            title=(request.form.get("title") or file.filename).strip()[:200])
    target = storage().media_path(media["path"])
    file.save(target)
    tree["media"][media["id"]] = media
    owner["media"].append(media["id"])
    save(tree)
    flash(_("File attached."))
    return redirect(local_url(request.form.get("back"), url_for("people.people_list")))


@bp.get("/media/<mid>/file")
def media_file(mid):
    tree = load()
    media = get_or_404(tree, "media", mid)
    try:
        storage().media_path(media["path"])
    except ValueError:
        abort(404)
    return send_from_directory(storage().media_dir, media["path"], mimetype=media["mime_type"] or None)


@bp.post("/media/<mid>/delete")
def media_delete(mid):
    tree = load()
    media = get_or_404(tree, "media", mid)
    tree_ops.delete_media(tree, mid)
    save(tree)
    remove_media_file(media)
    flash(_("File removed."))
    return redirect(local_url(request.form.get("back"), url_for("people.people_list")))


# ---------- GEDCOM ----------

@bp.route("/gedcom/import", methods=["GET", "POST"])
def gedcom_import():
    if request.method == "GET":
        return redirect(url_for("data.data_page", _anchor="import"))
    file = request.files.get("file")
    if not file or not file.filename:
        abort(400, _("No file selected."))
    raw = file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    try:
        result = gedcom.import_gedcom(text)
    except gedcom.GedcomError as exc:
        return render_template("gedcom_import.html", preview=None, error=str(exc)), 400
    token = model.new_id().replace("-", "")
    (storage().tmp_dir / f"import-{token}.ged").write_text(text, encoding="utf-8")
    existing = load()
    cross = gedcom.find_duplicates(result.tree, against=existing)
    return render_template("gedcom_import.html", preview=result, token=token, tree=result.tree,
                           existing=existing, cross_duplicates=cross, filename=file.filename)


@bp.post("/gedcom/import/<token>/apply")
def gedcom_apply(token):
    if not TOKEN_RE.match(token):
        abort(400, "bad token")
    path = storage().tmp_dir / f"import-{token}.ged"
    if not path.exists():
        abort(400, _("This import preview has expired. Upload the file again."))
    mode = request.form.get("mode")
    if mode not in ("replace", "add", "merge"):
        abort(400, "choose replace, add or merge")
    result = gedcom.import_gedcom(path.read_text(encoding="utf-8"))
    if mode == "merge":
        # parse once: GEDCOM import mints fresh IDs, the review steps need stable ones
        defaults = merge.suggest(load(), result.tree)[1]
        _write_merge_state(token, {"imported": result.tree, "matches": defaults, "warnings": len(result.warnings)})
        path.unlink(missing_ok=True)
        return redirect(url_for("data.merge_match", token=token))
    if mode == "replace":
        storage().backup("pre-import")
        tree = result.tree
    else:
        tree = gedcom.merge_into(load(), result.tree)
    problems = errors(validate_tree(tree))
    if problems:
        return _import_rejected(problems)
    save(tree)
    path.unlink(missing_ok=True)
    log.info("GEDCOM import applied: mode=%s people=%d families=%d", mode, len(result.tree["people"]),
             len(result.tree["families"]))
    return render_template("gedcom_result.html", result=result, mode=mode)


def _import_rejected(problems):
    return render_template("error.html", title=_("Import rejected"),
                           message=_("The imported data is inconsistent: {problems}", problems=_first_messages(problems))
                           + " " + _("Nothing was changed.")), 400


def _first_messages(problems):
    return "; ".join(p.message for p in problems[:10])


# ---------- merge an imported tree into the existing one ----------

def _merge_state_path(token):
    if not TOKEN_RE.match(token):
        abort(400, "bad token")
    return storage().tmp_dir / f"merge-{token}.json"


def _write_merge_state(token, state):
    _merge_state_path(token).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def _merge_state(token):
    path = _merge_state_path(token)
    if not path.exists():
        abort(400, _("This import preview has expired. Upload the file again."))
    return json.loads(path.read_text(encoding="utf-8"))


def _merge_pairs(state, existing):
    """[(imported person, existing person, differences)] for the confirmed matches."""
    imported = state["imported"]["people"]
    return [(imported[i], existing["people"][e], merge.differences(existing["people"][e], imported[i]))
            for i, e in state["matches"].items() if i in imported and e in existing["people"]]


@bp.route("/merge/<token>/match", methods=["GET", "POST"])
def merge_match(token):
    state, existing = _merge_state(token), load()
    imported = state["imported"]
    candidates, _defaults = merge.suggest(existing, imported)
    if request.method == "POST":
        matches = {}
        for pid, options in candidates.items():
            choice = request.form.get(f"m-{pid}", "")
            if choice and choice not in options:
                abort(400, "invalid match")
            if choice:
                matches[pid] = choice
        state["matches"] = matches
        _write_merge_state(token, state)
        return redirect(url_for("data.merge_resolve", token=token))
    rows = sorted(((imported["people"][pid], [existing["people"][e] for e in options])
                   for pid, options in candidates.items()), key=lambda r: tree_ops.sort_key_name(r[0]))
    return render_template("merge_match.html", token=token, rows=rows, matches=state["matches"],
                           imported=imported, unmatched=len(imported["people"]) - len(candidates))


@bp.get("/merge/<token>/resolve")
def merge_resolve(token):
    state, existing = _merge_state(token), load()
    pairs = _merge_pairs(state, existing)
    return render_template("merge_resolve.html", token=token, pairs=pairs, FIELDS=merge.FIELDS,
                           default_value=merge.default_value,
                           added=len(state["imported"]["people"]) - len(pairs))


@bp.post("/merge/<token>/apply")
def merge_apply(token):
    state, existing = _merge_state(token), load()
    values = {}
    for imp, _mine, diffs in _merge_pairs(state, existing):
        for field, _a, _b in diffs:
            key = f"f-{imp['id']}-{field}"
            if key not in request.form:
                continue
            value = clean(request.form[key], 20000 if field == "notes" else 200)
            if field == "sex" and value not in model.SEX_VALUES:
                abort(400, "invalid sex value")
            values[(imp["id"], field)] = value
    tree = merge.merge_trees(existing, state["imported"], state["matches"], values)
    problems = errors(validate_tree(tree))
    if problems:
        return _import_rejected(problems)
    storage().backup("pre-merge")
    save(tree)
    _merge_state_path(token).unlink(missing_ok=True)
    merged = len(_merge_pairs(state, existing))
    added = len(state["imported"]["people"]) - merged
    log.info("Tree merge applied: merged=%d added=%d families=%d", merged, added, len(state["imported"]["families"]))
    return render_template("merge_result.html", merged=merged, added=added)


# ---------- data page: import, exports and backup/restore in one place ----------

@bp.get("/data")
def data_page():
    st = storage()
    backups = [(p.name, p.stat().st_size) for p in st.list_backups()]
    rc = repo_config()
    base = _sync_base(rc)
    return render_template("data.html", people=tree_ops.search_people(load(), ""),
                           focus=request.args.get("focus", ""), scopes=report.SCOPES, fields=report.FIELDS,
                           default_fields=report.DEFAULT_FIELDS, formats=report_formats.FORMATS,
                           date_types=family_dates.EVENT_TYPES, default_date_types=family_dates.DEFAULT_EVENT_TYPES,
                           date_orders=family_dates.ORDERS, date_formats=family_dates.FORMATS,
                           backups=backups, limit_mb=current_app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
                           zip_limit_mb=current_app.config["MAX_ZIP_UNCOMPRESSED"] // (1024 * 1024),
                           data_repo=data_repo.display_url(rc["url"]) if rc["url"] else "",
                           data_repo_branch=rc["branch"], repo=rc, last_sync=base.get("time", ""),
                           saved_repo_url=data_repo.display_url(st.load_sync("config").get("url", "")),
                           token_path=credentials().path)


@bp.get("/export")
def export_page():
    return redirect(url_for("data.data_page", **request.args, _anchor="export"))


@bp.route("/gedcom/export", methods=["GET", "POST"])
def gedcom_export():
    if request.method == "GET":
        return redirect(url_for("data.data_page", **request.args, _anchor="export"))
    tree = load()
    scope = request.form.get("scope", "all")
    focus = request.form.get("focus", "")
    if scope not in ("all", "ancestors", "descendants"):
        abort(400, "bad scope")
    if scope != "all":
        get_or_404(tree, "people", focus)
    text = gedcom.export_gedcom(tree, scope, focus or None, app_version=__version__)
    return Response(text, mimetype="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="mygentree-{scope}-{_stamp()}.ged"'})


@bp.route("/report", methods=["GET", "POST"])
def report_export():
    if request.method == "GET":
        return redirect(url_for("data.data_page", **request.args, _anchor="export"))
    tree = load()
    form = request.form
    scope, fmt, focus = form.get("scope", "all"), form.get("format", "html"), form.get("focus", "")
    fields = form.getlist("fields")
    if scope not in report.SCOPES or fmt not in report_formats.FORMATS or not set(fields) <= set(report.FIELDS):
        abort(400, "bad report options")
    if scope != "all":
        get_or_404(tree, "people", focus)
    depth_text = form.get("depth", "").strip()
    if depth_text and not (depth_text.isdigit() and int(depth_text) <= report.MAX_DEPTH):
        abort(400, _("Generations must be a number from 0 to {n}.", n=report.MAX_DEPTH))
    built = report.build_report(tree, scope, focus or None, int(depth_text) if depth_text else None, fields,
                                t=_, native=prefer_native(), words=date_words(), lang=current_lang())
    try:
        body = report_formats.render(built, fmt, current_lang())
    except report_formats.FontMissing:
        abort(400, _("No Unicode TrueType font found for PDF; set PDF_FONT or choose another format."))
    ext, mime = report_formats.FORMATS[fmt]
    return Response(body, mimetype=mime,
                    headers={"Content-Disposition": f'attachment; filename="mygentree-report-{scope}-{_stamp()}.{ext}"'})


@bp.post("/export/dates")
def dates_export():
    tree = load()
    form = request.form
    scope, fmt, focus = form.get("scope", "all"), form.get("format", "txt"), form.get("focus", "")
    order, types = form.get("order", "chronological"), form.getlist("types")
    if (scope not in report.SCOPES or fmt not in family_dates.FORMATS or order not in family_dates.ORDERS
            or not types or not set(types) <= set(family_dates.EVENT_TYPES)):
        abort(400, "bad dates export options")
    if scope != "all":
        get_or_404(tree, "people", focus)
    dates = family_dates.collect(tree, scope, focus or None, types, order, t=_, native=prefer_native(),
                                 words=date_words())
    ext, mime = family_dates.FORMATS[fmt]
    return Response(family_dates.render(dates, fmt, t=_), mimetype=mime,
                    headers={"Content-Disposition": f'attachment; filename="mygentree-dates-{scope}-{_stamp()}.{ext}"'})


# ---------- backup / restore ----------

@bp.get("/backup")
def backup_page():
    return redirect(url_for("data.data_page", _anchor="backup"))


@bp.get("/backup/tree.json")
def download_json():
    tree = load()
    return Response(dumps(tree), mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="mygentree-{_stamp()}.json"'})


@bp.get("/backup/archive.zip")
def download_zip():
    st = storage()
    tree = load()
    tmp = tempfile.SpooledTemporaryFile(max_size=32 * 1024 * 1024)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("tree.json", dumps(tree))
        for folder in (st.media_dir, st.portrait_dir):
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    zf.write(path, f"{folder.name}/{path.name}")
    tmp.seek(0)
    return send_file(tmp, mimetype="application/zip", as_attachment=True,
                     download_name=f"mygentree-backup-{_stamp()}.zip")


def _validated_tree(data):
    try:
        tree = normalize_tree(json.loads(data))
    except (ValueError, TypeError) as exc:
        abort(400, _("Not a valid myGenTree JSON file: {err}", err=exc))
    problems = errors(validate_tree(tree))
    if problems:
        abort(400, _("The file is inconsistent: {problems}", problems=_first_messages(problems)))
    return tree


@bp.post("/backup/restore-json")
def restore_json():
    file = request.files.get("file")
    if not file or not file.filename:
        abort(400, _("No file selected."))
    try:
        text = file.read().decode("utf-8")
    except UnicodeDecodeError:
        abort(400, _("The file is not UTF-8 encoded."))
    tree = _validated_tree(text)
    storage().backup("pre-restore")
    save(tree)
    flash(_("Restored {people} people and {families} families from JSON.", people=len(tree["people"]), families=len(tree["families"])))
    return redirect(url_for("data.data_page", _anchor="backup"))


@bp.post("/backup/restore-zip")
def restore_zip():
    st = storage()
    file = request.files.get("file")
    if not file or not file.filename:
        abort(400, _("No file selected."))
    buf = io.BytesIO(file.read())
    try:
        zf = zipfile.ZipFile(buf)
    except zipfile.BadZipFile:
        abort(400, _("Not a ZIP archive."))
    total = 0
    media_members = []
    tree_member = None
    for info in zf.infolist():
        name = info.filename
        total += info.file_size
        if total > current_app.config["MAX_ZIP_UNCOMPRESSED"]:
            abort(400, _("Archive uncompressed size exceeds the configured limit."))
        if info.is_dir():
            continue
        if name == "tree.json":
            tree_member = info
        elif name.startswith(("media/", "portraits/")) and _safe_member_name(name.split("/", 1)[1]):
            media_members.append(info)
        else:
            abort(400, _("Unsafe or unexpected entry in archive: {name}", name=repr(name)))
    if tree_member is None:
        abort(400, _("Archive does not contain tree.json."))
    try:
        tree = _validated_tree(zf.read(tree_member).decode("utf-8"))
    except UnicodeDecodeError:
        abort(400, _("The file is not UTF-8 encoded."))
    st.backup("pre-restore")
    for info in media_members:
        folder, member = info.filename.split("/", 1)
        target = st.media_path(member) if folder == "media" else st.portrait_path(member)
        with zf.open(info) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
    save(tree)
    flash(_("Restored {people} people, {families} families and {media} media files.", people=len(tree["people"]), families=len(tree["families"]), media=len(media_members)))
    return redirect(url_for("data.data_page", _anchor="backup"))


@bp.post("/backup/pull-repo")
def pull_repo():
    """Replace the tree (plus portraits, media and display settings) with the data repository's copy."""
    rc = repo_config()
    if not rc["url"]:
        abort(404)
    st = storage()
    with tempfile.TemporaryDirectory(dir=st.tmp_dir) as tmp:
        repo = Path(tmp) / "repo"
        try:
            data_repo.clone(rc["url"], repo, rc["branch"], **_repo_auth(rc))
        except data_repo.DataRepoError as exc:
            log.warning("pull from data repository failed: %s", exc)
            abort(400, _("Could not pull from the data repository: {err}", err=exc))
        tree_path = repo / "tree.json"
        if not tree_path.is_file() or tree_path.is_symlink():
            abort(400, _("The data repository does not contain tree.json."))
        try:
            tree = _validated_tree(tree_path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            abort(400, _("The file is not UTF-8 encoded."))
        files = [(folder, path) for folder in ("media", "portraits") if (repo / folder).is_dir()
                 for path in sorted((repo / folder).iterdir())
                 if path.is_file() and not path.is_symlink() and _safe_member_name(path.name)]
        st.backup("pre-pull")
        for folder, path in files:
            shutil.copyfile(path, st.media_path(path.name) if folder == "media" else st.portrait_path(path.name))
        settings = _repo_settings(repo)
        if settings is not None:
            st.save_settings(settings)
        save(tree)
    log.info("pulled the tree from the data repository %s", data_repo.display_url(rc["url"]))
    flash(_("Pulled {people} people, {families} families and {media} files from the data repository.",
            people=len(tree["people"]), families=len(tree["families"]), media=len(files)))
    return redirect(url_for("data.data_page", _anchor="backup"))


# ---------- sync with the data repository ----------

_sync_lock = threading.Lock()


def credentials():
    return current_app.extensions["credentials"]


def saved_repo():
    """The repository saved on the Data page, its token moved out of the data folder if it is still there."""
    st = storage()
    saved = st.load_sync("config")
    if saved.get("url") and ("token" in saved or credentials_mod.split_url(saved["url"])[2]):
        url, user, password = credentials_mod.split_url(saved["url"])
        token = saved.pop("token", "") or password
        if user and user != data_repo.TOKEN_USERNAME and not saved.get("username"):
            saved["username"] = user
        if token:
            credentials().set(url, token)
        saved["url"] = url
        st.save_sync("config", saved)
        log.info("moved the access token for %s to %s", url, credentials().path)
    return saved


def repo_config():
    """The data repository: as saved on the Data page, otherwise from the DATA_REPO_* variables."""
    saved, cfg = saved_repo(), current_app.config
    if saved.get("url"):
        rc = {"url": saved["url"], "branch": saved.get("branch", ""), "username": saved.get("username", ""),
              "password": credentials().get(saved["url"]), "source": "page"}
    else:
        rc = {"url": cfg.get("DATA_REPO_URL", ""), "branch": cfg.get("DATA_REPO_BRANCH", ""),
              "username": cfg.get("DATA_REPO_USERNAME", ""), "password": cfg.get("DATA_REPO_PASSWORD", ""),
              "source": "env" if cfg.get("DATA_REPO_URL") else ""}
    rc["ssh_key"] = cfg.get("DATA_REPO_SSH_KEY", "")
    return rc


def _repo_auth(rc):
    return {"ssh_key": rc["ssh_key"], "username": rc["username"], "password": rc["password"]}


def _sync_base(rc):
    """The copy of the last sync with this repository and branch, or {}."""
    base = storage().load_sync("base")
    if not rc["url"] or base.get("url") != data_repo.display_url(rc["url"]) or base.get("branch") != rc["branch"]:
        return {}
    return base


def _repo_settings(repo):
    path = repo / "settings.json"
    if not path.is_file() or path.is_symlink():
        return None
    try:
        return clean_settings(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, UnicodeDecodeError):
        return None


@bp.post("/sync/settings")
def sync_settings():
    st, store = storage(), credentials()
    saved = saved_repo()
    url = request.form.get("url", "").strip()
    if not url or url.startswith("-") or any(ch.isspace() for ch in url):
        abort(400, _("Enter the address of the repository, e.g. https://github.com/you/family-tree.git"))
    username = request.form.get("username", "").strip()
    url, url_user, url_password = credentials_mod.split_url(url)  # a token pasted into the address is kept apart
    if url_user and url_user != data_repo.TOKEN_USERNAME and not username:
        username = url_user
    token = request.form.get("token", "").strip() or url_password
    if not token and data_repo.same_host(url, saved.get("url", "")):
        token = store.get(saved["url"])  # never send a saved token to a different server
    if saved.get("url"):
        store.delete(saved["url"])
    store.set(url, token)
    st.save_sync("config", {"url": url, "branch": request.form.get("branch", "").strip(), "username": username})
    log.info("data repository set to %s", data_repo.display_url(url))
    flash(_("Repository settings saved. Click “Sync now” to synchronize."))
    return redirect(url_for("data.data_page", _anchor="sync"))


@bp.post("/sync/disconnect")
def sync_disconnect():
    saved = saved_repo()
    if saved.get("url"):
        credentials().delete(saved["url"])
    storage().clear_sync()
    flash(_("The repository settings and the saved access token were removed from this installation."))
    return redirect(url_for("data.data_page", _anchor="sync"))


@bp.post("/sync")
def sync_repo():
    """Merge this tree with the repository's copy, upload the result and keep it here too."""
    rc = repo_config()
    if not rc["url"]:
        abort(404)
    if not _sync_lock.acquire(blocking=False):
        flash(_("A sync is already running. Try again in a minute."))
        return redirect(url_for("data.data_page", _anchor="sync"))
    try:
        return _sync(rc)
    finally:
        _sync_lock.release()


def _sync(rc):
    st = storage()
    choices = {key[7:]: value for key, value in request.form.items()
               if key.startswith("choice-") and value in ("local", "remote")}
    with tempfile.TemporaryDirectory(dir=st.tmp_dir) as tmp:
        repo = Path(tmp) / "repo"
        try:
            branch, head = data_repo.checkout(rc["url"], repo, rc["branch"], **_repo_auth(rc))
        except data_repo.DataRepoError as exc:
            log.warning("sync: cannot fetch the data repository: %s", exc)
            abort(400, _("Could not connect to the data repository: {err}", err=exc))

        local = {"tree": load(), "settings": st.load_settings()}
        tree_path = repo / "tree.json"
        remote_tree = None
        if tree_path.is_file() and not tree_path.is_symlink():
            try:
                remote_tree = _validated_tree(tree_path.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                abort(400, _("The file is not UTF-8 encoded."))
        remote_settings = _repo_settings(repo)
        base = _sync_base(rc)
        try:
            base_doc = {"tree": normalize_tree(base["tree"]), "settings": clean_settings(base["settings"])}
        except (KeyError, TypeError, ValueError):  # first sync: the display settings of the copy with a tree win
            base_doc = {"tree": model.empty_tree(),
                        "settings": local["settings"] if not local["tree"]["people"] else remote_settings or local["settings"]}
        # a repository without tree.json (new, or a different layout) is treated as unchanged, never as "everything deleted"
        remote = {"tree": remote_tree or base_doc["tree"], "settings": remote_settings or base_doc["settings"]}

        merged, conflicts = sync.merge(base_doc, local, remote, choices)
        if any(c.id not in choices for c in conflicts):
            return render_template("sync_conflicts.html", groups=_conflict_groups(conflicts, local, remote),
                                   repo=data_repo.display_url(rc["url"]))
        tree, settings = normalize_tree(merged["tree"]), clean_settings(merged["settings"])
        problems = errors(validate_tree(tree))
        if problems:
            abort(400, _("The combined tree would be inconsistent ({problems}). Nothing was changed; correct it in one of the copies and sync again.",
                         problems=_first_messages(problems)))
        to_local = _sync_files(st, repo, tree)
        (repo / "tree.json").write_text(dumps(tree), encoding="utf-8")
        (repo / "settings.json").write_text(dumps(settings), encoding="utf-8")
        message = f"Update family tree: {len(tree['people'])} people, {len(tree['families'])} families"
        try:
            commit = data_repo.commit_and_push(repo, rc["url"], branch, message, session.get("user") or "myGenTree",
                                               **_repo_auth(rc)) or head
        except data_repo.PushRejected:
            abort(400, _("Someone changed the repository while this sync was running. Nothing was changed here; click “Sync now” again."))
        except data_repo.DataRepoError as exc:
            log.warning("sync: cannot push to the data repository: %s", exc)
            abort(400, _("Could not upload to the data repository: {err}. Check that the access token is allowed to write to it.", err=exc))
        for src, dest in to_local:
            shutil.copyfile(src, dest)

    received, sent = sync.changed_records(local["tree"], tree), sync.changed_records(remote["tree"], tree)
    pushed = tree
    current = load()
    if current != local["tree"]:  # edited while syncing: keep those edits on top of the synced tree
        tree = normalize_tree(sync.merge({"tree": local["tree"]}, {"tree": current}, {"tree": tree})[0]["tree"])
    if tree != current:
        st.backup("pre-sync")
        save(tree)
    if settings != st.load_settings():
        st.save_settings(settings)
    st.save_sync("base", {"url": data_repo.display_url(rc["url"]), "branch": rc["branch"], "commit": commit,
                          "time": datetime.now().strftime("%Y-%m-%d %H:%M"), "tree": pushed, "settings": settings})
    log.info("synced with the data repository %s: %d records received, %d sent", data_repo.display_url(rc["url"]), received, sent)
    if received or sent or settings != local["settings"]:
        flash(_("Synchronized: {received} records updated here, {sent} sent to the repository.", received=received, sent=sent))
    else:
        flash(_("Everything was already in sync."))
    return redirect(url_for("data.data_page", _anchor="sync"))


def _sync_files(st, repo, tree):
    """Make the repository's portraits/ and media/ hold exactly the files the tree uses (this copy's
    file wins when both have one); returns (repository file, local path) pairs missing here."""
    needed = {("portraits", p["portrait"]) for p in tree["people"].values() if p["portrait"]}
    needed |= {("media", m["path"]) for m in tree["media"].values() if m["path"]}
    for folder in ("portraits", "media"):
        (repo / folder).mkdir(exist_ok=True)
        for path in (repo / folder).iterdir():
            if (folder, path.name) in needed and path.is_file() and not path.is_symlink():
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    to_local = []
    for folder, filename in sorted(needed):
        try:
            mine = st.portrait_path(filename) if folder == "portraits" else st.media_path(filename)
        except ValueError:
            continue
        theirs = repo / folder / filename
        if mine.is_file():
            shutil.copyfile(mine, theirs)
        elif theirs.is_file():
            to_local.append((theirs, mine))
    return to_local


SYNC_FIELD_LABELS = {
    **dict(f for f in merge.FIELDS if "." not in f[0]),
    "alternative_names": "Other names", "events": "Events", "media": "Files", "portrait": "Portrait",
    "portrait_crop": "Portrait", "living": "Living", "partners": "Partners", "children": "Children",
    "title": "Title", "path": "File", "mime_type": "Type", "relation": "Relation", "date": "Date", "place": "Place",
    "description": "Description", "type": "Type", "gedcom_id": "GEDCOM", "gedcom_extra": "GEDCOM",
    "gedcom_unknown_records": "GEDCOM", "start_person": "Start person (the tree opens on them)",
    "life_status": "Life status on profiles, lists and tree cards", "date_format": "Date format",
}


def _conflict_groups(conflicts, local, remote):
    """Conflicts for the page: [(record label, [(id, field label, this copy's value, repository's value, choice)])]."""
    groups = {}
    for c in conflicts:
        record, field = _describe(c.path, local, remote)
        groups.setdefault(record, []).append((c.id, field, _shown(c.path, c.local), _shown(c.path, c.remote), c.choice))
    return list(groups.items())


def _record(local, remote, coll, rid):
    return local["tree"][coll].get(rid) or remote["tree"][coll].get(rid) or {}


def _record_label(local, remote, coll, rid):
    rec = _record(local, remote, coll, rid)
    if coll == "people":
        return name(rec) if rec else rid
    if coll == "families":
        partners = [name(_record(local, remote, "people", p)) for p in rec.get("partners", [])]
        return _("Family") + (": " + " + ".join(partners) if partners else "")
    return _("File") + ": " + (rec.get("title") or rec.get("path") or rid)


def _describe(path, local, remote):
    if path[0] == "settings":
        return _("Settings"), _(SYNC_FIELD_LABELS.get(path[1], path[1]))
    if len(path) < 3:
        return _("Tree options"), _(SYNC_FIELD_LABELS.get(path[-1], path[-1]))
    coll, rid, rest = path[1], path[2], path[3:]
    words = []
    for i, part in enumerate(rest):
        if i and rest[i - 1] == "events":
            words.append(_(model.EVENT_LABELS[part]) if part in model.EVENT_LABELS else _("Event"))
        elif i and rest[i - 1] == "children":
            words.append(_record_label(local, remote, "people", part))
        elif not part.startswith("="):
            words.append(_(SYNC_FIELD_LABELS.get(part, part)))
    return _record_label(local, remote, coll, rid), " · ".join(words) or _("Whole record")


def _shown(path, value):
    if value is None:
        return _("(removed)")
    if isinstance(value, bool):
        return _("yes") if value else _("no")
    if isinstance(value, str):
        if not value.strip():
            return _("(empty)")
        return _(model.SEX_LABELS[value]) if path[-1] == "sex" and value in model.SEX_LABELS else value
    if isinstance(value, dict) and len(path) == 3:
        return _("kept, with changes")
    if isinstance(value, dict) and "type" in value:
        return ", ".join(v for v in (value.get("date"), value.get("place"), value.get("description")) if v) or _("(empty)")
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return ", ".join(value) or _("(empty)")
    return json.dumps(value, ensure_ascii=False)


def _safe_member_name(name):
    return bool(name) and "/" not in name and "\\" not in name and name not in (".", "..") and not name.startswith(".")


# ---------- settings ----------

@bp.get("/settings")
def settings():
    tree = load()
    issues = validate_tree(tree, storage().media_dir, storage().portrait_dir)
    return render_template("settings.html", tree=tree, issues=issues, sample_available=SAMPLE_PATH.exists(),
                           data_dir=str(storage().data_dir), config=current_app.config,
                           data_dir_env=bool(os.environ.get("DATA_DIR")),
                           people=tree_ops.search_people(tree, ""), life_status_modes=SETTINGS["life_status"][0],
                           date_formats=SETTINGS["date_format"][0])


@bp.post("/settings")
def save_settings():
    """Tree-wide options: the start person (stored in the tree) and display settings (settings.json)."""
    life_status = request.form.get("life_status", "")
    date_format = request.form.get("date_format", "")
    start = request.form.get("start_person", "")
    if life_status not in SETTINGS["life_status"][0]:
        abort(400, "bad life_status")
    if date_format not in SETTINGS["date_format"][0]:
        abort(400, "bad date_format")
    tree = load()
    if start:
        get_or_404(tree, "people", start)
    if tree["start_person"] != start:
        tree["start_person"] = start
        save(tree)
    storage().save_settings({**storage().load_settings(), "life_status": life_status, "date_format": date_format})
    flash(_("Settings saved."))
    return redirect(url_for("data.settings"))


@bp.post("/settings/data-dir")
def change_data_dir():
    """Desktop app only: open the tree in another folder and remember it for later starts."""
    if not current_app.config.get("DESKTOP_TOKEN"):
        abort(404)
    from . import desktop

    raw = request.form.get("data_dir", "").strip()
    folder = Path(raw).expanduser()
    if not raw or not folder.is_absolute():
        flash(_("Enter the full path of a folder."))
    elif folder.is_file():
        flash(_("{path} is a file; choose the folder that holds tree.json.", path=folder))
    else:
        try:
            desktop.switch_data_dir(current_app, folder)
        except OSError as e:
            flash(_("Cannot use {path}: {error}", path=folder, error=e.strerror or e))
        else:
            if storage().tree_path.exists():
                flash(_("Now using the tree in {path}.", path=storage().data_dir))
            else:
                flash(_("Now using {path}; it holds no tree yet, so you start with an empty one.", path=storage().data_dir))
    return redirect(url_for("data.settings"))


@bp.post("/settings/load-sample")
def load_sample():
    if not SAMPLE_PATH.exists():
        abort(404)
    tree = _validated_tree(SAMPLE_PATH.read_text(encoding="utf-8"))
    storage().backup("pre-sample")
    save(tree)
    flash(_("Sample tree loaded. Your previous tree was backed up."))
    return redirect(url_for("people.people_list"))
