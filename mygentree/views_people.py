"""Dashboard (people register), tree, people, families."""

import copy
import filecmp
import re
import shutil

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)

from . import dates, forms, i18n, merge, model, tree_ops
from .auth import local_url
from .i18n import _
from .storage import extension
from .dates import parse_date
from .validation import errors, validate_tree

bp = Blueprint("people", __name__)

DEFAULT_DEPTH, MAX_DEPTH = 3, 8
PORTRAIT_TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp"}


def storage():
    return current_app.extensions["storage"]


def load():
    return storage().load()


def name(person):
    return model.display_name(person, i18n.prefer_native(), i18n.date_words())


def save(tree):
    storage().save(tree)


def get_or_404(tree, coll, rid):
    rec = tree[coll].get(rid)
    if rec is None:
        abort(404)
    return rec


def stored_file(folder, filename):
    """Path of ``filename`` in the "media" or "portraits" folder, or None for an unsafe name."""
    try:
        return storage().path_in(folder, filename)
    except ValueError:
        return None


def release_portrait_file(tree, filename, undo):
    """Remove portrait file ``filename`` (into ``undo``'s snapshot) unless someone in ``tree`` still uses
    it (shared group photos)."""
    if filename and not tree_ops.portrait_users(tree, filename):
        undo.keep("portraits", filename)


def remove_portrait(tree, person, undo):
    """Drop the person's main portrait; its file goes too when nobody else uses it."""
    filename = person["portrait"]
    person["portrait"], person["portrait_crop"] = "", {}
    release_portrait_file(tree, filename, undo)


def remove_media_file(media, undo):
    undo.keep("media", media["path"])


def saved_with_undo(tree, undo, message, back):
    """Save after a destructive action and flash ``message`` with an Undo button (base.html)."""
    save(tree)
    flash(message, "undo:" + undo.finish(message, back))


def sync_portrait_names(tree, person):
    """Keep the portrait files only this person uses named after their current name and birth date."""
    st = storage()
    stem = model.portrait_stem(person)

    def renamed(current):
        ext = current.rsplit(".", 1)[-1]
        if re.fullmatch(rf"{re.escape(stem)}(-\d+)?\.{re.escape(ext)}", current) or \
                [p["id"] for p in tree_ops.portrait_users(tree, current)] != [person["id"]]:
            return current
        old = stored_file("portraits", current)
        if not old or not old.exists():
            return current
        new_name = st.free_portrait_name(stem, ext)
        old.rename(st.portrait_path(new_name))
        return new_name

    if person["portrait"]:
        person["portrait"] = renamed(person["portrait"])
    for photo in person["photos"]:
        photo["file"] = renamed(photo["file"])


def depth_arg(default=DEFAULT_DEPTH):
    try:
        return max(0, min(MAX_DEPTH, int(request.args.get("depth", default))))
    except ValueError:
        return default


# ---------- dashboard & tree ----------

def default_focus(tree):
    """The chosen start person, else a named person with descendants but no recorded parents (a root ancestor)."""
    if tree["start_person"] in tree["people"]:
        return tree["start_person"]
    people = tree_ops.search_people(tree, "")
    with_parents, with_children = set(), set()
    for f in tree["families"].values():
        if f["partners"] and f["children"]:
            with_parents.update(c["person_id"] for c in f["children"])
            with_children.update(f["partners"])
    roots = [p for p in people if p["surname"] and p["id"] not in with_parents and p["id"] in with_children]
    if roots:
        roots.sort(key=lambda p: parse_date((model.event_of(p, "BIRT") or {}).get("date", "")).sort_key())
    return (roots or people)[0]["id"]


@bp.get("/")
def home():
    """Start page: the tree of the start person (Settings), or the people register while it is empty."""
    return tree_view() if load()["people"] else people_list()


@bp.get("/overview")
def dashboard():
    """The overview now lives on the people page."""
    return redirect(url_for("people.people_list", **request.args))


