"""Relationship queries and mutations over the tree dict."""

from collections import deque

from . import model
from .kinship import Kinship
from .dates import parse_date


# ---------- queries ----------

def families_as_partner(tree, person_id):
    return [f for f in tree["families"].values() if person_id in f["partners"]]


def families_as_child(tree, person_id):
    return [f for f in tree["families"].values()
            if any(c["person_id"] == person_id for c in f["children"])]


def father_of(tree, person_id):
    """The male parent, preferring a birth father over adoptive/step ones; None if unknown."""
    fathers = [(rel != "birth", pid) for pid, rel in parents_of(tree, person_id)
               if pid in tree["people"] and tree["people"][pid]["sex"] == "M"]
    return tree["people"][min(fathers)[1]] if fathers else None


def parents_of(tree, person_id):
    """Return list of (parent_id, relation) pairs."""
    out = []
    for fam in families_as_child(tree, person_id):
        relation = next(c["relation"] for c in fam["children"] if c["person_id"] == person_id)
        for pid in fam["partners"]:
            out.append((pid, relation))
    return out


def children_of(tree, person_id):
    out = []
    for fam in families_as_partner(tree, person_id):
        for child in fam["children"]:
            out.append((child["person_id"], child["relation"], fam["id"]))
    return out


def partners_of(tree, person_id):
    out = []
    for fam in families_as_partner(tree, person_id):
        for pid in fam["partners"]:
            if pid != person_id:
                out.append((pid, fam["id"]))
    return out


def kinship(tree, focus_id):
    """A ``kinship.Kinship`` over this tree, to name how people are related to ``focus_id``."""
    people = tree["people"]
    return Kinship(focus_id,
                   parents=lambda pid: parents_of(tree, pid),
                   children=lambda pid: [child for child, _rel, _fid in children_of(tree, pid)],
                   partners=lambda pid: [partner for partner, _fid in partners_of(tree, pid)],
                   sex=lambda pid: people.get(pid, {}).get("sex", ""))


def ancestors_of(tree, person_id, include_self=False, max_depth=None):
    return _reachable(person_id, lambda pid: (p for p, _rel in parents_of(tree, pid)), include_self, max_depth)


def descendants_of(tree, person_id, include_self=False, max_depth=None):
    return _reachable(person_id, lambda pid: (c for c, _rel, _fid in children_of(tree, pid)), include_self, max_depth)


def _reachable(person_id, next_ids, include_self, max_depth):
    """Ids reached from ``person_id`` by following ``next_ids`` at most ``max_depth`` steps (breadth first)."""
    depth, queue = {person_id: 0}, deque([person_id])
    while queue:
        pid = queue.popleft()
        if max_depth is not None and depth[pid] >= max_depth:
            continue
        for nxt in next_ids(pid):
            if nxt not in depth:
                depth[nxt] = depth[pid] + 1
                queue.append(nxt)
    if not include_self:
        del depth[person_id]
    return set(depth)


def would_create_cycle(tree, parent_id, child_id):
    """True if making parent_id a parent of child_id creates an ancestry cycle."""
    return parent_id == child_id or parent_id in descendants_of(tree, child_id)


def media_references(tree, media_id):
    refs = []
    for p in tree["people"].values():
        if media_id in p["media"]:
            refs.append(("person", p["id"]))
    for f in tree["families"].values():
        if media_id in f["media"]:
            refs.append(("family", f["id"]))
    return refs


def portrait_users(tree, filename):
    """People whose main portrait or kept photos use ``filename`` in portraits/ (e.g. a group photo)."""
    return [p for p in tree["people"].values() if filename in model.photo_files(p)]


def person_summary(tree, person_id, native=False, words=None):
    """Small dict used by templates and the tree JSON."""
    p = tree["people"][person_id]
    birth = model.event_of(p, "BIRT")
    death = model.event_of(p, "DEAT")
    return {
        "id": p["id"],
        "name": model.display_name(p, native, words),
        "short": model.display_name(p, native, words, patronymic=False),
        "sex": p["sex"],
        "birth": parse_date(birth["date"]).display(words) if birth else "",
        "death": parse_date(death["date"]).display(words) if death else "",
        "living": p["living"],
        "deceased": death is not None,
        "portrait": bool(p["portrait"]),
        "crop": model.portrait_crop(p),
    }


