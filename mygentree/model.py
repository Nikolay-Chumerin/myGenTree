"""Canonical in-memory data model: plain dicts with a fixed set of keys.

The tree is a dict with top-level collections keyed by record ID. See
docs/schema.md for the documented shape.
"""

import re
import uuid

SCHEMA_VERSION = 1

SEX_VALUES = ("M", "F", "X", "U", "")  # "" = not recorded, "U" = unknown
SEX_LABELS = {"M": "Male", "F": "Female", "X": "Other", "U": "Unknown", "": "Not recorded"}

CHILD_RELATIONS = ("birth", "adopted", "foster", "step")

PERSON_EVENT_TYPES = {
    "BIRT": "Birth",
    "DEAT": "Death",
    "BURI": "Burial",
    "CHR": "Christening",
    "RESI": "Residence",
    "OCCU": "Occupation",
    "EVEN": "Other event",
}
FAMILY_EVENT_TYPES = {
    "MARR": "Marriage",
    "DIV": "Divorce",
    "ENGA": "Engagement",
    "EVEN": "Other event",
}
EVENT_LABELS = {**PERSON_EVENT_TYPES, **FAMILY_EVENT_TYPES}


def new_id():
    return str(uuid.uuid4())


def empty_tree():
    return {
        "schema_version": SCHEMA_VERSION,
        "people": {},
        "families": {},
        "sources": {},
        "media": {},
        "gedcom_unknown_records": [],
    }


def new_event(type_, date="", place="", notes="", description="", sources=None):
    return {
        "type": type_,
        "description": description,
        "date": date,
        "place": place,
        "notes": notes,
        "sources": list(sources or []),
    }


def new_citation(source_id, page="", notes=""):
    return {"source_id": source_id, "page": page, "notes": notes}


def new_person(**fields):
    person = {
        "id": new_id(),
        "given_names": "",
        "patronymic": "",
        "surname": "",
        "native_given_names": "",
        "native_surname": "",
        "birth_surname": "",
        "alternative_names": [],
        "sex": "",
        "events": [],
        "notes": "",
        "sources": [],
        "media": [],
        "portrait": "",
        "living": False,
        "gedcom_id": "",
        "gedcom_extra": [],
    }
    person.update(fields)
    return person


def new_family(**fields):
    family = {
        "id": new_id(),
        "partners": [],
        "children": [],
        "events": [],
        "notes": "",
        "sources": [],
        "media": [],
        "gedcom_id": "",
        "gedcom_extra": [],
    }
    family.update(fields)
    return family


def new_source(**fields):
    source = {
        "id": new_id(),
        "title": "",
        "citation": "",
        "repository": "",
        "url": "",
        "notes": "",
        "gedcom_id": "",
        "gedcom_extra": [],
    }
    source.update(fields)
    return source


def new_media(**fields):
    media = {
        "id": new_id(),
        "path": "",
        "title": "",
        "mime_type": "",
        "gedcom_id": "",
    }
    media.update(fields)
    return media


_PATRONYMIC = re.compile(r"(?:ич|вна|ична|їч|ovich|evich|ovna|evna|ichna)$")


def split_patronymic(given):
    """``("Иван", "Петрович")`` from ``"Иван Петрович"``: a last given name with a patronymic ending moves out."""
    words = (given or "").split()
    if len(words) >= 2 and _PATRONYMIC.search(words[-1].casefold()):
        return " ".join(words[:-1]), words[-1]
    return given or "", ""


def display_name(person, native=False, words=None, patronymic=True):
    """Primary (Latin) name, or the native-spelling name when ``native`` and one is recorded.

    A differing birth (maiden) surname follows in brackets: ``Mary Smith (Jones)``.
    ``words`` is the display-word table that also translates "(unnamed)"."""
    name = join_name(person, native, patronymic) or join_name(person, not native, patronymic)
    if not name:
        return (words or {}).get("(unnamed)", "(unnamed)")
    maiden = person.get("birth_surname", "")
    if maiden and maiden not in (person.get("surname", ""), person.get("native_surname", "")):
        name += f" ({maiden})"
    return name


def surname_first(person, native=False, words=None):
    """``Surname Given (Maiden)`` for sorted lists; falls back to the other spelling like ``display_name``."""
    for script in (native, not native):
        prefix = "native_" if script else ""
        parts = [person.get(prefix + "surname", ""), person.get(prefix + "given_names", ""),
                 "" if script else person.get("patronymic", "")]
        name = " ".join(p for p in parts if p)
        if name:
            break
    else:
        return (words or {}).get("(unnamed)", "(unnamed)")
    maiden = person.get("birth_surname", "")
    if maiden and maiden not in (person.get("surname", ""), person.get("native_surname", "")):
        name += f" ({maiden})"
    return name


def surname_sort_key(person, native=False):
    """Sort by surname, then given names; people without a surname go last."""
    prefix = "native_" if native else ""
    if not (person.get(prefix + "surname") or person.get(prefix + "given_names")):
        prefix = "" if native else "native_"
    surname = person.get(prefix + "surname", "").casefold().replace("ё", "е")
    given = person.get(prefix + "given_names", "").casefold().replace("ё", "е")
    patronymic = "" if prefix else person.get("patronymic", "").casefold().replace("ё", "е")
    return (not surname, surname, given, patronymic)


def join_name(person, native=False, patronymic=True):
    prefix = "native_" if native else ""
    parts = [person.get(prefix + "given_names", ""),
             person.get("patronymic", "") if patronymic and not native else "", person.get(prefix + "surname", "")]
    return " ".join(p for p in parts if p).strip()


_PLACEHOLDER = re.compile(r"^(?:\?+|\(\?+\)|-+|\(\d+\))$")


def strip_placeholders(text):
    """Drop unknown-name markers ('?', '(?)', '-', '(2)') that other programs write instead of an empty name."""
    return " ".join(w for w in (text or "").split() if not _PLACEHOLDER.match(w))


def event_of(record, type_):
    for event in record.get("events", []):
        if event["type"] == type_:
            return event
    return None


_UNSAFE_FILENAME = re.compile(r"[^\w\-]+", re.UNICODE)


def portrait_stem(person):
    """``Given_Surname_YYYY-MM-DD`` built from the primary name and birth date, safe as a file name."""
    from .dates import parse_date

    name = _UNSAFE_FILENAME.sub("_", join_name(person, native=False) or join_name(person, native=True)).strip("_") or "unnamed"
    birth = event_of(person, "BIRT")
    parsed = parse_date(birth["date"]) if birth else None
    if parsed and parsed.dates:
        d = parsed.dates[0]
        date = f"{d.year:04d}" + (f"-{d.month:02d}" if d.month else "") + (f"-{d.day:02d}" if d.day else "")
    else:
        date = "unknown"
    return f"{name}_{date}"
