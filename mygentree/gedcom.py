"""GEDCOM 5.5.1 import/export (GEDCOM 7 files are parsed best-effort).

Import produces new records with fresh UUIDs and keeps the original xref in
`gedcom_id`. Tags we do not model are kept verbatim in `gedcom_extra` (per
record) or `gedcom_unknown_records` (whole records) and written back on export.
See docs/gedcom.md for the supported subset.
"""

import mimetypes
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from . import model
from .dates import parse_date, to_gedcom

LINE_RE = re.compile(r"^(?P<level>\d{1,2})\s+(?:(?P<xref>@[^@\s]+@)\s+)?(?P<tag>[A-Za-z0-9_]+)(?:\s(?P<value>.*))?$")
MAX_LINE_VALUE = 200

PERSON_EVENT_TAGS = set(model.PERSON_EVENT_TYPES)
FAMILY_EVENT_TAGS = set(model.FAMILY_EVENT_TYPES)
PEDI_MAP = {"BIRTH": "birth", "ADOPTED": "adopted", "FOSTER": "foster", "STEP": "step"}


@dataclass
class Record:
    level: int
    tag: str
    value: str = ""
    xref: str = ""
    lineno: int = 0
    children: list = field(default_factory=list)

    def first(self, tag):
        for c in self.children:
            if c.tag == tag:
                return c
        return None

    def all(self, tag):
        return [c for c in self.children if c.tag == tag]

    def value_of(self, tag, default=""):
        c = self.first(tag)
        return c.value if c else default

    def raw_lines(self, base_level=None):
        """Re-serialise this record and its children as GEDCOM lines."""
        shift = 0 if base_level is None else base_level - self.level
        out = []

        def walk(rec):
            xref = f"{rec.xref} " if rec.xref else ""
            out.extend(_split_value(rec.level + shift, f"{xref}{rec.tag}", rec.value))
            for c in rec.children:
                walk(c)

        walk(self)
        return out


@dataclass
class Warning_:
    lineno: int
    record: str
    message: str


@dataclass
class ImportResult:
    tree: dict  # tree containing only the imported records
    warnings: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)  # (person_a_id, person_b_id, reason)
    version: str = ""
    lines: int = 0

    def stats(self):
        return {k: len(self.tree[k]) for k in ("people", "families", "sources", "media")}


class GedcomError(ValueError):
    pass


# ---------- parsing ----------

def parse(text):
    """Parse GEDCOM text into a list of level-0 Records. Raises GedcomError on fatal syntax."""
    text = text.lstrip("\ufeff")
    roots, stack, warnings = [], [], []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        m = LINE_RE.match(line.lstrip())
        if not m:
            raise GedcomError(f"line {lineno}: malformed GEDCOM line: {line[:60]!r}")
        level = int(m.group("level"))
        tag = m.group("tag").upper()
        value = m.group("value") or ""
        if level > len(stack):
            raise GedcomError(f"line {lineno}: level {level} jumps more than one deeper than previous line")
        del stack[level:]
        if tag in ("CONC", "CONT") and stack:
            parent = stack[-1]
            parent.value += ("\n" + value) if tag == "CONT" else value
            continue
        rec = Record(level, tag, value, m.group("xref") or "", lineno)
        if level == 0:
            roots.append(rec)
        else:
            stack[-1].children.append(rec)
        stack.append(rec)
    if not roots or roots[0].tag != "HEAD":
        raise GedcomError("file does not start with a HEAD record")
    if roots[-1].tag != "TRLR":
        warnings.append(Warning_(0, "TRLR", "file does not end with TRLR"))
    return roots, warnings


# ---------- import ----------

def import_gedcom(text, current_year=None):
    roots, syntax_warnings = parse(text)
    imp = _Importer(current_year or date.today().year)
    imp.warnings.extend(syntax_warnings)
    result = imp.run(roots)
    result.lines = text.count("\n") + 1
    return result


