"""Dashboard, tree, people, families, sources."""

import re
import shutil

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)

from . import forms, i18n, model, tree_ops
from .auth import local_url
from .i18n import _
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


def remove_portrait_file(person):
    if person["portrait"]:
        try:
            storage().portrait_path(person["portrait"]).unlink(missing_ok=True)
        except ValueError:
            pass
    person["portrait"] = ""
    person["portrait_crop"] = {}


def remove_media_file(media):
    try:
        storage().media_path(media["path"]).unlink(missing_ok=True)
    except ValueError:
        pass


def sync_portrait_name(person):
    """Keep the portrait file named after the person's current name and birth date."""
    st = storage()
    current = person["portrait"]
    if not current:
        return
    ext = current.rsplit(".", 1)[-1]
    stem = model.portrait_stem(person)
    if re.fullmatch(rf"{re.escape(stem)}(-\d+)?\.{re.escape(ext)}", current):
        return
    try:
        old = st.portrait_path(current)
    except ValueError:
        return
    if not old.exists():
        return
    new_name = st.free_portrait_name(stem, ext)
    old.rename(st.portrait_path(new_name))
    person["portrait"] = new_name


def depth_arg(default=DEFAULT_DEPTH):
    try:
        return max(0, min(MAX_DEPTH, int(request.args.get("depth", default))))
    except ValueError:
        return default


# ---------- dashboard & tree ----------

def default_focus(tree):
    """Prefer a named person with descendants but no recorded parents (a root ancestor)."""
    people = tree_ops.search_people(tree, "")
    roots = [p for p in people if p["surname"] and not tree_ops.parents_of(tree, p["id"])
             and tree_ops.children_of(tree, p["id"])]
    if roots:
        roots.sort(key=lambda p: parse_date((model.event_of(p, "BIRT") or {}).get("date", "")).sort_key())
    return (roots or people)[0]["id"]


@bp.get("/")
def home():
    """Start page: the tree of the oldest ancestor, or the dashboard while the register is empty."""
    return tree_view() if load()["people"] else dashboard()


@bp.get("/overview")
def dashboard():
    tree = load()
    people = tree_ops.search_people(tree, "")
    issues = validate_tree(tree, storage().media_dir, storage().portrait_dir)
    return render_template("dashboard.html", tree=tree, people=people, issue_count=len(issues),
                           error_count=len(errors(issues)), focus_id=default_focus(tree) if people else None)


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


# ---------- people ----------

@bp.get("/people")
def people_list():
    tree = load()
    q = request.args.get("q", "")
    people = tree_ops.search_people(tree, q)
    summaries = [tree_ops.person_summary(tree, p["id"], i18n.prefer_native(), i18n.date_words()) for p in people]
    return render_template("people.html", people=summaries, q=q, total=len(tree["people"]))


@bp.route("/people/new", methods=["GET", "POST"])
def person_new():
    tree = load()
    person = model.new_person()
    if request.method == "POST":
        forms.apply_person_form(person, request.form, tree)
        tree["people"][person["id"]] = person
        save(tree)
        flash(_("Person created."))
        return redirect(url_for("people.person_view", pid=person["id"]))
    return render_template("person_edit.html", person=person, tree=tree, is_new=True)


