"""Canonical in-memory data model: plain dicts with a fixed set of keys.

The tree is a dict with top-level collections keyed by record ID. See
docs/schema.md for the documented shape.
"""

import math
import re
import uuid

from .dates import parse_date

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
        "media": {},
        "gedcom_unknown_records": [],
        "start_person": "",  # id of the person the tree view opens on; "" = oldest root ancestor
    }


def new_event(type_, date="", place="", notes="", description=""):
    return {
        "type": type_,
        "description": description,
        "date": date,
        "place": place,
        "notes": notes,
    }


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
        "media": [],
        "portrait": "",
        "portrait_crop": {},
        "photos": [],  # other kept photos: {"file": name in portraits/, "crop": portrait_crop-like dict}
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
        "media": [],
        "gedcom_id": "",
        "gedcom_extra": [],
    }
    family.update(fields)
    return family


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


def fold(text):
    """Text for case-insensitive comparison, treating ё as е."""
    return (text or "").casefold().replace("ё", "е")


def _name_words(text):
    return {fold(w) for w in re.findall(r"[^\W\d_]+(?:['-][^\W\d_]+)*", text or "")}


def distinct_alternative_names(person):
    """Alternative names minus repeats: a variant whose words all appear in the main name
    (given names, patronymic, surname, birth surname, native spellings) or in an earlier variant."""
    main = set()
    for key in ("given_names", "patronymic", "surname", "birth_surname", "native_given_names", "native_surname"):
        main |= _name_words(person.get(key, ""))
    kept, seen = [], []
    for alt in person.get("alternative_names") or []:
        words = _name_words(alt)
        if not words or words <= main or words in seen:
            continue
        kept.append(alt)
        seen.append(words)
    return kept


_PATRONYMIC_IRREGULAR = {
    "лев": ("Львович", "Львовна"), "павел": ("Павлович", "Павловна"), "пётр": ("Петрович", "Петровна"),
    "петр": ("Петрович", "Петровна"), "михаил": ("Михайлович", "Михайловна"), "яков": ("Яковлевич", "Яковлевна"),
    "илья": ("Ильич", "Ильинична"), "фома": ("Фомич", "Фоминична"), "кузьма": ("Кузьмич", "Кузьминична"),
    "лука": ("Лукич", "Лукинична"), "иона": ("Ионович", "Ионовна"),
}
_VOWELS = "аеёиоуыэюя"


def patronymic_from(father_given, sex):
    """Russian patronymic derived from the father's first given name, e.g. ``("Юрий", "F") -> "Юрьевна"``.

    Female form for sex ``F``, male otherwise; '' when the name is not Cyrillic or has no regular form."""
    words = (father_given or "").split()
    if not words or not re.fullmatch(r"[А-Яа-яЁё]+", words[0]):
        return ""
    name = words[0]
    low = name.casefold()
    female = sex == "F"
    if low in _PATRONYMIC_IRREGULAR:
        return _PATRONYMIC_IRREGULAR[low][female]
    if low.endswith("ий") and len(low) > 3:
        # Юрий -> Юрьевич, but Дмитрий -> Дмитриевич after a consonant cluster
        stem = name[:-1] if low[-3] == "р" and low[-4] not in _VOWELS else name[:-2] + "ь"
        return stem + ("евна" if female else "евич")
    if low[-1] in "йь":
        return name[:-1] + ("евна" if female else "евич")
    if low[-1] in "ая":
        return name[:-1] + ("ична" if female else "ич")
    if low[-1] in _VOWELS:
        return ""
    if low[-1] in "жшчщц":
        return name + ("евна" if female else "евич")
    return name + ("овна" if female else "ович")


def patronymic_hints(father):
    """``{"M": "Юрьевич", "F": "Юрьевна"}`` for children of ``father``; {} when no regular form exists."""
    if not father or father["sex"] != "M" or not patronymic_from(father["given_names"], "M"):
        return {}
    return {sex: patronymic_from(father["given_names"], sex) for sex in ("M", "F")}


def display_name(person, native=False, words=None, patronymic=True):
    """Primary (Latin) name, or the native-spelling name when ``native`` and one is recorded.

    A differing birth (maiden) surname follows in brackets: ``Mary Smith (Jones)``.
    ``words`` is the display-word table that also translates "(unnamed)"."""
    name = join_name(person, native, patronymic) or join_name(person, not native, patronymic)
    return _with_maiden(person, name, words)