class _Importer:
    def __init__(self, current_year):
        self.tree = model.empty_tree()
        self.warnings = []
        self.current_year = current_year
        self.xref_map = {}  # gedcom xref -> our id
        self.notes = {}  # @N@ -> text
        self.repos = {}  # @R@ -> (name, url)
        self.pedi = {}  # (indi xref, fam xref) -> relation

    def warn(self, rec, message, label=None):
        self.warnings.append(Warning_(rec.lineno, label or rec.xref or rec.tag, message))

    def run(self, roots):
        version = ""
        head = roots[0]
        gedc = head.first("GEDC")
        if gedc:
            version = gedc.value_of("VERS")
            if version and not version.startswith("5.5"):
                self.warn(head, f"GEDCOM version {version} imported with the 5.5.1 reader; review warnings carefully")
        char = head.value_of("CHAR").upper()
        if char and char not in ("UTF-8", "UTF8", "ASCII", "ANSEL", "UNICODE"):
            self.warn(head, f"unexpected CHAR {char}; file decoded as UTF-8")

        # first pass: notes, repositories, xref allocation
        for rec in roots:
            if rec.tag == "NOTE" and rec.xref:
                self.notes[rec.xref] = rec.value
            elif rec.tag == "REPO" and rec.xref:
                self.repos[rec.xref] = (rec.value_of("NAME"), rec.value_of("WWW"))
            elif rec.tag in ("INDI", "FAM", "SOUR", "OBJE") and rec.xref:
                if rec.xref in self.xref_map:
                    self.warn(rec, f"duplicate cross-reference {rec.xref}; second record kept separately")
                self.xref_map[rec.xref] = model.new_id()

        for rec in roots:
            if rec.tag == "INDI":
                self.pre_scan_pedi(rec)

        for rec in roots:
            if rec.tag in ("HEAD", "TRLR", "SUBM", "SUBN") or (rec.tag in ("NOTE", "REPO") and rec.xref):
                continue
            if rec.tag == "INDI":
                self.indi(rec)
            elif rec.tag == "FAM":
                self.fam(rec)
            elif rec.tag == "SOUR":
                self.sour(rec)
            elif rec.tag == "OBJE":
                self.obje(rec)
            else:
                self.warn(rec, f"unknown record type {rec.tag} preserved verbatim")
                self.tree["gedcom_unknown_records"].append(rec.raw_lines())

        self.check_dangling()
        result = ImportResult(self.tree, self.warnings, find_duplicates(self.tree), version)
        return result

    # -- helpers --
    def resolve(self, rec, xref, expected):
        if xref not in self.xref_map:
            self.warn(rec, f"reference to missing {expected} record {xref}")
            return None
        return self.xref_map[xref]

    def note_text(self, parent):
        parts = []
        for n in parent.all("NOTE"):
            if n.value.startswith("@") and n.value.endswith("@"):
                if n.value in self.notes:
                    parts.append(self.notes[n.value])
                else:
                    self.warn(n, f"reference to missing NOTE {n.value}")
            else:
                parts.append(n.value)
        return "\n\n".join(p for p in parts if p)

    def citations(self, parent, label):
        out = []
        for s in parent.all("SOUR"):
            if s.value.startswith("@"):
                sid = self.resolve(s, s.value, "SOUR")
                if sid is None:
                    continue
            else:  # inline source text: create a source record
                src = model.new_source(title=s.value[:80], citation=s.value)
                self.tree["sources"][src["id"]] = src
                sid = src["id"]
                self.warn(s, "inline SOUR text converted to a source record", label)
            out.append(model.new_citation(sid, s.value_of("PAGE"), self.note_text(s)))
        return out

    def media_refs(self, parent, label):
        out = []
        for o in parent.all("OBJE"):
            if o.value.startswith("@"):
                mid = self.resolve(o, o.value, "OBJE")
                if mid:
                    out.append(mid)
            else:
                med = self.media_from(o)
                if med:
                    out.append(med["id"])
        return out

    def event(self, rec, allowed):
        ev = model.new_event(rec.tag, rec.value_of("DATE"), rec.value_of("PLAC"), self.note_text(rec))
        ev["sources"] = self.citations(rec, rec.tag)
        if rec.tag == "EVEN":
            ev["description"] = rec.value_of("TYPE")
        elif rec.value and rec.value != "Y":
            ev["description"] = rec.value
        if ev["date"] and not parse_date(ev["date"]).valid:
            self.warn(rec, f"date {ev['date']!r} not understood; kept verbatim")
        return ev

    def extras(self, rec, handled):
        out = []
        for c in rec.children:
            if c.tag not in handled:
                out.extend(c.raw_lines(base_level=1))
        return out

    def pre_scan_pedi(self, rec):
        for famc in rec.all("FAMC"):
            pedi = (famc.value_of("PEDI") or famc.value_of("_PEDI")).upper()
            if pedi:
                relation = PEDI_MAP.get(pedi)
                if relation is None:
                    self.warn(famc, f"unknown PEDI value {pedi!r}; treated as birth")
                    relation = "birth"
                self.pedi[(rec.xref, famc.value)] = relation

    # -- records --
    def indi(self, rec):
        pid = self.xref_map.get(rec.xref) or model.new_id()
        p = model.new_person(id=pid, gedcom_id=rec.xref)
        names = rec.all("NAME")
        if names:
            given, surname = _split_name(names[0])
            (p["given_names"], p["patronymic"]), p["surname"] = model.split_patronymic(given), surname
            for n in names[1:]:
                ntype = n.value_of("TYPE").lower()
                g, s = _split_name(n)
                if ntype in ("birth", "maiden") and not p["birth_surname"]:
                    p["birth_surname"] = s
                elif ntype == "native" and not (p["native_given_names"] or p["native_surname"]):
                    p["native_given_names"], p["native_surname"] = g, s
                else:
                    p["alternative_names"].append(" ".join(x for x in (g, s) if x))
        sex = rec.value_of("SEX").upper()[:1]
        if sex and sex not in ("M", "F", "X", "U"):
            self.warn(rec, f"unknown SEX value {sex!r}; recorded as unknown")
            sex = "U"
        p["sex"] = sex
        for c in rec.children:
            if c.tag in PERSON_EVENT_TAGS:
                p["events"].append(self.event(c, PERSON_EVENT_TAGS))
        p["notes"] = self.note_text(rec)
        p["sources"] = self.citations(rec, rec.xref)
        p["media"] = self.media_refs(rec, rec.xref)
        living_tag = rec.value_of("_LIVING").upper()
        if living_tag:
            p["living"] = living_tag == "Y"
        else:
            p["living"] = _guess_living(p, self.current_year)
        handled = PERSON_EVENT_TAGS | {"NAME", "SEX", "NOTE", "SOUR", "OBJE", "FAMC", "FAMS", "_LIVING", "CHAN"}
        p["gedcom_extra"] = self.extras(rec, handled)
        self.tree["people"][pid] = p

    def fam(self, rec):
        fid = self.xref_map.get(rec.xref) or model.new_id()
        f = model.new_family(id=fid, gedcom_id=rec.xref)
        for tag in ("HUSB", "WIFE"):
            for c in rec.all(tag):
                pid = self.resolve(c, c.value, "INDI")
                if pid and pid not in f["partners"]:
                    if len(f["partners"]) >= 2:
                        self.warn(c, "more than two partners; extra partner kept in gedcom_extra")
                        f["gedcom_extra"].extend(c.raw_lines(base_level=1))
                    else:
                        f["partners"].append(pid)
        for c in rec.all("CHIL"):
            pid = self.resolve(c, c.value, "INDI")
            if pid is None:
                continue
            if any(ch["person_id"] == pid for ch in f["children"]):
                self.warn(c, f"child {c.value} listed twice; duplicate dropped")
                continue
            relation = self.pedi.get((c.value, rec.xref), "birth")
            f["children"].append({"person_id": pid, "relation": relation})
        for c in rec.children:
            if c.tag in FAMILY_EVENT_TAGS:
                f["events"].append(self.event(c, FAMILY_EVENT_TAGS))
        f["notes"] = self.note_text(rec)
        f["sources"] = self.citations(rec, rec.xref)
        f["media"] = self.media_refs(rec, rec.xref)
        handled = FAMILY_EVENT_TAGS | {"HUSB", "WIFE", "CHIL", "NOTE", "SOUR", "OBJE", "CHAN"}
        f["gedcom_extra"].extend(self.extras(rec, handled))
        self.tree["families"][fid] = f

    def sour(self, rec):
        sid = self.xref_map.get(rec.xref) or model.new_id()
        s = model.new_source(id=sid, gedcom_id=rec.xref, title=rec.value_of("TITL"))
        s["citation"] = rec.value_of("TEXT") or rec.value_of("PUBL")
        repo = rec.first("REPO")
        if repo:
            if repo.value.startswith("@"):
                name, url = self.repos.get(repo.value, ("", ""))
                if repo.value not in self.repos:
                    self.warn(repo, f"reference to missing REPO {repo.value}")
                s["repository"], s["url"] = name, url
            else:
                s["repository"] = repo.value
        s["url"] = s["url"] or rec.value_of("WWW")
        s["notes"] = self.note_text(rec)
        s["gedcom_extra"] = self.extras(rec, {"TITL", "TEXT", "PUBL", "REPO", "NOTE", "WWW", "CHAN"})
        self.tree["sources"][sid] = s

    def obje(self, rec):
        mid = self.xref_map.get(rec.xref) or model.new_id()
        med = self.media_from(rec, mid)
        if med is None:
            self.tree["gedcom_unknown_records"].append(rec.raw_lines())

    def media_from(self, rec, mid=None):
        file_ = rec.first("FILE")
        if file_ is None:
            self.warn(rec, "OBJE without FILE preserved verbatim")
            return None
        path = file_.value.replace("\\", "/").rsplit("/", 1)[-1]
        if path != file_.value:
            self.warn(rec, f"media path {file_.value!r} reduced to file name {path!r}; copy the file into data/media")
        form = (file_.value_of("FORM") or rec.value_of("FORM")).lower()
        mime = mimetypes.guess_type(path)[0] or (mimetypes.guess_type("x." + form)[0] if form else "") or ""
        med = model.new_media(id=mid or model.new_id(), gedcom_id=rec.xref, path=path, mime_type=mime,
                              title=file_.value_of("TITL") or rec.value_of("TITL"))
        self.tree["media"][med["id"]] = med
        return med

    def check_dangling(self):
        people = self.tree["people"]
        for f in self.tree["families"].values():
            f["partners"] = [p for p in f["partners"] if p in people]
            f["children"] = [c for c in f["children"] if c["person_id"] in people]