@bp.get("/people/<pid>")
def person_view(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    parents = [(tree["people"][p], rel) for p, rel in tree_ops.parents_of(tree, pid) if p in tree["people"]]
    def child_patronymic_hint(father):
        """Placeholder for a new child's patronymic, e.g. "Юрьевич / Юрьевна"; '' without a known father."""
        if not father or father["sex"] != "M" or not model.patronymic_from(father["given_names"], "M"):
            return ""
        return " / ".join(model.patronymic_from(father["given_names"], sex) for sex in ("M", "F"))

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
    media = [tree["media"][m] for m in person["media"] if m in tree["media"]]
    missing_media = {m["id"] for m in media if not _media_file(m)}
    others = [p for p in tree_ops.search_people(tree, "") if p["id"] != pid]
    events = sorted(person["events"], key=lambda e: parse_date(e["date"]).sort_key())
    return render_template("person.html", person=person, tree=tree, parents=parents, unions=unions,
                           siblings=list(siblings.values()), media=media, missing_media=missing_media, others=others, events=events,
                           child_families=tree_ops.families_as_child(tree, pid),
                           child_patronymic_hint=child_patronymic_hint(person))


@bp.route("/people/<pid>/edit", methods=["GET", "POST"])
def person_edit(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    if request.method == "POST":
        forms.apply_person_form(person, request.form, tree)
        sync_portrait_name(person)
        save(tree)
        flash(_("Person saved."))
        return redirect(url_for("people.person_view", pid=pid))
    father = tree_ops.father_of(tree, pid)
    hint = {sex: model.patronymic_from(father["given_names"], sex) for sex in ("M", "F")} if father else {}
    return render_template("person_edit.html", person=person, tree=tree, is_new=False,
                           patronymic_hint=hint if hint.get("M") else None)


@bp.route("/people/<pid>/delete", methods=["GET", "POST"])
def person_delete(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    if request.method == "POST":
        orphaned_media = tree_ops.delete_person(tree, pid)
        save(tree)
        remove_portrait_file(person)
        for media in orphaned_media:
            remove_media_file(media)
        flash(_("Deleted {name}.", name=name(person)))
        return redirect(url_for("people.people_list"))
    affected = len(tree_ops.families_as_partner(tree, pid)) + len(tree_ops.families_as_child(tree, pid))
    return render_template("confirm_delete.html", title=_("Delete {name}?", name=name(person)),
                           details=_("This removes the person and their links in {n} families. Events, notes and media attached to the person are deleted too.", n=affected),
                           back=url_for("people.person_view", pid=pid))


@bp.post("/people/<pid>/portrait")
def portrait_upload(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    file = request.files.get("file")
    if not file or not file.filename:
        abort(400, _("No file selected."))
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in PORTRAIT_TYPES:
        abort(400, _("File type not allowed. Allowed: {types}.", types=", ".join(sorted(PORTRAIT_TYPES))))
    if file.mimetype and file.mimetype != PORTRAIT_TYPES[ext]:
        abort(400, _("File content type {mime} does not match the .{ext} extension.", mime=file.mimetype, ext=ext))
    remove_portrait_file(person)
    person["portrait"] = storage().free_portrait_name(model.portrait_stem(person), ext)
    file.save(storage().portrait_path(person["portrait"]))
    save(tree)
    flash(_("Portrait saved."))
    return redirect(url_for("people.person_view", pid=pid))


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
    ext = media["path"].rsplit(".", 1)[-1].lower() if "." in media["path"] else ""
    if source is None or ext not in PORTRAIT_TYPES:
        abort(400, _("This attachment is not an image file stored on this server."))
    remove_portrait_file(person)
    person["portrait"] = storage().free_portrait_name(model.portrait_stem(person), ext)
    shutil.copyfile(source, storage().portrait_path(person["portrait"]))
    save(tree)
    flash(_("Portrait saved."))
    return redirect(url_for("people.person_view", pid=pid))


def _media_file(media):
    """Path of an attachment's file if it exists on disk, else None."""
    try:
        path = storage().media_path(media["path"])
    except ValueError:
        return None
    return path if path.is_file() else None


@bp.get("/people/<pid>/portrait")
def portrait_file(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    if not person["portrait"]:
        abort(404)
    try:
        storage().portrait_path(person["portrait"])
    except ValueError:
        abort(404)
    ext = person["portrait"].rsplit(".", 1)[-1].lower()
    return send_from_directory(storage().portrait_dir, person["portrait"], mimetype=PORTRAIT_TYPES.get(ext))


@bp.post("/people/<pid>/portrait/delete")
def portrait_delete(pid):
    tree = load()
    person = get_or_404(tree, "people", pid)
    remove_portrait_file(person)
    save(tree)
    flash(_("Portrait removed."))
    return redirect(url_for("people.person_view", pid=pid))


def _target_person(tree, form):
    """Existing person by id, or a newly created one from quick-add fields."""
    existing = form.get("existing_id", "")
    if existing:
        return get_or_404(tree, "people", existing), False
    given, surname = forms.clean(form.get("new_given"), 200), forms.clean(form.get("new_surname"), 200)
    if not given and not surname:
        abort(400, _("Choose an existing person or enter a name for a new one."))
    sex = forms.clean(form.get("new_sex"), 1)
    if sex not in model.SEX_VALUES:
        abort(400, "invalid sex value")
    patronymic = forms.clean(form.get("new_patronymic"), 200)
    if not patronymic:
        given, patronymic = model.split_patronymic(given)
    person = model.new_person(given_names=given, patronymic=patronymic, surname=surname, sex=sex,
                              living=bool(form.get("new_living")))
    birth = forms.clean(form.get("new_birth"), 100)
    if birth:
        person["events"].append(model.new_event("BIRT", birth))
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
    other, created = _target_person(tree, request.form)
    if other["id"] == pid:
        abort(400, _("A person cannot be related to themselves."))
    try:
        if role == "parent":
            fam_id = request.form.get("family_id")
            if fam_id and fam_id in tree["families"] and len(tree["families"][fam_id]["partners"]) < 2 \
                    and any(c["person_id"] == pid for c in tree["families"][fam_id]["children"]):
                tree_ops.add_partner(tree, fam_id, other["id"])
                fam = tree["families"][fam_id]
            else:
                fam = tree_ops.find_or_create_family(tree, [other["id"]])
                tree_ops.add_child(tree, fam["id"], pid, relation)
        elif role == "partner":
            if any(other["id"] in f["partners"] for f in tree_ops.families_as_partner(tree, pid)):
                abort(400, _("These two people are already partners."))
            fam_id = request.form.get("family_id")
            if fam_id:
                fam = get_or_404(tree, "families", fam_id)
                if pid not in fam["partners"]:
                    abort(400, _("That family does not belong to this person."))
                tree_ops.add_partner(tree, fam_id, other["id"])
            else:
                fam = tree_ops.find_or_create_family(tree, [pid, other["id"]])
        elif role == "child":
            fam_id = request.form.get("family_id")
            if fam_id:
                fam = get_or_404(tree, "families", fam_id)
                if pid not in fam["partners"]:
                    abort(400, _("That family does not belong to this person."))
            else:
                fam = tree_ops.find_or_create_family(tree, [pid])
            tree_ops.add_child(tree, fam["id"], other["id"], relation)
            if created and not other["patronymic"] and other["sex"] in ("M", "F"):
                father = tree_ops.father_of(tree, other["id"])
                if father:
                    other["patronymic"] = model.patronymic_from(father["given_names"], other["sex"])
        else:
            abort(400, "unknown role")
    except ValueError as exc:
        abort(400, str(exc))
    save(tree)
    flash(_("Added {role}: {name}.", role=_(role), name=name(other)))
    return redirect(url_for("people.person_view", pid=pid))


# ---------- families ----------

@bp.route("/families/<fid>/edit", methods=["GET", "POST"])
def family_edit(fid):
    tree = load()
    family = get_or_404(tree, "families", fid)
    if request.method == "POST":
        forms.apply_family_form(family, request.form, tree)
        save(tree)
        flash(_("Family saved."))
        return redirect(local_url(request.form.get("back"), url_for("people.family_edit", fid=fid)))
    partners = [tree["people"][p] for p in family["partners"] if p in tree["people"]]
    children = [(tree["people"][c["person_id"]], c["relation"]) for c in family["children"] if c["person_id"] in tree["people"]]
    media = [tree["media"][m] for m in family["media"] if m in tree["media"]]
    missing_media = {m["id"] for m in media if not _media_file(m)}
    return render_template("family_edit.html", family=family, tree=tree, partners=partners, children=children,
                           media=media, missing_media=missing_media, relations=model.CHILD_RELATIONS)


@bp.post("/families/<fid>/unlink")
def family_unlink(fid):
    tree = load()
    get_or_404(tree, "families", fid)
    person_id = request.form.get("person_id", "")
    get_or_404(tree, "people", person_id)
    if request.form.get("as") == "partner":
        tree_ops.remove_partner(tree, fid, person_id)
    else:
        tree_ops.remove_child(tree, fid, person_id)
    fam = tree["families"][fid]
    if not fam["partners"] and not fam["children"]:
        tree_ops.delete_family(tree, fid)
    save(tree)
    flash(_("Relationship removed."))
    return redirect(local_url(request.form.get("back"), url_for("people.person_view", pid=person_id)))


@bp.post("/families/<fid>/merge")
def family_merge(fid):
    """Move everything of union ``fid`` into the person's other union ``into``."""
    tree = load()
    get_or_404(tree, "families", fid)
    target = get_or_404(tree, "families", request.form.get("into", ""))
    pid = request.form.get("person_id", "")
    get_or_404(tree, "people", pid)
    if pid not in tree["families"][fid]["partners"] or pid not in target["partners"]:
        abort(400, _("That family does not belong to this person."))
    try:
        tree_ops.merge_families(tree, fid, target["id"])
    except ValueError as exc:
        abort(400, str(exc))
    save(tree)
    flash(_("Unions merged."))
    return redirect(url_for("people.person_view", pid=pid))


@bp.route("/families/<fid>/delete", methods=["GET", "POST"])
def family_delete(fid):
    tree = load()
    family = get_or_404(tree, "families", fid)
    if request.method == "POST":
        tree_ops.delete_family(tree, fid)
        save(tree)
        flash(_("Family deleted; the people in it were kept."))
        return redirect(url_for("people.people_list"))
    return render_template("confirm_delete.html", title=_("Delete this family?"),
                           details=_("Removes the union and its {n} event(s); the people stay in the register.", n=len(family["events"])),
                           back=url_for("people.family_edit", fid=fid))


# ---------- sources ----------

@bp.route("/sources", methods=["GET", "POST"])
def sources():
    tree = load()
    if request.method == "POST":
        src = model.new_source()
        _apply_source(src, request.form)
        tree["sources"][src["id"]] = src
        save(tree)
        flash(_("Source added."))
        return redirect(url_for("people.sources"))
    items = sorted(tree["sources"].values(), key=lambda s: s["title"].lower())
    refs = {s["id"]: len(tree_ops.source_references(tree, s["id"])) for s in items}
    return render_template("sources.html", sources=items, refs=refs, editing=None)


@bp.route("/sources/<sid>/edit", methods=["GET", "POST"])
def source_edit(sid):
    tree = load()
    src = get_or_404(tree, "sources", sid)
    if request.method == "POST":
        _apply_source(src, request.form)
        save(tree)
        flash(_("Source saved."))
        return redirect(url_for("people.sources"))
    items = sorted(tree["sources"].values(), key=lambda s: s["title"].lower())
    refs = {s["id"]: len(tree_ops.source_references(tree, s["id"])) for s in items}
    return render_template("sources.html", sources=items, refs=refs, editing=src)


@bp.post("/sources/<sid>/delete")
def source_delete(sid):
    tree = load()
    get_or_404(tree, "sources", sid)
    tree_ops.delete_source(tree, sid)
    save(tree)
    flash(_("Source deleted and citations removed."))
    return redirect(url_for("people.sources"))


def _apply_source(src, form):
    src["title"] = forms.clean(form.get("title"), 500)
    if not src["title"]:
        abort(400, _("A source needs a title."))
    src["citation"] = forms.clean(form.get("citation"), 5000)
    src["repository"] = forms.clean(form.get("repository"), 500)
    src["url"] = forms.clean(form.get("url"), 1000)
    src["notes"] = forms.clean(form.get("notes"), 20000)
