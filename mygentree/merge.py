"""Merge an imported tree into the existing one.

Imported people are matched to existing people (suggested by name, birth year and sex, confirmed
by the user); for matched pairs the user picks or edits each differing field. Everything else is
combined: other events, alternative names, citations and media are unioned, families with the same
(mapped) partners are joined, unmatched people and their families are added. Pure Python.
"""

import copy
import re

from . import model
from .dates import parse_date

# person fields resolved per matched pair, in display order; "BIRT.date" is the date of the birth event
FIELDS = [
    ("given_names", "Given names"), ("patronymic", "Patronymic"), ("surname", "Surname"), ("birth_surname", "Birth surname"),
    ("native_given_names", "Given names (native spelling)"), ("native_surname", "Surname (native spelling)"),
    ("sex", "Sex"), ("BIRT.date", "Birth date"), ("BIRT.place", "Birth place"),
    ("DEAT.date", "Death date"), ("DEAT.place", "Death place"), ("notes", "Notes"),
]
FIELD_NAMES = {f for f, _ in FIELDS}
SINGLE_EVENTS = ("BIRT", "DEAT")
MIN_SCORE = 10  # name match without contradicting birth year or sex


def _norm(text):
    return re.sub(r"\s+", " ", (text or "").replace("ё", "е").replace("Ё", "Е")).strip().casefold()


def get_field(person, field):
    if "." in field:
        type_, attr = field.split(".")
        ev = model.event_of(person, type_)
        return ev[attr] if ev else ""
    return person.get(field) or ""


def set_field(person, field, value):
    if "." in field:
        type_, attr = field.split(".")
        ev = model.event_of(person, type_)
        if ev is None:
            if not value:
                return
            ev = model.new_event(type_)
            person["events"].append(ev)
        ev[attr] = value
    else:
        person[field] = value


def _year(person, type_):
    ev = model.event_of(person, type_)
    return parse_date(ev["date"]).year() if ev else None


def _name_keys(person):
    givens = {_norm(person.get(f)).split(" ")[0] for f in ("given_names", "native_given_names")} - {""} or {""}
    surnames = {_norm(person.get(f)) for f in ("surname", "birth_surname", "native_surname")} - {""} or {""}
    return {(g, s) for g in givens for s in surnames} - {("", "")}


def _score(a, b):
    if a["id"] == b["id"]:
        return 100
    score = MIN_SCORE
    if _norm(a["given_names"] + " " + a["patronymic"]) == _norm(b["given_names"] + " " + b["patronymic"]):
        score += 3  # full given names including the patronymic
    for type_ in SINGLE_EVENTS:
        ya, yb = _year(a, type_), _year(b, type_)
        if ya and yb:
            score += 5 if ya == yb else (0 if abs(ya - yb) <= 2 else -20)
    if a["sex"] in ("M", "F") and b["sex"] in ("M", "F") and a["sex"] != b["sex"]:
        score -= 20
    # namesakes: every other detail both records agree on tips the balance
    for field, _label in FIELDS[1:]:
        va, vb = _norm(get_field(a, field)), _norm(get_field(b, field))
        if va and va == vb:
            score += 1
    return score


def suggest(existing, imported, limit=5):
    """Return (candidates, defaults): imported id -> best existing ids, and the pre-selected match.

    Candidates share a first given name and a surname (any spelling); a default needs a score of at
    least MIN_SCORE and each existing person is pre-selected for at most one imported person.
    """
    index = {}
    for p in existing["people"].values():
        for k in _name_keys(p):
            index.setdefault(k, set()).add(p["id"])
    candidates, pairs = {}, []
    for ip in imported["people"].values():
        ids = set()
        for k in _name_keys(ip):
            ids |= index.get(k, set())
        if ip["id"] in existing["people"]:
            ids.add(ip["id"])
        scored = sorted(((_score(ip, existing["people"][e]), e) for e in ids), key=lambda x: (-x[0], x[1]))
        if scored:
            candidates[ip["id"]] = [e for _, e in scored[:limit]]
            pairs += [(s, ip["id"], e) for s, e in scored if s >= MIN_SCORE]
    defaults, taken = {}, set()
    for s, i, e in sorted(pairs, key=lambda x: -x[0]):
        if i not in defaults and e not in taken:
            defaults[i] = e
            taken.add(e)
    return candidates, defaults


def differences(existing_person, imported_person):
    """[(field, existing value, imported value)] for resolvable fields whose values differ."""
    out = []
    for field, _label in FIELDS:
        a, b = get_field(existing_person, field), get_field(imported_person, field)
        if a.strip() != b.strip():
            out.append((field, a, b))
    return out


def default_value(field, existing_value, imported_value):
    """Pre-selected merged value: notes are combined, other fields keep the existing value if set."""
    if field == "notes":
        return _join_notes(existing_value, imported_value)
    return existing_value if existing_value.strip() else imported_value


