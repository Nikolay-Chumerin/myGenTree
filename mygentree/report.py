"""Human-readable report: a (sub)tree flattened into a numbered list of people that link to each other.

``build_report`` turns the tree into a format-neutral ``Report``; ``report_formats`` renders it as
HTML, Markdown, DOCX or PDF. Pure Python: labels are translated by the ``t`` callable passed in.
"""

from dataclasses import dataclass, field

from . import kinship, model, tree_ops
from .dates import parse_date

SCOPES = ("all", "ancestors", "descendants", "family", "relatives")
# optional content per person, in display order; the name is always included
FIELDS = ("kinship", "dates", "places", "relatives", "siblings", "events", "names", "notes", "sources")
DEFAULT_FIELDS = ("dates", "relatives")
MAX_DEPTH = 99  # generations from the focus person; None = unlimited


@dataclass
class Link:
    """Text pointing at another entry of the same report."""
    text: str
    anchor: str


@dataclass
class Entry:
    number: int
    anchor: str
    name: str
    # (label, segments): a segment is plain text or a Link
    lines: list = field(default_factory=list)
    kinship: str = ""  # relationship to the focus person, e.g. "aunt"

    @property
    def heading(self):
        return f"{self.number}. {self.name}" + (f" — {self.kinship}" if self.kinship else "")


@dataclass
class Section:
    heading: str  # '' for an unsectioned list
    entries: list = field(default_factory=list)


@dataclass
class Report:
    title: str
    subtitle: str
    sections: list = field(default_factory=list)


def select_people(tree, scope, focus_id=None, depth=None):
    """{person id: generation relative to the focus} for the scope; generation is None for "all".

    Ancestors and descendants come with their partners (at the same generation), so every couple
    in the report is complete; the partners' own relatives are not added. "family" is the immediate
    family (parents, siblings, partners) plus the descendants and their partners.
    """
    if scope == "all":
        return {pid: None for pid in tree["people"]}
    walk = {"ancestors": dict(down=False, partners=False),
            "descendants": dict(up=False, partners=False),
            "family": dict(up=False, partners=False),
            "relatives": {}}[scope]
    selected = tree_ops.generations(tree, focus_id, depth, **walk)
    for pid, gen in list(selected.items()):
        for partner, _fid in tree_ops.partners_of(tree, pid):
            selected.setdefault(partner, gen)
    if scope == "family":
        for parent, _rel in tree_ops.parents_of(tree, focus_id):
            selected.setdefault(parent, -1)
        for fam in tree_ops.families_as_child(tree, focus_id):
            for child in fam["children"]:
                selected.setdefault(child["person_id"], 0)
    return {pid: gen for pid, gen in selected.items() if pid in tree["people"]}


def build_report(tree, scope, focus_id=None, depth=None, fields=DEFAULT_FIELDS, t=None, native=False, words=None,
                 lang="en"):
    """Report of the people in ``scope``; ``t(text, **kw)`` translates labels, ``words`` date words,
    ``lang`` picks the language of kinship terms."""
    t = t or (lambda text, **kw: text.format(**kw) if kw else text)
    people = tree["people"]
    selected = select_people(tree, scope, focus_id, depth)

    def name_of(pid):
        return model.display_name(people[pid], native, words)

    def order(pid):
        return (selected[pid] or 0, pid != focus_id, model.surname_sort_key(people[pid], native))

    ordered = sorted(selected, key=order)
    anchors = {pid: f"p{n}" for n, pid in enumerate(ordered, start=1)}
    writer = _EntryWriter(tree, set(fields), anchors, name_of, t, native, words)
    kin = kinship.Kinship(tree, focus_id) if "kinship" in fields and focus_id else None

    def kinship_of(pid):
        found = kin and kin.find(pid)
        return kinship.describe(found, people[pid]["sex"], lang) if found else ""

    sections = []
    for n, pid in enumerate(ordered, start=1):
        gen = selected[pid]
        heading = "" if gen is None else t("Generation {n}", n=_signed(gen))
        if not sections or sections[-1].heading != heading:
            sections.append(Section(heading))
        entry = Entry(n, anchors[pid], name_of(pid), writer.lines(people[pid]), kinship_of(pid))
        sections[-1].entries.append(entry)

    title = scope_title(scope, name_of(focus_id) if focus_id else "", t)
    return Report(title, t("{n} people", n=len(ordered)), sections)