def search_people(tree, query):
    """People whose names contain every word of ``query`` (case- and ё/е-insensitive), by surname."""
    words = model.fold(query).split()
    people = list(tree["people"].values())
    if words:
        def matches(p):
            hay = model.fold(" ".join([p["given_names"], p["patronymic"], p["surname"], p["native_given_names"],
                                       p["native_surname"], p["birth_surname"], *p["alternative_names"]]))
            return all(word in hay for word in words)
        people = [p for p in people if matches(p)]
    return sorted(people, key=model.surname_sort_key)


PEOPLE_FILTERS = ("living", "deceased", "no-dates", "no-portrait", "no-parents")
PEOPLE_SORTS = ("name", "birth", "death")


def list_people(tree, query="", sort="name", descending=False, filters=()):
    """The people list: ``search_people`` narrowed by every filter in ``filters`` and sorted by
    ``sort`` (unknown dates always last)."""
    people = search_people(tree, query)
    filters = set(filters)
    with_parents = set()
    if "no-parents" in filters:
        with_parents = {c["person_id"] for fam in tree["families"].values() if fam["partners"] for c in fam["children"]}

    def dated(p, tag):
        event = model.event_of(p, tag)
        return parse_date(event["date"]) if event and event["date"] else None

    def keep(p):
        deceased = model.event_of(p, "DEAT") is not None
        return (("living" not in filters or (p["living"] and not deceased))
                and ("deceased" not in filters or deceased)
                and ("no-dates" not in filters or not (dated(p, "BIRT") or dated(p, "DEAT")))
                and ("no-portrait" not in filters or not p["portrait"])
                and ("no-parents" not in filters or p["id"] not in with_parents))

    if filters:
        people = [p for p in people if keep(p)]
    if sort in ("birth", "death"):
        tag = "BIRT" if sort == "birth" else "DEAT"
        keyed = [(dated(p, tag), p) for p in people]
        known = [(d.sort_key(), p) for d, p in keyed if d and d.dates]
        known.sort(key=lambda kp: kp[0], reverse=descending)
        return [p for _, p in known] + [p for d, p in keyed if not (d and d.dates)]
    return people[::-1] if descending else people


def lifespan_years(person):
    """``1848–1911``, ``1950–`` or ``?–1911`` from the birth and death years; '' when neither is known."""
    birth, death = model.event_of(person, "BIRT"), model.event_of(person, "DEAT")
    born = parse_date(birth["date"]).year() if birth else None
    died = parse_date(death["date"]).year() if death else None
    if born is None and died is None:
        return ""
    return f"{born or '?'}–{died or ('?' if death else '')}"


def pick_summary(tree, person_id, native=False, words=None):
    """What a person picker shows to tell namesakes apart: name, years and parents."""
    p = tree["people"][person_id]
    parents = [tree["people"][pid] for pid, _ in parents_of(tree, person_id) if pid in tree["people"]]
    return {
        "id": p["id"],
        "name": model.display_name(p, native, words),
        "lifespan": lifespan_years(p),
        "parents": [model.display_name(q, native, words, patronymic=False) for q in parents],
        "portrait": bool(p["portrait"]),
        "crop": model.portrait_crop(p),
    }


# ---------- tree layout data ----------

def children_by_age(tree, fam):
    """A family's child links, oldest first; children without a known birth date keep their order, last."""
    def key(child):
        person = tree["people"].get(child["person_id"])
        return parse_date((model.event_of(person, "BIRT") or {}).get("date", "") if person else "").sort_key()
    return sorted(fam["children"], key=key)


def pedigree(tree, person_id, depth, native=False, words=None):
    """Nested dict: {person, parents: [pedigree...]} up to `depth` generations."""
    node = person_summary(tree, person_id, native, words)
    node["parents"] = []
    if depth > 0:
        seen = set()
        for parent_id, relation in parents_of(tree, person_id):
            if parent_id in seen or parent_id not in tree["people"]:
                continue
            seen.add(parent_id)
            sub = pedigree(tree, parent_id, depth - 1, native, words)
            sub["relation"] = relation
            node["parents"].append(sub)
    return node


