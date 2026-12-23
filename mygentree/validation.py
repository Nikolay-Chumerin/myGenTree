"""Structural validation of a tree. Returns a list of Issue objects.

Errors mark data that is inconsistent (dangling references, cycles...).
Warnings mark data that is suspicious but kept as-is (odd dates, ages...).
"""

from dataclasses import dataclass

from . import model
from .dates import parse_date


@dataclass
class Issue:
    level: str  # "error" | "warning"
    record: str  # e.g. "person:<id>"
    message: str


def validate_tree(tree, media_dir=None, portrait_dir=None):
    issues = []
    people, families, sources, media = tree["people"], tree["families"], tree["sources"], tree["media"]

    def err(record, msg):
        issues.append(Issue("error", record, msg))

    def warn(record, msg):
        issues.append(Issue("warning", record, msg))

    # duplicate IDs across collections
    seen_ids = {}
    for coll in ("people", "families", "sources", "media"):
        for rid, rec in tree[coll].items():
            if rec.get("id") != rid:
                err(f"{coll}:{rid}", "record id field does not match its key")
            if rid in seen_ids:
                err(f"{coll}:{rid}", f"duplicate record id also used in {seen_ids[rid]}")
            seen_ids[rid] = coll

    def check_citations(record_label, citations):
        for c in citations:
            if c.get("source_id") not in sources:
                err(record_label, f"citation references missing source {c.get('source_id')!r}")

    def check_events(record_label, events, allowed):
        for ev in events:
            if not ev.get("type"):
                err(record_label, "event without type")
            elif ev["type"] not in allowed:
                warn(record_label, f"unusual event type {ev['type']!r}")
            if not parse_date(ev.get("date", "")).valid:
                warn(record_label, f"unparseable date {ev.get('date')!r} kept verbatim")
            check_citations(record_label, ev.get("sources", []))

    for pid, p in people.items():
        label = f"person:{pid}"
        if not p["given_names"] and not p["surname"]:
            warn(label, "person has no name")
        if p["sex"] not in model.SEX_VALUES:
            err(label, f"invalid sex value {p['sex']!r}")
        check_events(label, p["events"], model.PERSON_EVENT_TYPES)
        check_citations(label, p["sources"])
        for mid in p["media"]:
            if mid not in media:
                err(label, f"references missing media {mid!r}")
        _check_lifespan(p, label, warn)

    for fid, f in families.items():
        label = f"family:{fid}"
        if len(f["partners"]) > 2:
            err(label, "more than two partners")
        if len(set(f["partners"])) != len(f["partners"]):
            err(label, "same person listed twice as partner")
        for pid in f["partners"]:
            if pid not in people:
                err(label, f"partner references missing person {pid!r}")
        child_ids = [c["person_id"] for c in f["children"]]
        if len(set(child_ids)) != len(child_ids):
            err(label, "same child listed twice")
        for c in f["children"]:
            if c["person_id"] not in people:
                err(label, f"child references missing person {c['person_id']!r}")
            if c["person_id"] in f["partners"]:
                err(label, "a partner is also listed as a child of the same family")
            if c.get("relation") not in model.CHILD_RELATIONS:
                err(label, f"invalid child relation {c.get('relation')!r}")
        if not f["partners"] and not f["children"]:
            warn(label, "empty family")
        parent_years = [_birth_year(people[p]) for p in f["partners"] if p in people]
        for c in f["children"]:
            if c["person_id"] in people:
                cy = _birth_year(people[c["person_id"]])
                if cy is not None and any(py is not None and py > cy for py in parent_years):
                    warn(label, f"parent born after child {c['person_id']}")
        check_events(label, f["events"], model.FAMILY_EVENT_TYPES)
        check_citations(label, f["sources"])
        for mid in f["media"]:
            if mid not in media:
                err(label, f"references missing media {mid!r}")

    # duplicate partner sets
    seen_sets = {}
    for fid, f in families.items():
        key = tuple(sorted(f["partners"]))
        if len(key) == 2 and key in seen_sets:
            warn(f"family:{fid}", f"same partner pair as family {seen_sets[key]}")
        seen_sets.setdefault(key, fid)

    for pid in people:
        if _has_cycle(tree, pid):
            err(f"person:{pid}", "person is their own ancestor (ancestry cycle)")

    for pid, p in people.items():
        name = p["portrait"]
        if not name:
            continue
        if "/" in name or "\\" in name or name in (".", "..") or name.startswith("."):
            err(f"person:{pid}", f"unsafe portrait path {name!r}")
        elif portrait_dir is not None and not (portrait_dir / name).exists():
            warn(f"person:{pid}", f"portrait file {name!r} is missing on disk")

    for mid, m in media.items():
        label = f"media:{mid}"
        if not m["path"] or "/" in m["path"] or "\\" in m["path"] or m["path"] in (".", "..") or m["path"].startswith("."):
            err(label, f"unsafe media path {m['path']!r}")
        elif media_dir is not None and not (media_dir / m["path"]).exists():
            warn(label, f"media file {m['path']!r} is missing on disk")

    return issues


def _has_cycle(tree, start):
    from .tree_ops import parents_of

    stack = [pid for pid, _ in parents_of(tree, start)]
    seen = set()
    while stack:
        pid = stack.pop()
        if pid == start:
            return True
        if pid in seen or pid not in tree["people"]:
            continue
        seen.add(pid)
        stack.extend(p for p, _ in parents_of(tree, pid))
    return False


def _birth_year(person):
    birth = model.event_of(person, "BIRT")
    return parse_date(birth["date"]).year() if birth else None


def _check_lifespan(person, label, warn):
    birth = model.event_of(person, "BIRT")
    death = model.event_of(person, "DEAT")
    by = parse_date(birth["date"]).year() if birth else None
    dy = parse_date(death["date"]).year() if death else None
    if by is not None and dy is not None:
        if dy < by:
            warn(label, "death before birth")
        elif dy - by > 110:
            warn(label, f"lifespan of {dy - by} years is unusually long")
    if person["living"] and death:
        warn(label, "marked living but has a death event")


def errors(issues):
    return [i for i in issues if i.level == "error"]