def _split_name(name_rec):
    given = name_rec.value_of("GIVN")
    surname = name_rec.value_of("SURN")
    m = re.match(r"^(?P<given>[^/]*)(?:/(?P<surname>[^/]*)/)?(?P<suffix>.*)$", name_rec.value.strip())
    if m:
        given = given or " ".join((m.group("given") or "").split() + (m.group("suffix") or "").split())
        surname = surname or (m.group("surname") or "").strip()
    return model.strip_placeholders(given), model.strip_placeholders(surname)


def _guess_living(person, current_year):
    if model.event_of(person, "DEAT") or model.event_of(person, "BURI"):
        return False
    birth = model.event_of(person, "BIRT")
    year = parse_date(birth["date"]).year() if birth else None
    return year is None or current_year - year < 110


def find_duplicates(tree, against=None):
    """Return (id_a, id_b, reason) for people with the same normalised name and birth year.

    Without `against`, compares people in `tree` with each other. With `against`,
    returns only pairs (tree person, against person).
    """
    def key(p):
        birth = model.event_of(p, "BIRT")
        year = parse_date(birth["date"]).year() if birth else None
        return (p["given_names"].strip().lower(), p["surname"].strip().lower(), year)

    out = []
    index = {}
    for p in tree["people"].values():
        k = key(p)
        if not k[0] and not k[1]:
            continue
        if k in index:
            if against is None:
                out.append((index[k], p["id"], "same name and birth year"))
        else:
            index[k] = p["id"]
    if against is not None:
        for p in against["people"].values():
            k = key(p)
            if k in index:
                out.append((index[k], p["id"], "same name and birth year as an existing person"))
    return out