def descendants(tree, person_id, depth, native=False, words=None):
    """Nested dict: {person, unions: [{partner, family_id, children: [...]}]}."""
    node = person_summary(tree, person_id, native, words)
    node["unions"] = []
    if depth > 0:
        for fam in families_as_partner(tree, person_id):
            partner_ids = [pid for pid in fam["partners"] if pid != person_id and pid in tree["people"]]
            union = {
                "family_id": fam["id"],
                "partner": person_summary(tree, partner_ids[0], native, words) if partner_ids else None,
                "children": [],
            }
            for child in children_by_age(tree, fam):
                if child["person_id"] in tree["people"]:
                    sub = descendants(tree, child["person_id"], depth - 1, native, words)
                    sub["relation"] = child["relation"]
                    union["children"].append(sub)
            node["unions"].append(union)
    return node


def generations(tree, person_id, depth=None, up=True, down=True, partners=True):
    """Generation offset (parents -1, children +1, partners 0) of everyone reachable from ``person_id``
    through the enabled kinds of link, at most ``depth`` generations away (None = unlimited)."""
    as_partner, as_child = {}, {}
    for fam in tree["families"].values():
        for pid in fam["partners"]:
            as_partner.setdefault(pid, []).append(fam)
        for child in fam["children"]:
            as_child.setdefault(child["person_id"], []).append(fam)
    gen, queue = {person_id: 0}, deque([person_id])
    while queue:
        pid = queue.popleft()
        steps = []
        if up:
            steps += [(f["partners"], -1) for f in as_child.get(pid, [])]
        if down:
            steps += [([c["person_id"] for c in f["children"]], 1) for f in as_partner.get(pid, [])]
        if partners:
            steps += [(f["partners"], 0) for f in as_partner.get(pid, [])]
        for ids, delta in steps:
            g = gen[pid] + delta
            for other in ids:
                if other not in gen and other in tree["people"] and (depth is None or abs(g) <= depth):
                    gen[other] = g
                    queue.append(other)
    return gen


def family_graph(tree, person_id, depth, native=False, words=None):
    """Everyone connected to person_id within `depth` generations up or down, plus the families
    linking them: {people: {id: summary}, families: [{id, partners, children: [{id, relation}]}]};
    each family's children are listed oldest first."""
    gen = generations(tree, person_id, depth)
    families = []
    for fam in tree["families"].values():
        partners = [p for p in fam["partners"] if p in gen]
        children = [{"id": c["person_id"], "relation": c["relation"]} for c in children_by_age(tree, fam)
                    if c["person_id"] in gen]
        if partners or children:
            families.append({"id": fam["id"], "partners": partners, "children": children})
    people = {pid: {**person_summary(tree, pid, native, words), "surname": tree["people"][pid]["surname"]} for pid in gen}
    return {"people": people, "families": families}


# ---------- mutations ----------

def find_or_create_family(tree, partner_ids):
    """Family with exactly this partner set (order-insensitive), created if absent."""
    wanted = sorted(partner_ids)
    for fam in tree["families"].values():
        if sorted(fam["partners"]) == wanted:
            return fam
    fam = model.new_family(partners=list(partner_ids))
    tree["families"][fam["id"]] = fam
    return fam


def add_child(tree, family_id, child_id, relation="birth"):
    fam = tree["families"][family_id]
    for partner in fam["partners"]:
        if would_create_cycle(tree, partner, child_id):
            raise ValueError("this would make a person their own ancestor")
    if child_id in fam["partners"]:
        raise ValueError("a person cannot be a child of their own union")
    for child in fam["children"]:
        if child["person_id"] == child_id:
            child["relation"] = relation
            return
    fam["children"].append({"person_id": child_id, "relation": relation})


def remove_child(tree, family_id, child_id):
    fam = tree["families"][family_id]
    fam["children"] = [c for c in fam["children"] if c["person_id"] != child_id]