def _union(items, key=lambda x: x):
    out, seen = [], set()
    for item in items:
        k = key(item)
        if k not in seen:
            seen.add(k)
            out.append(item)
    return out


def _cite_key(c):
    return (c["source_id"], _norm(c.get("page")))


def _event_key(ev):
    return (ev["type"], _norm(ev["date"]), _norm(ev["place"]), _norm(ev["description"]))


def _merge_events(target, events):
    """Add events not already present; birth and death are joined into the existing one."""
    for ev in events:
        if ev["type"] in SINGLE_EVENTS and model.event_of(target, ev["type"]):
            mine = model.event_of(target, ev["type"])
            mine["sources"] = _union(mine["sources"] + ev["sources"], _cite_key)
            for attr in ("notes", "description"):
                mine[attr] = mine[attr] or ev[attr]
        elif _event_key(ev) not in {_event_key(e) for e in target["events"]}:
            target["events"].append(ev)


def _join_notes(a, b):
    return a if _norm(b) in ("", _norm(a)) else (b if not a.strip() else a.rstrip() + "\n\n" + b)


def _merge_person(target, other, values):
    resolved = {f: values.get(f, default_value(f, a, b)) for f, a, b in differences(target, other)}
    _merge_events(target, other["events"])
    for field, value in resolved.items():
        set_field(target, field, value)
    target["alternative_names"] = _union(target["alternative_names"] + other["alternative_names"], _norm)
    target["sources"] = _union(target["sources"] + other["sources"], _cite_key)
    target["media"] = _union(target["media"] + other["media"])
    target["gedcom_id"] = target["gedcom_id"] or other["gedcom_id"]
    target["gedcom_extra"] = target["gedcom_extra"] or other["gedcom_extra"]
    target["living"] = bool(target["living"]) and model.event_of(target, "DEAT") is None


def _find_family(tree, partners, children):
    child_ids = {c["person_id"] for c in children}
    for f in tree["families"].values():
        theirs = set(f["partners"])
        shares_child = bool(child_ids & {c["person_id"] for c in f["children"]})
        if partners and theirs == set(partners):
            return f
        if shares_child and (theirs <= set(partners) or set(partners) <= theirs):
            return f
    return None


def _remap_citations(record, source_map):
    for c in record["sources"]:
        c["source_id"] = source_map.get(c["source_id"], c["source_id"])
    for ev in record["events"]:
        for c in ev["sources"]:
            c["source_id"] = source_map.get(c["source_id"], c["source_id"])


def merge_trees(existing, imported, matches, values=None):
    """Return a new tree: `imported` merged into `existing`.

    matches: imported person id -> existing person id (unmatched people are added).
    values: (imported person id, field) -> chosen value for differing fields; missing fields keep
    the existing value, or the imported one where the existing tree has none.
    """
    values = values or {}
    tree, imp = copy.deepcopy(existing), copy.deepcopy(imported)

    source_map = {}
    by_title = {(_norm(s["title"]), _norm(s["citation"])): sid for sid, s in tree["sources"].items() if s["title"].strip()}
    for sid, s in imp["sources"].items():
        same = by_title.get((_norm(s["title"]), _norm(s["citation"])))
        if same:
            source_map[sid] = same
        else:
            tree["sources"][sid] = s
    tree["media"].update(imp["media"])
    for coll in ("people", "families"):
        for rec in imp[coll].values():
            _remap_citations(rec, source_map)

    person_map = {}
    for pid, p in imp["people"].items():
        target = matches.get(pid)
        if target in tree["people"]:
            person_map[pid] = target
            mine = {f: v for (i, f), v in values.items() if i == pid}
            _merge_person(tree["people"][target], p, mine)
        else:
            person_map[pid] = pid
            tree["people"][pid] = p

    for fam in imp["families"].values():
        partners = _union(person_map.get(p, p) for p in fam["partners"])
        children = _union(({**c, "person_id": person_map.get(c["person_id"], c["person_id"])} for c in fam["children"]),
                          lambda c: c["person_id"])
        target = _find_family(tree, partners, children)
        if target is None:
            fam["partners"], fam["children"] = partners, children
            tree["families"][fam["id"]] = fam
            continue
        target["partners"] = _union(target["partners"] + partners)
        target["children"] = _union(target["children"] + children, lambda c: c["person_id"])
        _merge_events(target, fam["events"])
        target["notes"] = _join_notes(target["notes"], fam["notes"])
        target["sources"] = _union(target["sources"] + fam["sources"], _cite_key)
        target["media"] = _union(target["media"] + fam["media"])
        target["gedcom_id"] = target["gedcom_id"] or fam["gedcom_id"]

    tree["gedcom_unknown_records"].extend(imp["gedcom_unknown_records"])
    return tree