def merge_into(tree, imported):
    """Add every imported record to tree (IDs are fresh UUIDs so no collisions)."""
    for coll in ("people", "families", "sources", "media"):
        tree[coll].update(imported[coll])
    tree["gedcom_unknown_records"].extend(imported["gedcom_unknown_records"])
    return tree


# ---------- export ----------

def export_gedcom(tree, scope="all", focus_id=None, app_version="dev"):
    from . import tree_ops

    people = tree["people"]
    if scope == "ancestors":
        ids = tree_ops.ancestors_of(tree, focus_id, include_self=True)
    elif scope == "descendants":
        ids = tree_ops.descendants_of(tree, focus_id, include_self=True)
    else:
        ids = set(people)
    ids = {i for i in ids if i in people}
    fams = [f for f in tree["families"].values()
            if (set(f["partners"]) | {c["person_id"] for c in f["children"]}) & ids]
    # for partial scopes only keep families that connect selected people
    fams = [f for f in fams if scope == "all" or _family_relevant(f, ids, scope)]
    xref = _XrefAllocator(tree)

    used_sources, used_media = set(), set()
    for rec in [people[i] for i in ids] + fams:
        used_media.update(rec["media"])
        for c in rec["sources"]:
            used_sources.add(c["source_id"])
        for ev in rec["events"]:
            for c in ev["sources"]:
                used_sources.add(c["source_id"])
    used_sources = {s for s in used_sources if s in tree["sources"]}
    used_media = {m for m in used_media if m in tree["media"]}

    out = []
    now = datetime.now(timezone.utc)
    out += ["0 HEAD", "1 SOUR myGenTree", f"2 VERS {app_version}", "2 NAME myGenTree",
            f"1 DATE {now.day} {now.strftime('%b').upper()} {now.year}", f"2 TIME {now.strftime('%H:%M:%S')}",
            "1 SUBM @SUBM@", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8",
            "0 @SUBM@ SUBM", "1 NAME myGenTree user"]

    for pid in sorted(ids, key=lambda i: tree_ops.sort_key_name(people[i])):
        out += _export_person(tree, people[pid], xref, ids, fams)
    for f in sorted(fams, key=lambda f: xref.get("F", f)):
        out += _export_family(tree, f, xref, ids)
    repos = {}
    for sid in sorted(used_sources):
        out += _export_source(tree["sources"][sid], xref, repos)
    for rid, (name, url) in repos.items():
        out.append(f"0 {rid} REPO")
        out += _split_value(1, "NAME", name or url)
        if url:
            out += _split_value(1, "WWW", url)
    for mid in sorted(used_media):
        m = tree["media"][mid]
        out.append(f"0 {xref.get('M', m)} OBJE")
        out += _split_value(1, "FILE", m["path"])
        ext = m["path"].rsplit(".", 1)[-1].lower() if "." in m["path"] else "unknown"
        out.append(f"2 FORM {ext}")
        if m["title"]:
            out += _split_value(2, "TITL", m["title"])
    if scope == "all":
        for lines in tree["gedcom_unknown_records"]:
            out += lines
    out.append("0 TRLR")
    return "\n".join(out) + "\n"


