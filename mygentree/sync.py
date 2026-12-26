"""Three-way merge of two copies of the tree for *Sync with data repository*. Pure Python.

``base`` is the copy both sides had after the last sync; ``local`` and ``remote`` are the current
copies. Records are matched by ID and merged field by field, so edits to different people, or to
different details of the same person, are combined. Lists are merged by item: events by type
(when a type occurs once), children by person, everything else by value. Only when both sides
changed the same detail differently is there a conflict; each conflict is settled by a choice
("local" or "remote", default "local").
"""

import copy
import hashlib
import json

MISSING = None  # a key or record that does not exist in that copy (JSON null is never a stored value)
ATOMIC = {"portrait_crop", "gedcom_extra", "gedcom_unknown_records"}  # replaced as a whole, never combined


class Conflict:
    def __init__(self, path, local, remote, choice):
        self.path, self.local, self.remote, self.choice = path, local, remote, choice
        self.id = conflict_id(path)


def conflict_id(path):
    return hashlib.sha1(json.dumps(list(path)).encode()).hexdigest()[:16]


class _Merger:
    def __init__(self, choices):
        self.choices = choices or {}
        self.conflicts = []
        self.deleted = set()  # record IDs deleted by an explicit choice

    def value(self, b, l, r, path):
        if l == r:
            return copy.deepcopy(l)
        if l == b:
            return copy.deepcopy(r)
        if r == b:
            return copy.deepcopy(l)
        if path[-1] not in ATOMIC:
            if isinstance(l, dict) and isinstance(r, dict) and (b is MISSING or isinstance(b, dict)):
                return self.dict(b or {}, l, r, path)
            if isinstance(l, list) and isinstance(r, list) and (b is MISSING or isinstance(b, list)):
                return self.list(b or [], l, r, path)
        conflict = Conflict(path, l, r, self.choices.get(conflict_id(path), "local"))
        self.conflicts.append(conflict)
        chosen = l if conflict.choice == "local" else r
        if chosen is MISSING and len(path) == 3:  # ("tree", collection, id)
            self.deleted.add(path[2])
        return copy.deepcopy(chosen)

    def dict(self, b, l, r, path):
        out = {}
        for key in list(l) + [k for k in r if k not in l]:
            merged = self.value(b.get(key), l.get(key), r.get(key), path + (key,))
            if merged is not MISSING:
                out[key] = merged
        return out

    def list(self, b, l, r, path):
        keyed = [_keyed(items, _key_kind(b, l, r)) for items in (b, l, r)]
        bm, lm, rm = keyed
        out = []
        for key in list(lm) + [k for k in rm if k not in lm]:
            merged = self.value(bm.get(key), lm.get(key), rm.get(key), path + (key,))
            if merged is not MISSING:
                out.append(merged)
        return out


def _key_kind(*lists):
    """How list items are matched: by "id", "person_id" (children), "type" (events, when unique) or value."""
    items = [item for items in lists for item in items]
    for field in ("id", "person_id", "type"):
        if items and all(isinstance(i, dict) and isinstance(i.get(field), str) for i in items) and \
                all(len({i[field] for i in lst}) == len(lst) for lst in lists):
            return field
    return None


def _keyed(items, kind):
    out, seen = {}, {}
    for item in items:
        if kind:
            key = item[kind]
        else:  # by value; repeated identical items are told apart by their position among equals
            text = json.dumps(item, sort_keys=True, ensure_ascii=False)
            seen[text] = seen.get(text, 0) + 1
            key = "=" + hashlib.sha1(f"{text}#{seen[text]}".encode()).hexdigest()[:12]
        out[key] = item
    return out


def merge(base, local, remote, choices=None):
    """Merge ``{"tree": …, "settings": …}`` documents; returns ``(merged, conflicts)``.

    Every conflict is listed (with the side its choice took); the caller asks the user about those
    whose ``id`` is not in ``choices``. Dangling references left by deletions are repaired.
    """
    merger = _Merger(choices)
    merged = merger.dict(base, local, remote, ())
    _repair(merged["tree"], local["tree"], remote["tree"], merger.deleted)
    return merged, merger.conflicts


def _repair(tree, local, remote, deleted):
    """A record one side deleted but the other side started to use again is brought back
    (unless the user chose to delete it); references that still point nowhere are dropped."""

    def present(coll, rid):
        if rid in tree[coll]:
            return True
        source = local[coll].get(rid) or remote[coll].get(rid)
        if source is None or rid in deleted:
            return False
        tree[coll][rid] = copy.deepcopy(source)
        changed[0] = True
        return True

    changed = [True]
    while changed[0]:
        changed[0] = False
        for fam in list(tree["families"].values()):
            fam["partners"] = [p for p in fam["partners"] if present("people", p)]
            fam["children"] = [c for c in fam["children"] if present("people", c["person_id"])]
        for coll in ("people", "families"):
            for rec in list(tree[coll].values()):
                rec["media"] = [m for m in rec["media"] if present("media", m)]
    if tree.get("start_person") and tree["start_person"] not in tree["people"]:
        tree["start_person"] = ""


def changed_records(before, after):
    """Number of people, families and media records that differ between two trees."""
    return sum(before[coll].get(rid) != after[coll].get(rid)
               for coll in ("people", "families", "media") for rid in set(before[coll]) | set(after[coll]))