def tree_data(tree, focus_id, mode, depth):
    native, words = i18n.prefer_native(), i18n.date_words()
    if mode == "pedigree":
        return tree_ops.pedigree(tree, focus_id, depth, native, words)
    data = tree_ops.descendants(tree, focus_id, depth, native, words)
    if mode == "both":
        data["parents"] = tree_ops.pedigree(tree, focus_id, depth, native, words)["parents"]
    return data


@bp.get("/tree")
def tree_view():
    tree = load()
    focus_id = request.args.get("focus")
    if not focus_id or focus_id not in tree["people"]:
        if not tree["people"]:
            return render_template("tree.html", tree=tree, focus=None, data=None, depth=MAX_DEPTH)
        focus_id = default_focus(tree)
    depth = depth_arg(MAX_DEPTH)  # the whole family is sent; the browser folds large branches
    data = tree_data(tree, focus_id, "both", depth)
    data["graph"] = tree_ops.family_graph(tree, focus_id, depth, i18n.prefer_native(), i18n.date_words())
    return render_template("tree.html", tree=tree, focus=tree["people"][focus_id], data=data, depth=depth,
                           max_depth=MAX_DEPTH)


@bp.get("/api/tree.json")
def tree_json():
    tree = load()
    focus_id = request.args.get("focus", "")
    get_or_404(tree, "people", focus_id)
    mode = request.args.get("mode", "pedigree")
    return jsonify(tree_data(tree, focus_id, mode, depth_arg()))


PICK_LIMIT = 50
PEOPLE_PAGE = 100


@bp.get("/api/people")
def people_json():
    """People matching ``q`` for the person picker, at most ``limit`` (capped), without ``exclude``."""
    tree = load()
    try:
        limit = min(max(int(request.args.get("limit", 20)), 1), PICK_LIMIT)
    except ValueError:
        limit = 20
    exclude = request.args.get("exclude", "")
    native, words = i18n.prefer_native(), i18n.date_words()
    out = []
    for p in tree_ops.search_people(tree, request.args.get("q", "")):
        if p["id"] == exclude:
            continue
        item = tree_ops.pick_summary(tree, p["id"], native, words)
        item["portrait"] = url_for("people.portrait_file", pid=p["id"]) if item["portrait"] else ""
        item["style"] = model.portrait_style(item.pop("crop"))
        out.append(item)
        if len(out) == limit:
            break
    return jsonify(out)


@bp.get("/api/date")
def date_json():
    """How a typed date is understood: its GEDCOM form (as it will be saved), kind and a sentence to show."""
    gedcom = dates.normalize(request.args.get("text", "")[:100]).strip()
    parsed = parse_date(gedcom)
    if parsed.kind == "invalid":
        text = _("⚠ Not a recognised date; it will be kept as typed.")
    elif parsed.kind == "phrase":
        text = _("A free phrase, kept as typed.")
    elif parsed.kind == "about":
        text = "≈ " + parsed.dates[0].display(i18n.date_words())
    else:
        text = parsed.display(i18n.date_words())
    return jsonify(gedcom=gedcom, kind=parsed.kind, text=text)


# ---------- people ----------