def _family_relevant(fam, ids, scope):
    partners_in = [p for p in fam["partners"] if p in ids]
    children_in = [c for c in fam["children"] if c["person_id"] in ids]
    if scope == "ancestors":
        return bool(children_in)  # parents of selected people
    return bool(partners_in)  # descendants: unions of selected people


class _XrefAllocator:
    def __init__(self, tree):
        self.assigned = {}
        self.used = set()
        for coll in ("people", "families", "sources", "media"):
            for rec in tree[coll].values():
                gid = rec.get("gedcom_id", "")
                if gid and gid not in self.used and gid != "@SUBM@":
                    self.assigned[rec["id"]] = gid
                    self.used.add(gid)
        self.counter = 0

    def get(self, prefix, rec):
        if rec["id"] in self.assigned:
            return self.assigned[rec["id"]]
        while True:
            self.counter += 1
            cand = f"@{prefix}{self.counter}@"
            if cand not in self.used:
                break
        self.used.add(cand)
        self.assigned[rec["id"]] = cand
        return cand


def _split_value(level, tag, value):
    """Emit `level tag value` handling newlines (CONT) and long lines (CONC)."""
    value = value or ""
    lines = value.split("\n") if value else [""]
    out = []
    for i, part in enumerate(lines):
        chunks = [part[j:j + MAX_LINE_VALUE] for j in range(0, len(part), MAX_LINE_VALUE)] or [""]
        for k, chunk in enumerate(chunks):
            if i == 0 and k == 0:
                out.append(f"{level} {tag} {chunk}".rstrip() if chunk else f"{level} {tag}")
            elif k == 0:
                out.append(f"{level + 1} CONT {chunk}".rstrip())
            else:
                out.append(f"{level + 1} CONC {chunk}")
    return out


