"""Structural validation of a tree. Returns a list of Issue objects.

Errors mark data that is inconsistent (dangling references, cycles...).
Warnings mark data that is suspicious but kept as-is (odd dates, ages...).
"""

from dataclasses import dataclass

from . import model
from .dates import parse_date
from .storage import safe_name


@dataclass
class Issue:
    level: str  # "error" | "warning"
    record: str  # e.g. "person:<id>"
    message: str


def validate_tree(tree, media_dir=None, portrait_dir=None):
    issues = []
    people, families, media = tree["people"], tree["families"], tree["media"]

    def err(record, msg):
        issues.append(Issue("error", record, msg))

    def warn(record, msg):
        issues.append(Issue("warning", record, msg))

    # duplicate IDs across collections
    seen_ids = {}
    for coll in ("people", "families", "media"):
        for rid, rec in tree[coll].items():
            if rec.get("id") != rid:
                err(f"{coll}:{rid}", "record id field does not match its key")
            if rid in seen_ids:
                err(f"{coll}:{rid}", f"duplicate record id also used in {seen_ids[rid]}")
            seen_ids[rid] = coll

    def check_events(record_label, events, allowed):
        for ev in events:
            if not ev.get("type"):
                err(record_label, "event without type")
            elif ev["type"] not in allowed:
                warn(record_label, f"unusual event type {ev['type']!r}")
            if not parse_date(ev.get("date", "")).valid:
                warn(record_label, f"unparseable date {ev.get('date')!r} kept verbatim")

    for pid, p in people.items():
        label = f"person:{pid}"
        if not p["given_names"] and not p["surname"]:
            warn(label, "person has no name")
        if p["sex"] not in model.SEX_VALUES:
            err(label, f"invalid sex value {p['sex']!r}")
        check_events(label, p["events"], model.PERSON_EVENT_TYPES)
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
        parent_years = [model.event_year(people[p], "BIRT") for p in f["partners"] if p in people]
        for c in f["children"]:
            if c["person_id"] in people:
                cy = model.event_year(people[c["person_id"]], "BIRT")
                if cy is not None and any(py is not None and py > cy for py in parent_years):
                    warn(label, f"parent born after child {c['person_id']}")
        check_events(label, f["events"], model.FAMILY_EVENT_TYPES)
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

    in_cycle = _people_in_cycles(tree)
    for pid in people:
        if pid in in_cycle:
            err(f"person:{pid}", "person is their own ancestor (ancestry cycle)")

    for pid, p in people.items():
        for name in model.photo_files(p):
            if not safe_name(name):
                err(f"person:{pid}", f"unsafe portrait path {name!r}")
            elif portrait_dir is not None and not (portrait_dir / name).exists():
                warn(f"person:{pid}", f"portrait file {name!r} is missing on disk")

    for mid, m in media.items():
        label = f"media:{mid}"
        if not safe_name(m["path"]):
            err(label, f"unsafe media path {m['path']!r}")
        elif media_dir is not None and not (media_dir / m["path"]).exists():
            warn(label, f"media file {m['path']!r} is missing on disk")

    return issues


def _people_in_cycles(tree):
    """Ids of everyone who is their own ancestor, in one linear pass (Tarjan's strongly connected components)."""
    parents = {}
    for f in tree["families"].values():
        for c in f["children"]:
            parents.setdefault(c["person_id"], []).extend(f["partners"])
    index, low, on_stack, stack, found, counter = {}, {}, set(), [], set(), 0
    for root in parents:
        if root in index:
            continue
        work = [(root, iter(parents.get(root, ())))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            for nxt in it:
                if nxt == node:
                    found.add(node)
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(parents.get(nxt, ()))))
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    component = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.append(member)
                        if member == node:
                            break
                    if len(component) > 1:
                        found.update(component)
    return found


def _check_lifespan(person, label, warn):
    by, dy = model.event_year(person, "BIRT"), model.event_year(person, "DEAT")
    if by is not None and dy is not None:
        if dy < by:
            warn(label, "death before birth")
        elif dy - by > 110:
            warn(label, f"lifespan of {dy - by} years is unusually long")
    if person["living"] and model.event_of(person, "DEAT"):
        warn(label, "marked living but has a death event")


def errors(issues):
    return [i for i in issues if i.level == "error"]