def scope_title(scope, focus_name, t):
    """E.g. "Ancestors of Ivo Ashgrove"; "Family tree" for the whole tree."""
    if scope == "all":
        return t("Family tree")
    return t({"ancestors": "Ancestors of {name}", "descendants": "Descendants of {name}",
              "family": "Family and descendants of {name}",
              "relatives": "Relatives of {name}"}[scope], name=focus_name)


def _signed(n):
    return f"+{n}" if n > 0 else ("0" if n == 0 else f"−{-n}")


class _EntryWriter:
    """Builds the (label, segments) lines of one person for the selected fields."""

    def __init__(self, tree, fields, anchors, name_of, t, native, words):
        self.tree, self.fields, self.anchors = tree, fields, anchors
        self.name_of, self.t, self.native, self.words = name_of, t, native, words

    def person(self, pid, note=""):
        """Segments naming a person: a link when they are in the report, plain text otherwise."""
        name = self.name_of(pid)
        segment = Link(name, self.anchors[pid]) if pid in self.anchors else name
        return [segment, f" ({note})"] if note else [segment]

    def people_line(self, label, items):
        segments = []
        for pid, note in items:
            if pid not in self.tree["people"]:
                continue
            segments += ([", "] if segments else []) + self.person(pid, note)
        return [(self.t(label), segments)] if segments else []

    def event_text(self, event, with_date, with_place):
        parts = [parse_date(event["date"]).display(self.words) if with_date else "",
                 event["place"] if with_place else "", event["description"]]
        return ", ".join(p for p in parts if p)

    def lines(self, person):
        f, t, pid = self.fields, self.t, person["id"]
        out = []
        if f & {"dates", "places"}:
            for type_, label in (("BIRT", "Birth"), ("DEAT", "Death")):
                event = model.event_of(person, type_)
                text = self.event_text(event, "dates" in f, "places" in f) if event else ""
                if text or (type_ == "DEAT" and event):
                    out.append((t(label), [text or "†"]))
        if "names" in f:
            primary = model.join_name(person, self.native) or model.join_name(person, not self.native)
            other = model.join_name(person, not self.native)
            names = [n for n in [other] + model.distinct_alternative_names(person) if n and n != primary]
            if names:
                out.append((t("Also known as"), ["; ".join(names)]))
        if "relatives" in f:
            out += self.people_line("Parents", [(p, t(rel) if rel != "birth" else "")
                                                for p, rel in tree_ops.parents_of(self.tree, pid)])
            out += self.people_line("Partners", [(p, "") for p, _fid in tree_ops.partners_of(self.tree, pid)])
            out += self.people_line("Children", [(c, t(rel) if rel != "birth" else "")
                                                 for c, rel, _fid in tree_ops.children_of(self.tree, pid)])
        if "siblings" in f:
            siblings = {c["person_id"]: "" for fam in tree_ops.families_as_child(self.tree, pid)
                        for c in fam["children"] if c["person_id"] != pid}
            out += self.people_line("Siblings", siblings.items())
        if "events" in f:
            out += self.event_lines(person)
        if "notes" in f and person["notes"]:
            out.append((t("Notes"), [person["notes"]]))
        if "sources" in f:
            cited = [c for c in person["sources"] + [c for e in person["events"] for c in e["sources"]]
                     if c["source_id"] in self.tree["sources"]]
            titles = list(dict.fromkeys(
                self.tree["sources"][c["source_id"]]["title"] + (f", {c['page']}" if c["page"] else "") for c in cited))
            if titles:
                out.append((t("Sources"), ["; ".join(titles)]))
        return out

    def event_lines(self, person):
        """Events other than birth and death, then the events of each union (marriage, divorce…)."""
        t, out = self.t, []
        others = [e for e in person["events"] if e["type"] not in ("BIRT", "DEAT")]
        for event in sorted(others, key=lambda e: parse_date(e["date"]).sort_key()):
            text = self.event_text(event, True, True)
            if text:
                out.append((t(model.EVENT_LABELS.get(event["type"], "Other event")), [text]))
        for fam in tree_ops.families_as_partner(self.tree, person["id"]):
            partner = [p for p in fam["partners"] if p != person["id"] and p in self.tree["people"]]
            for event in fam["events"]:
                text = self.event_text(event, True, True)
                segments = ([text, " — "] if text else []) + (self.person(partner[0]) if partner else [])
                if segments:
                    out.append((t(model.EVENT_LABELS.get(event["type"], "Other event")), segments))
        return out