def _export_citations(level, citations, tree, xref):
    out = []
    for c in citations:
        src = tree["sources"].get(c["source_id"])
        if not src:
            continue
        out.append(f"{level} SOUR {xref.get('S', src)}")
        if c.get("page"):
            out += _split_value(level + 1, "PAGE", c["page"])
        if c.get("notes"):
            out += _split_value(level + 1, "NOTE", c["notes"])
    return out


def _export_event(ev, tree, xref):
    out = []
    if ev["type"] == "EVEN":
        out.append("1 EVEN")
        if ev["description"]:
            out += _split_value(2, "TYPE", ev["description"])
    elif ev["type"] in ("OCCU", "RESI") and ev["description"]:
        out += _split_value(1, ev["type"], ev["description"])
    else:
        # "1 DEAT Y": died, but neither date nor place is known (GEDCOM 5.5.1)
        bare = ev["type"] == "DEAT" and not (ev["date"] or ev["place"])
        out.append(f"1 {ev['type']}" + (" Y" if bare else ""))
        if ev["description"]:
            out += _split_value(2, "TYPE", ev["description"])
    if ev["date"]:
        out += _split_value(2, "DATE", to_gedcom(ev["date"]))
    if ev["place"]:
        out += _split_value(2, "PLAC", ev["place"])
    if ev["notes"]:
        out += _split_value(2, "NOTE", ev["notes"])
    out += _export_citations(2, ev["sources"], tree, xref)
    return out


def _export_person(tree, p, xref, ids, fams):
    out = [f"0 {xref.get('I', p)} INDI"]
    given = " ".join(x for x in (p["given_names"], p["patronymic"]) if x)  # no GEDCOM tag for patronymics
    out += _split_value(1, "NAME", f"{given} /{p['surname']}/".strip())
    if given:
        out += _split_value(2, "GIVN", given)
    if p["surname"]:
        out += _split_value(2, "SURN", p["surname"])
    if p["birth_surname"]:
        out += _split_value(1, "NAME", f"/{p['birth_surname']}/")
        out.append("2 TYPE birth")
    if p["native_given_names"] or p["native_surname"]:
        out += _split_value(1, "NAME", f"{p['native_given_names']} /{p['native_surname']}/".strip())
        out.append("2 TYPE native")
    for alt in p["alternative_names"]:
        out += _split_value(1, "NAME", alt)
        out.append("2 TYPE aka")
    if p["sex"]:
        out.append(f"1 SEX {p['sex']}")
    for ev in p["events"]:
        out += _export_event(ev, tree, xref)
    if p["notes"]:
        out += _split_value(1, "NOTE", p["notes"])
    out += _export_citations(1, p["sources"], tree, xref)
    for mid in p["media"]:
        if mid in tree["media"]:
            out.append(f"1 OBJE {xref.get('M', tree['media'][mid])}")
    for f in fams:
        for c in f["children"]:
            if c["person_id"] == p["id"]:
                out.append(f"1 FAMC {xref.get('F', f)}")
                if c["relation"] == "step":
                    out.append("2 _PEDI step")
                elif c["relation"] != "birth":
                    out.append(f"2 PEDI {c['relation']}")
        if p["id"] in f["partners"]:
            out.append(f"1 FAMS {xref.get('F', f)}")
    out.append(f"1 _LIVING {'Y' if p['living'] else 'N'}")
    out += p["gedcom_extra"]
    return out