def add_partner(tree, family_id, person_id):
    fam = tree["families"][family_id]
    if person_id in fam["partners"]:
        return
    if len(fam["partners"]) >= 2:
        raise ValueError("a family already has two partners")
    for child in fam["children"]:
        if would_create_cycle(tree, person_id, child["person_id"]):
            raise ValueError("this would make a person their own ancestor")
    fam["partners"].append(person_id)


def add_partner_with_children(tree, person_id, partner_id, child_ids):
    """Union of ``person_id`` and ``partner_id`` that the chosen children of ``person_id``'s unions without a
    known partner join, getting ``partner_id`` as their other parent. A union whose children are all chosen
    becomes that union itself (keeping its events); one emptied by the move and holding nothing else is
    dropped. Returns the union."""
    wanted = set(child_ids)
    lone = [f for f in families_as_partner(tree, person_id) if len(f["partners"]) == 1]
    whole = [f for f in lone if f["children"] and all(c["person_id"] in wanted for c in f["children"])]
    # of several, the one with its own records, then the largest, becomes the union
    base = max(whole, default=None, key=lambda f: (any(f[k] for k in ("events", "notes", "media")), len(f["children"])))
    if base:
        add_partner(tree, base["id"], partner_id)
    else:
        base = find_or_create_family(tree, [person_id, partner_id])
    for fam in lone:
        moving = [c for c in fam["children"] if c["person_id"] in wanted] if fam is not base else []
        for child in moving:
            add_child(tree, base["id"], child["person_id"], child["relation"])
            remove_child(tree, fam["id"], child["person_id"])
        if moving and not any(fam[k] for k in ("children", "events", "notes", "media", "gedcom_extra")):
            delete_family(tree, fam["id"])
    return base


def remove_partner(tree, family_id, person_id):
    fam = tree["families"][family_id]
    fam["partners"] = [p for p in fam["partners"] if p != person_id]


def delete_person(tree, person_id):
    """Remove a person and every reference to them; drop families left empty and media nobody else uses.

    Returns the removed media records; deleting their files is up to the caller."""
    person = tree["people"].pop(person_id)
    if tree["start_person"] == person_id:
        tree["start_person"] = ""
    for fam in list(tree["families"].values()):
        remove_partner(tree, fam["id"], person_id)
        remove_child(tree, fam["id"], person_id)
        if not fam["partners"] and not fam["children"]:
            del tree["families"][fam["id"]]
    orphaned = [tree["media"][m] for m in person["media"] if m in tree["media"] and not media_references(tree, m)]
    for media in orphaned:
        delete_media(tree, media["id"])
    return orphaned


def delete_family(tree, family_id):
    tree["families"].pop(family_id)


def merge_families(tree, source_id, target_id):
    """Fold union ``source_id`` into ``target_id`` (partners, children, events, notes, media)."""
    if source_id == target_id:
        raise ValueError("cannot merge a union with itself")
    src, dst = tree["families"][source_id], tree["families"][target_id]
    partners = dst["partners"] + [p for p in src["partners"] if p not in dst["partners"]]
    if len(partners) > 2:
        raise ValueError("a family already has two partners")
    for partner in partners:
        for child in src["children"] + dst["children"]:
            if would_create_cycle(tree, partner, child["person_id"]):
                raise ValueError("this would make a person their own ancestor")
    dst["partners"] = partners
    have = {c["person_id"] for c in dst["children"]}
    dst["children"] += [c for c in src["children"] if c["person_id"] not in have]
    dst["events"] += src["events"]
    dst["media"] += [m for m in src["media"] if m not in dst["media"]]
    dst["gedcom_extra"] += src["gedcom_extra"]
    dst["notes"] = "\n\n".join(n for n in (dst["notes"], src["notes"]) if n)
    delete_family(tree, source_id)


def delete_media(tree, media_id):
    tree["media"].pop(media_id)
    for coll in ("people", "families"):
        for rec in tree[coll].values():
            rec["media"] = [m for m in rec["media"] if m != media_id]
