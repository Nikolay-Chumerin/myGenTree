"""Form parsing shared by person and family editors."""

from flask import abort, g
from markupsafe import Markup, escape

from . import dates, i18n, model
from .storage import extension


class FormError(Exception):
    """A mistake the user can fix; ``errors`` lists (field name or None, message) pairs."""

    def __init__(self, field, message, more=()):
        super().__init__(message)
        self.errors = [(field, message), *more]


def raise_errors(errors):
    if errors:
        raise FormError(*errors[0], more=errors[1:])


def show_errors(exc):
    """Make ``exc``'s messages available to the page rendered next (first message per field)."""
    shown = {}
    for field, message in exc.errors:
        shown.setdefault(field, message)
    g.form_errors = shown


def error_attrs(name):
    """aria attributes marking field ``name`` invalid, if it has an error."""
    if name in (g.get("form_errors") or {}):
        return Markup(' aria-invalid="true" aria-describedby="err-%s"') % name
    return ""


def error_text(name):
    message = (g.get("form_errors") or {}).get(name)
    return Markup('<small class="field-error" id="err-%s">%s</small>') % (name, message) if message else ""


def clean(value, limit=2000):
    return (value or "").strip()[:limit]


def required_file(files):
    """The request's ``file`` upload; 400 when none was chosen."""
    file = files.get("file")
    if not file or not file.filename:
        abort(400, i18n._("No file selected."))
    return file


def uploaded_file(files, allowed):
    """The request's ``file`` upload and its extension; 400 unless the extension is in ``allowed``
    (extension -> MIME type) and the browser-reported type agrees with it."""
    file = required_file(files)
    ext = extension(file.filename)
    if ext not in allowed:
        abort(400, i18n._("File type not allowed. Allowed: {types}.", types=", ".join(sorted(allowed))))
    if file.mimetype and file.mimetype != allowed[ext]:
        abort(400, i18n._("File content type {mime} does not match the .{ext} extension.", mime=file.mimetype, ext=ext))
    return file, ext


def checked_sex(value):
    if value not in model.SEX_VALUES:
        abort(400, "invalid sex value")
    return value


def parse_events(form, allowed_types):
    """Rows are indexed: ev-N-type, ev-N-date, ... Empty rows and rows with ev-N-remove are dropped; a row
    with content but no type is kept with type "" (see ``event_errors``)."""
    events = []
    indexes = sorted({int(k.split("-")[1]) for k in form if k.startswith("ev-") and k.split("-")[1].isdigit()})
    for i in indexes:
        g = lambda name: clean(form.get(f"ev-{i}-{name}"))  # noqa: E731
        type_ = g("type")
        if form.get(f"ev-{i}-remove"):
            continue
        if type_ and type_ not in allowed_types:
            abort(400, f"unknown event type {type_}")
        if not any(g(n) for n in ("date", "place", "description", "notes")):
            continue
        events.append(model.new_event(type_, dates.normalize(g("date")), g("place"), g("notes"), g("description")))
    return events


def event_errors(events):
    """Errors for parsed rows that have content but no type, named as the rows are rendered again."""
    return [(f"ev-{i}-type", i18n._("Choose what kind of event this is.")) for i, ev in enumerate(events) if not ev["type"]]


def apply_person_form(person, form):
    person["given_names"] = clean(form.get("given_names"), 200)
    person["patronymic"] = clean(form.get("patronymic"), 200)
    person["surname"] = clean(form.get("surname"), 200)
    person["native_given_names"] = clean(form.get("native_given_names"), 200)
    person["native_surname"] = clean(form.get("native_surname"), 200)
    person["birth_surname"] = clean(form.get("birth_surname"), 200)
    person["alternative_names"] = [clean(x, 200) for x in (form.get("alternative_names") or "").splitlines() if x.strip()]
    person["sex"] = checked_sex(clean(form.get("sex"), 1))
    status = form.get("status") or "unknown"
    if status not in ("living", "deceased", "unknown"):
        abort(400, "invalid status value")
    person["notes"] = clean(form.get("notes"), 20000)
    person["events"] = parse_events(form, model.PERSON_EVENT_TYPES)
    has_death = any(ev["type"] == "DEAT" for ev in person["events"])
    if status == "deceased" and not has_death:
        person["events"].append(model.new_event("DEAT"))  # died, date unknown
    person["living"] = status == "living" and not has_death
    errors = event_errors(person["events"])
    if not person["given_names"] and not person["surname"]:
        errors.insert(0, ("given_names", i18n._("A person needs at least a given name or a surname.")))
    raise_errors(errors)


def apply_family_form(family, form):
    family["notes"] = clean(form.get("notes"), 20000)
    family["events"] = parse_events(form, model.FAMILY_EVENT_TYPES)
    for child in family["children"]:
        relation = form.get(f"rel-{child['person_id']}")
        if relation:
            if relation not in model.CHILD_RELATIONS:
                abort(400, "invalid relation")
            child["relation"] = relation
    raise_errors(event_errors(family["events"]))