def _export_family(tree, f, xref, ids):
    out = [f"0 {xref.get('F', f)} FAM"]
    partners = [tree["people"][p] for p in f["partners"] if p in ids]
    husb = next((p for p in partners if p["sex"] == "M"), None)
    wife = next((p for p in partners if p is not husb and p["sex"] == "F"), None)
    rest = [p for p in partners if p is not husb and p is not wife]
    if husb is None and rest:
        husb = rest.pop(0)
    if wife is None and rest:
        wife = rest.pop(0)
    if husb:
        out.append(f"1 HUSB {xref.get('I', husb)}")
    if wife:
        out.append(f"1 WIFE {xref.get('I', wife)}")
    for c in f["children"]:
        if c["person_id"] in ids:
            out.append(f"1 CHIL {xref.get('I', tree['people'][c['person_id']])}")
    for ev in f["events"]:
        out += _export_event(ev, tree, xref)
    if f["notes"]:
        out += _split_value(1, "NOTE", f["notes"])
    out += _export_citations(1, f["sources"], tree, xref)
    for mid in f["media"]:
        if mid in tree["media"]:
            out.append(f"1 OBJE {xref.get('M', tree['media'][mid])}")
    out += f["gedcom_extra"]
    return out


def _export_source(s, xref, repos):
    out = [f"0 {xref.get('S', s)} SOUR"]
    if s["title"]:
        out += _split_value(1, "TITL", s["title"])
    if s["citation"]:
        out += _split_value(1, "TEXT", s["citation"])
    if s["repository"] or s["url"]:
        key = (s["repository"], s["url"])
        rid = next((r for r, v in repos.items() if v == key), None)
        if rid is None:
            rid = f"@R{len(repos) + 1}@"
            repos[rid] = key
        out.append(f"1 REPO {rid}")
    if s["notes"]:
        out += _split_value(1, "NOTE", s["notes"])
    out += s["gedcom_extra"]
    return out


# ---------- syntax validation ----------

def validate_syntax(text):
    """Cheap structural check of a GEDCOM 5.5.1 file. Returns list of problem strings."""
    problems = []
    lines = text.splitlines()
    if not lines or lines[0] != "0 HEAD":
        problems.append("first line must be '0 HEAD'")
    if not lines or lines[-1] != "0 TRLR":
        problems.append("last line must be '0 TRLR'")
    defined, referenced = set(), []
    prev_level = -1
    for n, line in enumerate(lines, start=1):
        m = LINE_RE.match(line)
        if not m:
            problems.append(f"line {n}: malformed")
            continue
        level = int(m.group("level"))
        if level > prev_level + 1:
            problems.append(f"line {n}: level jump")
        prev_level = level
        if len(line) > 255:
            problems.append(f"line {n}: longer than 255 characters")
        if m.group("xref"):
            if m.group("xref") in defined:
                problems.append(f"line {n}: duplicate xref {m.group('xref')}")
            defined.add(m.group("xref"))
        value = m.group("value") or ""
        if re.fullmatch(r"@[^@]+@", value):
            referenced.append((n, value))
    for n, ref in referenced:
        if ref not in defined:
            problems.append(f"line {n}: reference to undefined {ref}")
    return problems