@bp.get("/people")
def people_list():
    """The register: overview figures, search, the list of people and the most common surnames."""
    tree = load()
    q = request.args.get("q", "")
    sort = request.args.get("sort") if request.args.get("sort") in tree_ops.PEOPLE_SORTS else "name"
    descending = request.args.get("dir") == "desc"
    filters = [f for f in tree_ops.PEOPLE_FILTERS if f in request.args.getlist("f")]
    show_all = bool(request.args.get("all"))
    people = tree_ops.list_people(tree, q, sort, descending, filters)
    pages = max(1, -(-len(people) // PEOPLE_PAGE))
    page = 1 if show_all else min(max(request.args.get("page", 1, type=int) or 1, 1), pages)
    shown = people if show_all else people[(page - 1) * PEOPLE_PAGE:page * PEOPLE_PAGE]
    summaries = [tree_ops.person_summary(tree, p["id"], i18n.prefer_native(), i18n.date_words()) for p in shown]
    issues = validate_tree(tree, storage().media_dir, storage().portrait_dir)
    surnames = {}
    for p in tree["people"].values():
        if p["surname"]:
            surnames[p["surname"]] = surnames.get(p["surname"], 0) + 1

    def list_url(**changes):
        """This list's URL with ``changes`` applied (``None`` drops a parameter); paging restarts."""
        args = {"q": q or None, "sort": sort if sort != "name" else None, "dir": "desc" if descending else None,
                "f": filters or None, "all": 1 if show_all else None}
        args.update(changes)
        return url_for("people.people_list", **{k: v for k, v in args.items() if v})

    return render_template("people.html", tree=tree, people=summaries, q=q, total=len(tree["people"]),
                           matched=len(people), sort=sort, descending=descending, filters=filters,
                           page=page, pages=pages, show_all=show_all, list_url=list_url,
                           filter_names=tree_ops.PEOPLE_FILTERS,
                           issue_count=len(issues), error_count=len(errors(issues)),
                           surnames=sorted(surnames.items(), key=lambda x: (-x[1], x[0]))[:30],
                           focus_id=default_focus(tree) if tree["people"] else None)


@bp.route("/people/new", methods=["GET", "POST"])
def person_new():
    tree = load()
    person = model.new_person()
    if request.method == "POST":
        try:
            forms.apply_person_form(person, request.form)
            check_duplicates(tree, person, request.form)
        except forms.FormError as exc:
            forms.show_errors(exc)
            return render_template("person_edit.html", person=person, tree=tree), 422
        except PossibleDuplicates as exc:
            g.duplicates = exc.matches
            return render_template("person_edit.html", person=person, tree=tree)
        tree["people"][person["id"]] = person
        save(tree)
        flash(_("Person created."))
        return redirect(url_for("people.person_view", pid=person["id"]))
    return render_template("person_edit.html", person=person, tree=tree)


@bp.get("/people/<pid>")
def person_view(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    return _render_profile(tree, person, editing=bool(request.args.get("edit")), back=local_url(request.args.get("back"), ""))


def _render_profile(tree, person, editing=False, back="", **extra):
    """The profile page; ``extra`` reopens a failed form (``dirty``, ``form_person``, ``relate_open``, ``relate_values``)."""
    pid = person["id"]
    parents = [(tree["people"][p], rel) for p, rel in tree_ops.parents_of(tree, pid) if p in tree["people"]]

    def child_patronymic_hint(father):
        """Placeholder for a new child's patronymic, e.g. "Юрьевич / Юрьевна"; '' without a known father."""
        return " / ".join(model.patronymic_hints(father).values())

    unions = []
    for fam in tree_ops.families_as_partner(tree, pid):
        partner_ids = [x for x in fam["partners"] if x != pid and x in tree["people"]]
        partner = tree["people"][partner_ids[0]] if partner_ids else None
        unions.append({
            "family": fam,
            "partner": partner,
            "patronymic_hint": child_patronymic_hint(person if person["sex"] == "M" else partner),
            "children": [(tree["people"][c["person_id"]], c["relation"]) for c in fam["children"]
                         if c["person_id"] in tree["people"]],
        })
    siblings = {}
    for fam in tree_ops.families_as_child(tree, pid):
        for c in fam["children"]:
            if c["person_id"] != pid and c["person_id"] in tree["people"]:
                siblings[c["person_id"]] = tree["people"][c["person_id"]]
    media, missing_media = _attachments(tree, person)
    others = [p for p in tree_ops.search_people(tree, "") if p["id"] != pid]
    photos = model.photo_files(person)
    users = {}  # picture -> names of the other people it is used for
    for p in others:
        for filename in model.photo_files(p):
            users.setdefault(filename, []).append(name(p))
    pictures = sorted(((f, names) for f, names in users.items() if f not in photos and _portrait_file(f)),
                      key=lambda item: (-len(item[1]), item[0]))
    events = sorted(person["events"], key=lambda e: parse_date(e["date"]).sort_key())
    return render_template("person.html", person=person, tree=tree, parents=parents, unions=unions,
                           siblings=list(siblings.values()), media=media, missing_media=missing_media, others=others, events=events,
                           photos=photos, photo_users=users, pictures=pictures,
                           child_families=tree_ops.families_as_child(tree, pid),
                           child_patronymic_hint=child_patronymic_hint(person),
                           editing=editing, back=back, patronymic_hint=model.patronymic_hints(tree_ops.father_of(tree, pid)),
                           **extra)


@bp.route("/people/<pid>/edit", methods=["GET", "POST"])
def person_edit(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    if request.method == "POST":
        draft = copy.deepcopy(person)
        try:
            forms.apply_person_form(draft, request.form)
        except forms.FormError as exc:
            # the page keeps showing the saved record; only the details form shows the rejected input
            forms.show_errors(exc)
            return _render_profile(tree, person, editing=True, back=local_url(request.form.get("back"), ""),
                                   dirty=True, form_person=draft), 422
        person.update(draft)
        sync_portrait_names(tree, person)
        save(tree)
        flash(_("Person saved."))
        return redirect(local_url(request.form.get("back"), url_for("people.person_view", pid=pid)))
    # viewing and editing share the profile page; this URL opens it in edit mode
    back = local_url(request.args.get("back"), "")
    return redirect(url_for("people.person_view", pid=pid, edit=1, **({"back": back} if back else {})))


@bp.route("/people/<pid>/delete", methods=["GET", "POST"])
def person_delete(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    if request.method == "POST":
        undo = storage().undo_snapshot()
        orphaned_media = tree_ops.delete_person(tree, pid)
        for filename in model.photo_files(person):
            release_portrait_file(tree, filename, undo)
        for media in orphaned_media:
            remove_media_file(media, undo)
        saved_with_undo(tree, undo, _("Deleted {name}.", name=name(person)), url_for("people.person_view", pid=pid))
        return redirect(local_url(request.args.get("back"), url_for("people.people_list")))
    affected = len(tree_ops.families_as_partner(tree, pid)) + len(tree_ops.families_as_child(tree, pid))
    return render_template("confirm_delete.html", title=_("Delete {name}?", name=name(person)),
                           details=_("This removes the person and their links in {n} unions. Events, notes and media attached to the person are deleted too.", n=affected),
                           back=local_url(request.args.get("back"), url_for("people.person_view", pid=pid)))


@bp.post("/people/<pid>/portrait")
def portrait_upload(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    file, ext = forms.uploaded_file(request.files, PORTRAIT_TYPES)
    return _new_portrait(tree, person, ext, file.save)


def _new_portrait(tree, person, ext, write):
    """Make a new picture (written by ``write(path)``) the main portrait; the old one is kept as a photo."""
    _make_main(person, _store_picture(tree, person, ext, write))
    save(tree)
    flash(_("Portrait saved."))
    return redirect(url_for("people.person_view", pid=person["id"]))


def _store_picture(tree, person, ext, write):
    """Name of a new picture in portraits/: ``write(path)`` fills ``<name stem>.<ext>``, but when the tree
    already uses a file with the same content (a group photo uploaded for each person on it) that one is
    kept instead, so every picture is stored once."""
    st = storage()
    filename = st.free_portrait_name(model.portrait_stem(person), ext)
    path = st.portrait_path(filename)
    write(path)
    for used in sorted({f for p in tree["people"].values() for f in model.photo_files(p)}):
        existing = _portrait_file(used)
        if existing and filecmp.cmp(existing, path, shallow=False):
            path.unlink()
            return used
    return filename


def _make_main(person, filename):
    """Make ``filename`` the main portrait. The previous main portrait stays among the other photos;
    each photo keeps its own circle position, so switching back and forth loses nothing."""
    if person["portrait"] == filename:
        return
    kept = next((ph for ph in person["photos"] if ph["file"] == filename), None)
    photos = [ph for ph in person["photos"] if ph["file"] != filename]
    if person["portrait"]:
        photos.insert(0, {"file": person["portrait"], "crop": person["portrait_crop"]})
    person["photos"], person["portrait"] = photos, filename
    person["portrait_crop"] = kept["crop"] if kept else {}
    person["portrait_crop"] = model.portrait_crop(person) or {}


def _portrait_file(filename):
    """Path of a file in portraits/ if it exists, else None."""
    path = stored_file("portraits", filename)
    return path if path and path.is_file() else None


@bp.post("/people/<pid>/photos")
def photo_upload(pid):
    """Keep another photo of the person; it becomes the portrait only when there is none yet."""
    tree = load()
    person = get_or_404(tree, "people", pid)
    file, ext = forms.uploaded_file(request.files, PORTRAIT_TYPES)
    filename = _store_picture(tree, person, ext, file.save)
    if not person["portrait"]:
        _make_main(person, filename)
    elif filename not in model.photo_files(person):
        person["photos"].append({"file": filename, "crop": {}})
    save(tree)
    flash(_("Photo added."))
    return redirect(url_for("people.person_view", pid=pid))


def _own_photo(person, filename):
    if filename not in model.photo_files(person):
        abort(400, _("This is not one of the person's photos."))
    return filename


@bp.post("/people/<pid>/photos/main")
def photo_main(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    _make_main(person, _own_photo(person, request.form.get("file", "")))
    save(tree)
    flash(_("Main portrait changed."))
    return redirect(url_for("people.person_view", pid=pid))


@bp.post("/people/<pid>/photos/delete")
def photo_delete(pid):
    """Remove one photo from the person; the file is deleted once nobody uses it."""
    tree = load()
    person = get_or_404(tree, "people", pid)
    filename = _own_photo(person, request.form.get("file", ""))
    undo = storage().undo_snapshot()
    if filename == person["portrait"]:
        remove_portrait(tree, person, undo)
    else:
        person["photos"] = [ph for ph in person["photos"] if ph["file"] != filename]
        release_portrait_file(tree, filename, undo)
    saved_with_undo(tree, undo, _("Photo removed."), url_for("people.person_view", pid=pid))
    return redirect(url_for("people.person_view", pid=pid))


@bp.post("/people/<pid>/portrait/reuse")
def portrait_reuse(pid):
    """Make a picture already used for someone else (e.g. a group photo) this person's portrait too,
    then open the editor to place their own circle on it."""
    tree = load()
    person = get_or_404(tree, "people", pid)
    filename = request.form.get("file", "")
    if not tree_ops.portrait_users(tree, filename) or not _portrait_file(filename):
        abort(400, _("Unknown picture."))
    _make_main(person, filename)
    save(tree)
    flash(_("Portrait saved."))
    return redirect(url_for("people.person_view", pid=pid, adjust=1))


@bp.get("/portraits/<filename>")
def picture_file(filename):
    """Any picture in portraits/ that the tree uses (main portraits and kept photos)."""
    if not tree_ops.portrait_users(load(), filename) or not _portrait_file(filename):
        abort(404)
    return send_from_directory(storage().portrait_dir, filename, mimetype=PORTRAIT_TYPES.get(extension(filename)))


@bp.post("/people/<pid>/portrait/crop")
def portrait_crop(pid):
    """Re-centre / zoom the portrait inside its circle; ``reset`` restores the centred cover."""
    tree = load()
    person = get_or_404(tree, "people", pid)
    if not person["portrait"]:
        abort(400, _("No portrait to adjust."))
    if request.form.get("reset"):
        person["portrait_crop"] = {}
    else:
        try:
            crop = {k: float(request.form.get(k, "")) for k in ("x", "y", "zoom", "ratio")}
        except ValueError:
            abort(400, "invalid portrait position")
        person["portrait_crop"] = crop
        person["portrait_crop"] = model.portrait_crop(person) or {}
    save(tree)
    flash(_("Portrait adjusted."))
    return redirect(url_for("people.person_view", pid=pid))


@bp.post("/people/<pid>/portrait/from-media/<mid>")
def portrait_from_media(pid, mid):
    """Copy an already attached image into portraits/ and make it the person's portrait."""
    tree = load()
    person = get_or_404(tree, "people", pid)
    media = get_or_404(tree, "media", mid)
    source = _media_file(media)
    ext = extension(media["path"])
    if source is None or ext not in PORTRAIT_TYPES:
        abort(400, _("This attachment is not an image file stored on this server."))
    return _new_portrait(tree, person, ext, lambda path: shutil.copyfile(source, path))


def _media_file(media):
    """Path of an attachment's file if it exists on disk, else None."""
    path = stored_file("media", media["path"])
    return path if path and path.is_file() else None


def _attachments(tree, owner):
    """The person's or family's media records and the ids of those whose file is missing."""
    media = [tree["media"][m] for m in owner["media"] if m in tree["media"]]
    return media, {m["id"] for m in media if not _media_file(m)}


@bp.get("/people/<pid>/portrait")
def portrait_file(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    if not stored_file("portraits", person["portrait"]):
        abort(404)
    return send_from_directory(storage().portrait_dir, person["portrait"],
                               mimetype=PORTRAIT_TYPES.get(extension(person["portrait"])))


@bp.post("/people/<pid>/portrait/delete")
def portrait_delete(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    undo = storage().undo_snapshot()
    remove_portrait(tree, person, undo)
    saved_with_undo(tree, undo, _("Portrait removed."), url_for("people.person_view", pid=pid))
    return redirect(url_for("people.person_view", pid=pid))


class PossibleDuplicates(Exception):
    """A person about to be created looks like ``matches``; the form shows them first (``g.duplicates``)."""

    def __init__(self, matches):
        super().__init__()
        self.matches = matches


def check_duplicates(tree, person, form, exclude=()):
    """Raise PossibleDuplicates unless the form said "Create anyway" or nobody similar exists."""
    if not form.get("create_anyway") and form.get("dup_choice") != "new":
        matches = merge.possible_duplicates(tree, person, exclude)
        if matches:
            raise PossibleDuplicates(matches)


def _target_person(tree, form, pid):
    """Existing person by id (a picked "Did you mean" match first), or a newly created one from quick-add fields."""
    choice = form.get("dup_choice", "")
    existing = choice if choice and choice != "new" else form.get("existing_id", "")
    if existing:
        return get_or_404(tree, "people", existing), False
    given, surname = forms.clean(form.get("new_given"), 200), forms.clean(form.get("new_surname"), 200)
    if not given and not surname:
        raise forms.FormError("new_given", _("Choose an existing person or enter a name for a new one."))
    sex = forms.checked_sex(forms.clean(form.get("new_sex"), 1))
    patronymic = forms.clean(form.get("new_patronymic"), 200)
    if not patronymic:
        given, patronymic = model.split_patronymic(given)
    person = model.new_person(given_names=given, patronymic=patronymic, surname=surname, sex=sex,
                              living=bool(form.get("new_living")))
    birth = dates.normalize(forms.clean(form.get("new_birth"), 100))
    if birth:
        person["events"].append(model.new_event("BIRT", birth))
    check_duplicates(tree, person, form, exclude=(pid,))
    tree["people"][person["id"]] = person
    return person, True


@bp.post("/people/<pid>/relate")
def person_relate(pid):
    tree = load()
    get_or_404(tree, "people", pid)
    role = request.form.get("role")
    relation = request.form.get("relation", "birth")
    if relation not in model.CHILD_RELATIONS:
        abort(400, "invalid relation")
    try:
        other, created = _relate(tree, pid, role, relation)
    except (forms.FormError, PossibleDuplicates) as exc:
        # show the profile again with the submitted form open and filled in; nothing was saved
        status = 200 if isinstance(exc, PossibleDuplicates) else 422
        if status == 200:
            g.duplicates = exc.matches
        else:
            forms.show_errors(exc)
        tree = load()
        family_id = request.form.get("family_id", "")
        key = f"{role}-{family_id}" if role in ("partner", "child") and family_id else role
        return _render_profile(tree, tree["people"][pid], editing=True,
                               relate_open=key, relate_values=request.form), status
    save(tree)
    flash(_("Added {role}: {name}.", role=_(role), name=name(other)))
    return redirect(local_url(request.form.get("back"), url_for("people.person_view", pid=pid)))


def _relate(tree, pid, role, relation):
    """Link ``pid`` to the person chosen or described in the relate form; FormError for user mistakes."""
    other, created = _target_person(tree, request.form, pid)
    if other["id"] == pid:
        raise forms.FormError("existing_id", _("A person cannot be related to themselves."))
    try:
        if role == "parent":
            # without a chosen family, join the person's parents' union that still lacks a partner;
            # any other value (e.g. "new") that is not such a union starts a new one
            fam_id = request.form.get("family_id") or next(
                (f["id"] for f in tree_ops.families_as_child(tree, pid) if len(f["partners"]) < 2), "")
            if fam_id and fam_id in tree["families"] and len(tree["families"][fam_id]["partners"]) < 2 \
                    and any(c["person_id"] == pid for c in tree["families"][fam_id]["children"]):
                tree_ops.add_partner(tree, fam_id, other["id"])
                fam = tree["families"][fam_id]
            else:
                fam = tree_ops.find_or_create_family(tree, [other["id"]])
                tree_ops.add_child(tree, fam["id"], pid, relation)
        elif role == "partner":
            if any(other["id"] in f["partners"] for f in tree_ops.families_as_partner(tree, pid)):
                raise forms.FormError("existing_id", _("These two people are already partners."))
            fam_id = request.form.get("family_id")
            if fam_id:
                fam = _own_family(tree, fam_id, pid)
                tree_ops.add_partner(tree, fam_id, other["id"])
            else:
                fam = tree_ops.add_partner_with_children(tree, pid, other["id"], request.form.getlist("child_ids"))
        elif role == "child":
            fam_id = request.form.get("family_id")
            if fam_id:
                fam = _own_family(tree, fam_id, pid)
            else:
                fam = tree_ops.find_or_create_family(tree, [pid])
            tree_ops.add_child(tree, fam["id"], other["id"], relation)
        elif role == "sibling":
            # a child of the person's own parents (their birth family first); without parents, a new
            # union with no known partners holds the two siblings
            fams = sorted(tree_ops.families_as_child(tree, pid), key=lambda f: next(
                c["relation"] != "birth" for c in f["children"] if c["person_id"] == pid))
            if fams:
                fam = fams[0]
            else:
                fam = model.new_family()
                tree["families"][fam["id"]] = fam
                tree_ops.add_child(tree, fam["id"], pid)
            tree_ops.add_child(tree, fam["id"], other["id"], relation)
        else:
            abort(400, "unknown role")
        if role in ("child", "sibling") and created and not other["patronymic"] and other["sex"] in ("M", "F"):
            father = tree_ops.father_of(tree, other["id"])
            if father:
                other["patronymic"] = model.patronymic_from(father["given_names"], other["sex"])
    except ValueError as exc:
        raise forms.FormError(None, str(exc)) from exc
    return other, created


# ---------- families ----------

def _own_family(tree, fid, pid):
    """Family ``fid``; 404 if it does not exist, 400 unless ``pid`` is one of its partners."""
    family = get_or_404(tree, "families", fid)
    if pid not in family["partners"]:
        abort(400, _("That union does not belong to this person."))
    return family


@bp.route("/families/<fid>/edit", methods=["GET", "POST"])
def family_edit(fid):
    tree = load()
    family = get_or_404(tree, "families", fid)
    failed = False
    if request.method == "POST":
        try:
            forms.apply_family_form(family, request.form)
        except forms.FormError as exc:
            forms.show_errors(exc)
            failed = True
        else:
            save(tree)
            flash(_("Union saved."))
            return redirect(local_url(request.form.get("back"), url_for("people.family_edit", fid=fid)))
    partners = [tree["people"][p] for p in family["partners"] if p in tree["people"]]
    children = [(tree["people"][c["person_id"]], c["relation"]) for c in family["children"] if c["person_id"] in tree["people"]]
    media, missing_media = _attachments(tree, family)
    # where the user came from (e.g. a profile); the page's own forms come back here with it
    back = local_url(request.values.get("back"), "")
    if back.split("?")[0].split("#")[0] == request.path:
        back = ""
    return render_template("family_edit.html", family=family, tree=tree, partners=partners, children=children, back=back,
                           media=media, missing_media=missing_media, relations=model.CHILD_RELATIONS), 422 if failed else 200


@bp.post("/families/<fid>/unlink")
def family_unlink(fid):
    tree = load()
    get_or_404(tree, "families", fid)
    person_id = request.form.get("person_id", "")
    get_or_404(tree, "people", person_id)
    undo = storage().undo_snapshot()
    if request.form.get("as") == "partner":
        tree_ops.remove_partner(tree, fid, person_id)
    else:
        tree_ops.remove_child(tree, fid, person_id)
    fam = tree["families"][fid]
    if not fam["partners"] and not fam["children"]:
        tree_ops.delete_family(tree, fid)
    back = local_url(request.form.get("back"), url_for("people.person_view", pid=person_id))
    saved_with_undo(tree, undo, _("Unlinked from the union."), back)
    return redirect(back)


@bp.post("/families/<fid>/merge")
def family_merge(fid):
    """Move everything of union ``fid`` into the person's other union ``into``."""
    tree = load()
    pid = request.form.get("person_id", "")
    get_or_404(tree, "people", pid)
    _own_family(tree, fid, pid)
    target = _own_family(tree, request.form.get("into", ""), pid)
    try:
        tree_ops.merge_families(tree, fid, target["id"])
    except ValueError as exc:
        abort(400, str(exc))
    saved_with_undo(tree, storage().undo_snapshot(), _("Unions merged."), url_for("people.person_view", pid=pid))
    return redirect(url_for("people.person_view", pid=pid))


@bp.route("/families/<fid>/delete", methods=["GET", "POST"])
def family_delete(fid):
    tree = load()
    family = get_or_404(tree, "families", fid)
    if request.method == "POST":
        undo = storage().undo_snapshot()
        tree_ops.delete_family(tree, fid)
        saved_with_undo(tree, undo, _("Union deleted; the people in it were kept."), url_for("people.family_edit", fid=fid))
        return redirect(url_for("people.people_list"))
    return render_template("confirm_delete.html", title=_("Delete this union?"),
                           details=_("Deletes the union and its {n} event(s); the people stay in the register.", n=len(family["events"])),
                           back=url_for("people.family_edit", fid=fid))


@bp.post("/undo/<token>")
def undo(token):
    """Reverse a destructive action (see ``Storage.undo``) while nothing has changed since."""
    meta, problem = storage().undo(token)
    back = local_url(request.form.get("back"), url_for("people.people_list"))
    if problem == "changed":
        flash(_("This can no longer be undone: the tree has been changed since."), "error")
    elif problem:
        flash(_("This can no longer be undone."), "error")
    else:
        flash(_("Undone: {action}", action=meta["label"]))
        back = local_url(meta.get("back"), back)
    return redirect(back)