def _with_maiden(person, name, words):
    """``name`` followed by a differing birth surname in brackets; "(unnamed)" when ``name`` is empty."""
    if not name:
        return (words or {}).get("(unnamed)", "(unnamed)")
    maiden = person.get("birth_surname", "")
    if maiden and maiden not in (person.get("surname", ""), person.get("native_surname", "")):
        name += f" ({maiden})"
    return name


PORTRAIT_ZOOM_MAX = 20.0  # high enough to pick one face out of a group photo


def portrait_crop(person):
    """How the portrait sits in its circle: ``{"x", "y"}`` focal point in percent, ``zoom`` (1 = cover)
    and ``ratio`` (image width / height, 0 if unknown); None when the default centred cover applies."""
    crop = person.get("portrait_crop") or {}
    if not person.get("portrait") or not isinstance(crop, dict) or not crop:
        return None
    try:
        x, y, zoom, ratio = (float(crop.get(k, d)) for k, d in (("x", 50), ("y", 50), ("zoom", 1), ("ratio", 0)))
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, zoom, ratio)):
        return None
    clamp = lambda v, lo, hi: min(max(v, lo), hi)
    return {"x": round(clamp(x, 0, 100), 2), "y": round(clamp(y, 0, 100), 2),
            "zoom": round(clamp(zoom, 1, PORTRAIT_ZOOM_MAX), 3), "ratio": round(clamp(ratio, 0, 20), 4)}


def photo_files(person):
    """Every portrait file the person uses: the main portrait first, then the other kept photos."""
    return ([person["portrait"]] if person.get("portrait") else []) + [ph["file"] for ph in person.get("photos", [])]


def clean_photos(person):
    """The person's ``photos`` list without malformed entries, repeats or the main portrait."""
    seen, out = {person.get("portrait") or ""}, []
    for ph in person.get("photos") if isinstance(person.get("photos"), list) else []:
        if isinstance(ph, dict) and isinstance(ph.get("file"), str) and ph["file"] not in seen:
            seen.add(ph["file"])
            out.append({"file": ph["file"], "crop": ph["crop"] if isinstance(ph.get("crop"), dict) else {}})
    return out


def portrait_style(crop):
    """Inline CSS for an ``object-fit: cover`` image inside a round, overflow-hidden frame."""
    if not crop:
        return ""
    pos = f"{crop['x']:g}% {crop['y']:g}%"
    return f"object-position: {pos}; transform-origin: {pos}; transform: scale({crop['zoom']:g})"


def surname_first(person, native=False, words=None):
    """``Surname Given (Maiden)`` for sorted lists; falls back to the other spelling like ``display_name``."""
    name = ""
    for script in (native, not native):
        prefix = "native_" if script else ""
        parts = [person.get(prefix + "surname", ""), person.get(prefix + "given_names", ""),
                 "" if script else person.get("patronymic", "")]
        name = name or " ".join(p for p in parts if p)
    return _with_maiden(person, name, words)


def surname_sort_key(person, native=False):
    """Sort by surname, then given names; people without a surname go last."""
    prefix = "native_" if native else ""
    if not (person.get(prefix + "surname") or person.get(prefix + "given_names")):
        prefix = "" if native else "native_"
    surname, given = fold(person.get(prefix + "surname")), fold(person.get(prefix + "given_names"))
    patronymic = "" if prefix else fold(person.get("patronymic"))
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


def event_year(record, type_):
    """Year of the record's first ``type_`` event (e.g. "BIRT"), or None if absent or undated."""
    event = event_of(record, type_)
    return parse_date(event["date"]).year() if event else None


_UNSAFE_FILENAME = re.compile(r"[^\w\-]+", re.UNICODE)


def portrait_stem(person):
    """``Given_Surname_YYYY-MM-DD`` built from the primary name and birth date, safe as a file name."""
    name = _UNSAFE_FILENAME.sub("_", join_name(person, native=False) or join_name(person, native=True)).strip("_") or "unnamed"
    birth = event_of(person, "BIRT")
    parsed = parse_date(birth["date"]) if birth else None
    if parsed and parsed.dates:
        d = parsed.dates[0]
        date = f"{d.year:04d}" + (f"-{d.month:02d}" if d.month else "") + (f"-{d.day:02d}" if d.day else "")
    else:
        date = "unknown"
    return f"{name}_{date}"
