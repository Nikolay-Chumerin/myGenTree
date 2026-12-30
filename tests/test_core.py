import io
import json
import os
import re
import threading
import zipfile
from pathlib import Path

import pytest

from mygentree import kinship, model, report, report_formats, tree_ops
from mygentree.dates import normalize, parse_date, to_gedcom
from mygentree.storage import dumps, normalize_tree, write_atomic
from mygentree.validation import errors, validate_tree
from tests.conftest import make_tree


# ---------- storage ----------

def test_load_empty_dir_gives_empty_tree(storage):
    tree = storage.load()
    assert tree["people"] == {} and tree["schema_version"] == model.SCHEMA_VERSION
    assert storage.media_dir.is_dir() and storage.backup_dir.is_dir()


def test_undo_snapshots_are_pruned(storage):
    from datetime import datetime, timedelta, timezone
    storage.save(make_tree()[0])
    tokens = [storage.undo_snapshot().finish(f"action {i}", "/") for i in range(22)]
    kept = {f.name for f in storage.undo_dir.iterdir()}
    assert len(kept) == 20 and set(tokens[-20:]) == kept
    storage.undo_snapshot()  # never finished, e.g. the action failed
    storage.prune_undo(now=datetime.now(timezone.utc) + timedelta(hours=2))
    assert {f.name for f in storage.undo_dir.iterdir()} == kept
    storage.prune_undo(now=datetime.now(timezone.utc) + timedelta(days=8))
    assert not any(storage.undo_dir.iterdir())
    assert storage.undo(tokens[-1]) == (None, "gone")


def test_save_is_deterministic_and_roundtrips(storage):
    tree, gp, p, c = make_tree()
    storage.save(tree)
    first = storage.tree_path.read_text(encoding="utf-8")
    storage.save(storage.load())
    assert storage.tree_path.read_text(encoding="utf-8") == first
    assert first == dumps(tree)
    assert '"people"' in first and first.endswith("\n")
    assert not list(storage.data_dir.glob(".tree-*"))  # no temp files left


def test_save_replaces_atomically_under_concurrency(storage):
    def writer(n):
        t = model.empty_tree()
        t["people"] = {f"p{n}": model.new_person(id=f"p{n}")}
        storage.save(t)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    loaded = json.loads(storage.tree_path.read_text(encoding="utf-8"))
    assert len(loaded["people"]) == 1  # always a complete file from one writer


def test_backup_created_with_timestamp(storage):
    tree = model.empty_tree()
    assert storage.backup() is None
    storage.save(tree)
    path = storage.backup("import")
    assert path.exists() and path.name.startswith("tree-") and path.name.endswith("-import.json")
    assert storage.list_backups() == [path]


def test_load_rejects_wrong_schema(storage):
    storage.tree_path.write_text('{"schema_version": 99}', encoding="utf-8")
    with pytest.raises(ValueError):
        storage.load()


@pytest.mark.parametrize("given,split", [
    ("Иван Петрович", ("Иван", "Петрович")),
    ("Анна Кузьминична", ("Анна", "Кузьминична")),
    ("Nikolai Aleksandrovich", ("Nikolai", "Aleksandrovich")),
    ("Микаэла Муссуа", ("Микаэла Муссуа", "")),
    ("Johann Friedrich", ("Johann Friedrich", "")),
    ("Петрович", ("Петрович", "")),
])
def test_split_patronymic(given, split):
    assert model.split_patronymic(given) == split


@pytest.mark.parametrize("father,male,female", [
    ("Иван", "Иванович", "Ивановна"),
    ("Юрий Петрович", "Юрьевич", "Юрьевна"),
    ("Дмитрий", "Дмитриевич", "Дмитриевна"),
    ("Николай", "Николаевич", "Николаевна"),
    ("Игорь", "Игоревич", "Игоревна"),
    ("Никита", "Никитич", "Никитична"),
    ("Илья", "Ильич", "Ильинична"),
    ("Лев", "Львович", "Львовна"),
    ("John", "", ""),
])
def test_patronymic_from_father_name(father, male, female):
    assert (model.patronymic_from(father, "M"), model.patronymic_from(father, "F")) == (male, female)


def test_load_drops_alternative_names_that_repeat_the_name(storage):
    p = model.new_person(given_names="Мария", patronymic="Ивановна", surname="Петрова", birth_surname="Сидорова",
                         alternative_names=["Петрова Мария Ивановна", "Мария Сидорова", "Маша Петрова",
                                            "петрова маша", "Мария Ивановна Петрова-Водкина"])
    storage.save({"schema_version": 1, "people": {p["id"]: p}})
    assert storage.load()["people"][p["id"]]["alternative_names"] == ["Маша Петрова", "Мария Ивановна Петрова-Водкина"]


def test_load_moves_patronymic_out_of_given_names_once(storage):
    old = {k: v for k, v in model.new_person(given_names="Мария Ивановна", surname="Петрова").items() if k != "patronymic"}
    kept = model.new_person(given_names="Анна Ивановна")  # already has the field: left alone
    storage.tree_path.write_text(json.dumps({"schema_version": 1, "people": {old["id"]: old, kept["id"]: kept}}), "utf-8")
    people = storage.load()["people"]
    assert (people[old["id"]]["given_names"], people[old["id"]]["patronymic"]) == ("Мария", "Ивановна")
    assert (people[kept["id"]]["given_names"], people[kept["id"]]["patronymic"]) == ("Анна Ивановна", "")
    p = people[old["id"]]
    assert model.display_name(p) == "Мария Ивановна Петрова"
    assert model.display_name(p, patronymic=False) == "Мария Петрова"
    assert model.surname_first(p) == "Петрова Мария Ивановна"


def test_media_path_rejects_traversal(storage):
    with pytest.raises(ValueError):
        storage.media_path("../tree.json")
    with pytest.raises(ValueError):
        storage.media_path("sub/x.jpg")
    assert storage.media_path("a.jpg").parent == storage.media_dir.resolve()


def test_path_in_rejects_hidden_names_and_escaping_symlinks(storage):
    (storage.portrait_dir / "link.jpg").symlink_to(storage.tree_path)
    for name in (".hidden", "..", "", "a\\b.jpg", "link.jpg"):
        with pytest.raises(ValueError):
            storage.path_in("portraits", name)


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_write_atomic_is_owner_only(tmp_path):
    target = tmp_path / "secret.json"
    target.write_text("old")
    target.chmod(0o644)
    write_atomic(target, "new")
    assert target.read_text() == "new" and target.stat().st_mode & 0o777 == 0o600


# ---------- dates ----------

@pytest.mark.parametrize("text,kind,display", [
    ("12 MAR 1901", "exact", "12 March 1901"),
    ("MAR 1901", "exact", "March 1901"),
    ("1901", "exact", "1901"),
    ("ABT 1850", "about", "about 1850"),
    ("BEF 1900", "before", "before 1900"),
    ("AFT 1 JAN 1900", "after", "after 1 January 1900"),
    ("BET 1850 AND 1852", "between", "between 1850 and 1852"),
    ("FROM 1900 TO 1910", "from_to", "from 1900 to 1910"),
    ("(sometime in spring)", "phrase", "(sometime in spring)"),
    ("", "empty", ""),
    ("not a date", "invalid", "not a date"),
    ("32 JAN 1900", "invalid", "32 JAN 1900"),
    ("1977-07-29", "exact", "29 July 1977"),
    ("1977-07", "exact", "July 1977"),
    ("ABT 1977-7-9", "about", "about 9 July 1977"),
    ("BET 1970-01-01 AND 1977-07-29", "between", "between 1 January 1970 and 29 July 1977"),
    ("1977-02-30", "invalid", "1977-02-30"),
    ("1977-13-01", "invalid", "1977-13-01"),
])
def test_parse_date(text, kind, display):
    d = parse_date(text)
    assert d.kind == kind
    assert d.display() == display
    assert d.original == text


@pytest.mark.parametrize("typed, gedcom", [
    ("около 1850", "ABT 1850"),
    ("Ок. 1850", "ABT 1850"),
    ("до 1900", "BEF 1900"),
    ("после 1.2.1900", "AFT 1 FEB 1900"),
    ("12.03.1901", "12 MAR 1901"),
    ("03.1901", "MAR 1901"),
    ("9 мая 1945", "9 MAY 1945"),
    ("март 1901 г.", "MAR 1901"),
    ("between 1850 and 1852", "BET 1850 AND 1852"),
    ("между 1850 и 1852 гг.", "BET 1850 AND 1852"),
    ("с 1900 по 1910", "FROM 1900 TO 1910"),
    ("по 1910", "TO 1910"),
    ("abt 12.03.1850", "ABT 12 MAR 1850"),
    # already understood or unreadable: kept exactly as typed
    ("ABT 1850", "ABT 1850"),
    ("1850-03-12", "1850-03-12"),
    ("(в детстве)", "(в детстве)"),
    ("31.02.1900", "31.02.1900"),
    ("около", "около"),
    ("", ""),
])
def test_normalize_turns_everyday_dates_into_gedcom(typed, gedcom):
    assert normalize(typed) == gedcom
    if gedcom != typed:  # what is written is valid GEDCOM, exported unchanged
        assert parse_date(gedcom).valid and to_gedcom(gedcom) == gedcom


def test_date_sort_keys():
    assert parse_date("ABT 1850").sort_key() < parse_date("1851").sort_key()
    assert parse_date("100 B.C.").sort_key() < parse_date("50").sort_key()


# ---------- tree ops ----------

def test_relationship_queries():
    tree, gp, p, c = make_tree()
    assert [x for x, _ in tree_ops.parents_of(tree, c["id"])] == [p["id"]]
    assert tree_ops.parents_of(tree, c["id"])[0][1] == "adopted"
    assert tree_ops.ancestors_of(tree, c["id"]) == {p["id"], gp["id"]}
    assert tree_ops.descendants_of(tree, gp["id"]) == {p["id"], c["id"]}
    assert tree_ops.ancestors_of(tree, c["id"], max_depth=1) == {p["id"]}
    assert [x for x, _, _ in tree_ops.children_of(tree, gp["id"])] == [p["id"]]


def test_cycle_prevented():
    tree, gp, p, c = make_tree()
    fam = tree_ops.find_or_create_family(tree, [c["id"]])
    with pytest.raises(ValueError):
        tree_ops.add_child(tree, fam["id"], gp["id"])
    with pytest.raises(ValueError):
        tree_ops.add_child(tree, fam["id"], c["id"])


def test_add_partner_limits():
    tree, gp, p, c = make_tree()
    fam = tree_ops.families_as_partner(tree, p)[0] if False else tree_ops.families_as_partner(tree, p["id"])[0]
    other = model.new_person(given_names="Other")
    tree["people"][other["id"]] = other
    tree_ops.add_partner(tree, fam["id"], other["id"])
    third = model.new_person()
    tree["people"][third["id"]] = third
    with pytest.raises(ValueError):
        tree_ops.add_partner(tree, fam["id"], third["id"])
    with pytest.raises(ValueError):  # child cannot become partner of its own parents' family
        tree_ops.add_partner(tree, tree_ops.families_as_child(tree, p["id"])[0]["id"], c["id"])


def test_delete_person_removes_references_and_empty_families():
    tree, gp, p, c = make_tree()
    tree_ops.delete_person(tree, p["id"])
    assert p["id"] not in tree["people"]
    assert not errors(validate_tree(tree))
    # gp's family keeps its partner; c's family survives with zero partners
    assert len(tree["families"]) == 2
    assert tree_ops.parents_of(tree, c["id"]) == []
    tree_ops.delete_person(tree, c["id"])
    assert len(tree["families"]) == 1  # now-empty family dropped


def test_delete_media_cleans_references():
    tree, gp, p, c = make_tree()
    med = model.new_media(path="x.jpg", mime_type="image/jpeg")
    tree["media"][med["id"]] = med
    p["media"].append(med["id"])
    assert tree_ops.media_references(tree, med["id"]) == [("person", p["id"])]
    tree_ops.delete_media(tree, med["id"])
    assert not errors(validate_tree(tree))
    assert p["media"] == []


def test_load_drops_sources_from_older_trees():
    tree, gp, p, c = make_tree()
    tree["sources"] = {"s1": {"id": "s1", "title": "Register"}}
    p["sources"] = [{"source_id": "s1", "page": "p. 3", "notes": ""}]
    p["events"][0]["sources"] = [{"source_id": "s1", "page": "", "notes": ""}]
    tree = normalize_tree(json.loads(dumps(tree)))
    assert "sources" not in tree
    assert "sources" not in tree["people"][p["id"]] and "sources" not in tree["people"][p["id"]]["events"][0]
    assert not errors(validate_tree(tree))


def test_search_people():
    tree, gp, p, c = make_tree()
    assert [x["id"] for x in tree_ops.search_people(tree, "chi ld")] == [c["id"]]
    assert len(tree_ops.search_people(tree, "")) == 3


def test_pedigree_and_descendants_handle_missing_data():
    tree, gp, p, c = make_tree()
    ped = tree_ops.pedigree(tree, c["id"], 5)
    assert ped["parents"][0]["id"] == p["id"] and ped["parents"][0]["parents"][0]["id"] == gp["id"]
    assert ped["parents"][0]["relation"] == "adopted"
    assert ped["birth"] == "12 March 1980"
    desc = tree_ops.descendants(tree, gp["id"], 3)
    assert desc["unions"][0]["partner"] is None
    assert desc["unions"][0]["children"][0]["unions"][0]["children"][0]["id"] == c["id"]
    assert tree_ops.pedigree(tree, gp["id"], 0)["parents"] == []


def test_family_children_are_listed_oldest_first():
    tree, gp, p, c = make_tree()
    fam = tree_ops.families_as_partner(tree, p["id"])[0]
    undated = model.new_person(given_names="Undated")
    elder = model.new_person(given_names="Elder", events=[model.new_event("BIRT", "1975")])
    younger = model.new_person(given_names="Younger", events=[model.new_event("BIRT", "JAN 1990")])
    for x in (undated, younger, elder):
        tree["people"][x["id"]] = x
        tree_ops.add_child(tree, fam["id"], x["id"])
    expected = [elder["id"], c["id"], younger["id"], undated["id"]]
    graph = tree_ops.family_graph(tree, p["id"], 2)
    assert [ch["id"] for ch in next(f for f in graph["families"] if f["id"] == fam["id"])["children"]] == expected
    assert [ch["id"] for ch in tree_ops.descendants(tree, p["id"], 1)["unions"][0]["children"]] == expected


# ---------- validation ----------

def test_validation_detects_problems():
    tree, gp, p, c = make_tree()
    fam = tree_ops.families_as_partner(tree, p["id"])[0]
    fam["children"].append({"person_id": "missing", "relation": "birth"})
    fam["children"].append({"person_id": c["id"], "relation": "birth"})  # duplicate edge
    p["sex"] = "Q"
    p["events"].append(model.new_event("DEAT", "junk date"))
    tree["media"]["m1"] = model.new_media(id="m1", path="../etc/passwd")
    # forge a cycle directly
    gfam = tree_ops.families_as_partner(tree, gp["id"])[0]
    cfam = tree_ops.find_or_create_family(tree, [c["id"]])
    cfam["children"].append({"person_id": gp["id"], "relation": "birth"})
    msgs = [i.message for i in validate_tree(tree)]
    assert any("missing person" in m for m in msgs)
    assert any("same child listed twice" in m for m in msgs)
    assert any("invalid sex" in m for m in msgs)
    assert any("unparseable date" in m for m in msgs)
    assert any("unsafe media path" in m for m in msgs)
    assert any("ancestry cycle" in m for m in msgs)
    assert gfam  # silence unused


def test_validation_warns_not_errors_for_odd_ages():
    tree, gp, p, c = make_tree()
    p["events"].append(model.new_event("DEAT", "2100"))
    issues = validate_tree(tree)
    assert not errors(issues)
    assert any("unusually long" in i.message for i in issues)


def test_clean_tree_validates():
    tree, *_ = make_tree()
    assert validate_tree(tree) == []


def test_display_name_native_fallbacks():
    p = model.new_person(given_names="Peter", surname="Ent", native_given_names="Пётр", native_surname="Энт")
    assert model.display_name(p) == "Peter Ent"
    assert model.display_name(p, native=True) == "Пётр Энт"
    p["native_given_names"] = p["native_surname"] = ""
    assert model.display_name(p, native=True) == "Peter Ent"
    assert model.display_name(model.new_person(), native=True) == "(unnamed)"
    assert model.display_name(model.new_person(), words={"(unnamed)": "(имя неизвестно)"}) == "(имя неизвестно)"


def test_date_display_accepts_word_table():
    words = {"November": "ноября", "about": "ок.", "between": "между", "and": "и"}
    assert parse_date("12 NOV 1911").display(words) == "12 ноября 1911"
    assert parse_date("ABT 1848").display(words) == "ок. 1848"
    assert parse_date("BET 1850 AND 1852").display(words) == "между 1850 и 1852"
    assert parse_date("(some phrase)").display(words) == "(some phrase)"
    assert parse_date("12 NOV 1911").display() == "12 November 1911"


def test_load_dotenv_quotes_and_precedence(tmp_path, monkeypatch):
    from mygentree.__main__ import load_dotenv
    env = tmp_path / ".env"
    env.write_text("# comment\nA_TEST_HASH='scrypt:1$salt$hash'\nB_TEST=\"x y\"\nC_TEST=plain\nD_TEST=keep\n\n")
    monkeypatch.delenv("A_TEST_HASH", raising=False)
    monkeypatch.delenv("B_TEST", raising=False)
    monkeypatch.delenv("C_TEST", raising=False)
    monkeypatch.setenv("D_TEST", "already")
    load_dotenv(str(env))
    import os
    assert os.environ["A_TEST_HASH"] == "scrypt:1$salt$hash"
    assert os.environ["B_TEST"] == "x y" and os.environ["C_TEST"] == "plain"
    assert os.environ["D_TEST"] == "already"
    load_dotenv(str(tmp_path / "missing"))  # silently ignored


def test_portrait_stem_is_name_and_birthdate():
    p = model.new_person(given_names="Анна Мария", surname="О'Нил/Петрова", events=[model.new_event("BIRT", "ABT MAR 1950")])
    assert model.portrait_stem(p) == "Анна_Мария_О_Нил_Петрова_1950-03"
    assert model.portrait_stem(model.new_person(native_given_names="Иван")) == "Иван_unknown"
    assert model.portrait_stem(model.new_person()) == "unnamed_unknown"


def test_photos_are_cleaned_on_load():
    tree = model.empty_tree()
    tree["people"]["a"] = {"portrait": "main.jpg", "photos": [
        {"file": "main.jpg"}, {"file": "b.jpg", "crop": "bad"}, {"file": "b.jpg"}, "junk", {"crop": {}}]}
    person = normalize_tree(tree)["people"]["a"]
    assert person["photos"] == [{"file": "b.jpg", "crop": {}}]
    assert model.photo_files(person) == ["main.jpg", "b.jpg"]


def test_display_name_brackets_a_differing_maiden_surname():
    p = model.new_person(given_names="Мария", surname="Иванова", birth_surname="Петрова")
    assert model.display_name(p) == "Мария Иванова (Петрова)"
    p["birth_surname"] = "Иванова"
    assert model.display_name(p) == "Мария Иванова"


def test_person_summary_flags_deceased_when_death_event_exists():
    tree, gp, p, c = make_tree()
    assert tree_ops.person_summary(tree, p["id"])["deceased"] is False
    p["events"].append(model.new_event("DEAT", ""))
    assert tree_ops.person_summary(tree, p["id"])["deceased"] is True


def test_living_label_agrees_with_sex(tmp_path):
    from mygentree import create_app, i18n
    app = create_app({"DATA_DIR": str(tmp_path / "d"), "SECRET_KEY": "t", "ADMIN_PASSWORD": "x", "TESTING": True})
    with app.test_request_context(headers={"Cookie": "lang=ru"}):
        assert (i18n.living_label("M"), i18n.living_label("F"), i18n.living_label("")) == ("жив", "жива", "жив")
    with app.test_request_context(headers={"Cookie": "lang=en"}):
        assert i18n.living_label("F") == "living" == i18n.living_label("M")


def test_status_label_agrees_with_sex(tmp_path):
    from mygentree import create_app, i18n
    app = create_app({"DATA_DIR": str(tmp_path / "d"), "SECRET_KEY": "t", "ADMIN_PASSWORD": "x", "TESTING": True})
    with app.test_request_context(headers={"Cookie": "lang=ru"}):
        assert [i18n.status_label("living", s) for s in ("M", "F", "U")] == ["Жив", "Жива", "Жив(а)"]
        assert [i18n.status_label("deceased", s) for s in ("M", "F", "")] == ["Умер", "Умерла", "Умер(ла)"]
        assert i18n.status_label("unknown", "F") == "Неизвестно"
    with app.test_request_context(headers={"Cookie": "lang=en"}):
        assert i18n.status_label("deceased", "F") == "Deceased" and i18n.status_label("living", "M") == "Living"


# ---------- readable report ----------

def _links(report_):
    return {seg.anchor for s in report_.sections for e in s.entries for _l, segs in e.lines
            for seg in segs if isinstance(seg, report.Link)}


def test_report_scopes_and_depth():
    tree, gp, p, c = make_tree()
    assert set(report.select_people(tree, "ancestors", c["id"])) == {gp["id"], p["id"], c["id"]}
    assert report.select_people(tree, "ancestors", c["id"], depth=1) == {c["id"]: 0, p["id"]: -1}
    assert set(report.select_people(tree, "descendants", p["id"])) == {p["id"], c["id"]}
    assert set(report.select_people(tree, "all")) == set(tree["people"])


def test_report_default_fields_link_only_included_people():
    tree, gp, p, c = make_tree()
    rep = report.build_report(tree, "descendants", p["id"])
    assert rep.title == "Descendants of Par Ent" and rep.subtitle == "2 people"
    assert [s.heading for s in rep.sections] == ["Generation 0", "Generation +1"]
    first = rep.sections[0].entries[0]
    assert first.name == "Par Ent" and first.anchor == "p1"
    lines = dict(first.lines)
    assert lines["Birth"] == ["about 1950"]
    assert lines["Parents"] == ["Grand Parent"]  # outside the scope: plain text
    assert lines["Children"] == [report.Link("Chi Ld", "p2"), " (adopted)"]
    assert _links(rep) <= {e.anchor for s in rep.sections for e in s.entries}
    assert "Siblings" not in lines and "Notes" not in lines


def test_report_formats_link_to_existing_anchors():
    tree, gp, p, c = make_tree()
    rep = report.build_report(tree, "all", fields=report.FIELDS)
    md = report_formats.render(rep, "md").decode()
    assert re.findall(r"\]\(#(p\d+)\)", md) and set(re.findall(r"\]\(#(p\d+)\)", md)) <= set(re.findall(r'<a id="(p\d+)">', md))
    html = report_formats.render(rep, "html").decode()
    assert set(re.findall(r'href="#(p\d+)"', html)) <= set(re.findall(r'id="(p\d+)"', html))
    with zipfile.ZipFile(io.BytesIO(report_formats.render(rep, "docx"))) as zf:
        doc = zf.read("word/document.xml").decode()
    assert set(re.findall(r'w:anchor="(p\d+)"', doc)) <= set(re.findall(r'w:bookmarkStart [^>]*w:name="(p\d+)"', doc))


def test_report_pdf_needs_a_unicode_font(monkeypatch, tmp_path):
    tree = make_tree()[0]
    rep = report.build_report(tree, "all")
    monkeypatch.setattr(report_formats, "FONT_CANDIDATES", ())
    monkeypatch.setenv("PDF_FONT", str(tmp_path / "missing.ttf"))
    with pytest.raises(report_formats.FontMissing):
        report_formats.render(rep, "pdf")


def test_env_file_lookup_and_relative_data_dir(tmp_path, monkeypatch):
    from mygentree import __main__ as cli
    home, work = tmp_path / "cfg", tmp_path / "work"
    (home / "mygentree").mkdir(parents=True)
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    for var in ("ENV_FILE", "DATA_DIR", "CLI_TEST"):
        monkeypatch.delenv(var, raising=False)
    assert cli.configure() is None and "DATA_DIR" not in os.environ
    (home / "mygentree" / ".env").write_text("CLI_TEST=user\n")
    assert cli.configure() == home / "mygentree" / ".env"
    assert os.environ["DATA_DIR"] == str(home / "mygentree" / "data") and os.environ["CLI_TEST"] == "user"
    monkeypatch.delenv("DATA_DIR")
    (work / ".env").write_text("DATA_DIR=tree-data\n")  # the working directory wins
    assert cli.configure() == Path(".env") and os.environ["DATA_DIR"] == str(work / "tree-data")


def test_desktop_running_instance_ignores_stale_or_bad_file(tmp_path, monkeypatch):
    from mygentree import desktop
    monkeypatch.setattr(desktop.urllib.request, "urlopen", lambda url, timeout: pytest.fail(f"contacted {url}"))
    path = tmp_path / desktop.INSTANCE_FILE
    path.write_text(json.dumps({"url": "http://evil.example/desktop-login?token=t"}))
    assert desktop.running_instance(path) is None  # never contacts a non-local address
    monkeypatch.undo()
    path = tmp_path / desktop.INSTANCE_FILE
    assert desktop.running_instance(path) is None  # missing
    path.write_text("not json")
    assert desktop.running_instance(path) is None
    path.write_text(json.dumps({"url": "http://127.0.0.1:9/desktop-login?token=t"}))  # nothing listens on port 9
    assert desktop.running_instance(path) is None


@pytest.mark.parametrize("version,pid,outcome", [(None, 4321, "reopened"), ("0.0.1", None, "refused"), ("0.0.1", 4321, "replaced")])
def test_desktop_reopens_the_same_version_and_replaces_another(tmp_path, monkeypatch, capsys, version, pid, outcome):
    import waitress
    from mygentree import __version__, desktop
    url = "http://127.0.0.1:1234/desktop-login?token=t"
    (tmp_path / desktop.INSTANCE_FILE).write_text(json.dumps({"url": url, **({"pid": pid} if pid else {})}))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MYGENTREE_NO_BROWSER", "1")
    alive = [True]
    monkeypatch.setattr(desktop.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(json.dumps(
        {"status": "ok", "version": version or __version__}).encode()) if alive[0] else (_ for _ in ()).throw(OSError()))
    killed, opened, served = [], [], []
    monkeypatch.setattr(desktop.os, "kill", lambda p, sig: (killed.append((p, sig)), alive.__setitem__(0, False)))
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    monkeypatch.setattr(waitress, "create_server", lambda app, **kw: type("S", (), {
        "effective_port": 5678, "run": lambda self: (served.append(app), app.config["DESKTOP_QUIT"]())})())
    if outcome == "refused":
        with pytest.raises(SystemExit):
            desktop.main([])
        err = capsys.readouterr().err
        assert "myGenTree 0.0.1 is still running at http://127.0.0.1:1234/" in err and __version__ in err
    else:
        desktop.main([])
    assert opened == ([url] if outcome == "reopened" else [])
    assert killed == ([(4321, desktop.signal.SIGTERM)] if outcome == "replaced" else [])
    assert len(served) == (outcome == "replaced")


def test_desktop_remembers_data_folder(tmp_path, monkeypatch):
    from mygentree import desktop
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))  # Windows
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert desktop.choose_data_dir([]) == desktop.default_data_dir().resolve()  # nothing remembered yet
    assert tmp_path in desktop.default_data_dir().parents
    tree = tmp_path / "my tree"
    assert desktop.choose_data_dir([str(tree)]) == tree
    tree.mkdir()
    assert desktop.choose_data_dir([]) == tree  # picked up on the next start
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "env"))
    assert desktop.choose_data_dir([]) == tmp_path / "env"
    monkeypatch.delenv("DATA_DIR")
    tree.rmdir()  # e.g. a USB drive that is not connected: never fall back to an empty tree
    with pytest.raises(ValueError, match="not found"):
        desktop.choose_data_dir([])
    (tmp_path / "file").write_text("x")
    with pytest.raises(ValueError, match="is a file"):
        desktop.choose_data_dir([str(tmp_path / "file")])


def test_report_includes_partners_of_ancestors_and_descendants():
    tree, gp, p, c = make_tree()
    wife = model.new_person(given_names="Wi", surname="Fe")
    tree["people"][wife["id"]] = wife
    family = tree_ops.families_as_child(tree, c["id"])[0]
    family["partners"].append(wife["id"])
    for scope in ("ancestors", "descendants"):
        selected = report.select_people(tree, scope, p["id"])
        assert selected[wife["id"]] == 0
        rep = report.build_report(tree, scope, p["id"])
        focus = rep.sections[[s.heading for s in rep.sections].index("Generation 0")].entries[0]
        assert dict(focus.lines)["Partners"] == [report.Link("Wi Fe", "p3" if scope == "ancestors" else "p2")]


def test_report_family_scope_is_immediate_family_and_descendants():
    tree, gp, p, c = make_tree()
    wife, sister, in_law = (model.new_person(given_names=n) for n in ("Wife", "Sister", "InLaw"))
    for x in (wife, sister, in_law):
        tree["people"][x["id"]] = x
    tree_ops.families_as_child(tree, c["id"])[0]["partners"].append(wife["id"])
    tree_ops.add_child(tree, tree_ops.families_as_child(tree, p["id"])[0]["id"], sister["id"])
    tree_ops.find_or_create_family(tree, [sister["id"], in_law["id"]])
    assert report.select_people(tree, "family", p["id"]) == {
        p["id"]: 0, wife["id"]: 0, sister["id"]: 0, gp["id"]: -1, c["id"]: 1}
    assert c["id"] not in report.select_people(tree, "family", p["id"], depth=0)
    assert report.build_report(tree, "family", p["id"]).title == "Family and descendants of Par Ent"


def _kin_tree():
    tree = model.empty_tree()
    people = {}

    def person(name, sex, *parents):
        p = model.new_person(given_names=name, sex=sex)
        tree["people"][p["id"]] = p
        people[name] = p["id"]
        if parents:
            fam = tree_ops.find_or_create_family(tree, [people[x] for x in parents])
            tree_ops.add_child(tree, fam["id"], p["id"])

    def couple(a, b):
        tree_ops.find_or_create_family(tree, [people[a], people[b]])

    for args in [("Grandpa", "M"), ("Grandma", "F"), ("Dad", "M", "Grandpa", "Grandma"), ("Aunt", "F", "Grandpa", "Grandma"),
                 ("Mom", "F"), ("Me", "M", "Dad", "Mom"), ("Sis", "F", "Dad", "Mom"), ("Uncle", "M"),
                 ("Cousin", "F", "Aunt", "Uncle"), ("CousinKid", "M", "Cousin"), ("CousinX", "", "Aunt", "Uncle"),
                 ("Nephew", "M", "Sis"), ("NephewWife", "F"), ("Wife", "F"), ("Son", "M", "Me", "Wife"),
                 ("SonWifeDad", "M"), ("SonWife", "F", "SonWifeDad"), ("WifeGran", "F"), ("WifeMom", "F", "WifeGran"), ("WifeAunt", "F", "WifeGran")]:
        person(*args)
    for a, b in [("Aunt", "Uncle"), ("Nephew", "NephewWife"), ("Son", "SonWife")]:
        couple(a, b)
    tree_ops.add_child(tree, tree_ops.find_or_create_family(tree, [people["WifeMom"]])["id"], people["Wife"])
    for args in [("WifeSis", "F", "WifeMom"), ("WifeSisMan", "M"), ("DadEx", "F"), ("HalfBro", "M", "Dad", "DadEx"),
                 ("StepDad", "M"), ("StepSis", "F", "StepDad")]:
        person(*args)
    for a, b in [("WifeSis", "WifeSisMan"), ("Mom", "StepDad")]:
        couple(a, b)
    return tree, people


@pytest.mark.parametrize("name,en,ru", [
    ("Grandpa", "grandfather", "дедушка"), ("Aunt", "aunt", "тётя"), ("Uncle", "aunt's husband", "муж тёти"),
    ("Cousin", "first cousin", "двоюродная сестра"), ("CousinKid", "first cousin once removed", "двоюродный племянник"),
    ("CousinX", "first cousin", "двоюродный брат / двоюродная сестра"), ("Nephew", "nephew", "племянник"),
    ("NephewWife", "nephew's wife", "жена племянника"), ("Wife", "wife", "жена"), ("Son", "son", "сын"),
    ("SonWife", "daughter-in-law", "невестка"), ("WifeMom", "mother-in-law", "тёща"),
    ("WifeSis", "sister-in-law", "свояченица"), ("WifeAunt", "wife's aunt", "тётя жены"), ("Me", "", ""),
    ("WifeSisMan", "brother-in-law", "свояк"), ("HalfBro", "half-brother", "единокровный брат"),
    ("StepDad", "stepfather", "отчим"), ("StepSis", "stepsister", "сводная сестра"),
    ("SonWifeDad", "daughter-in-law's father", "сват"),
])
def test_kinship_terms(name, en, ru):
    tree, people = _kin_tree()
    found = tree_ops.kinship(tree, people["Me"]).find(people[name])
    sex = tree["people"][people[name]]["sex"]
    assert (kinship.describe(found, sex, "en"), kinship.describe(found, sex, "ru")) == (en, ru) if found else en == ru == ""


@pytest.mark.parametrize("kin,sex,en,ru", [
    (kinship.Kin("blood", 5, 0), "M", "3rd great-grandfather", "прапрапрадедушка"),
    (kinship.Kin("blood", 22, 22), "M", "21st cousin", "22-юродный брат"),
    (kinship.Kin("blood", 1, 1, half="F"), "F", "half-sister", "единоутробная сестра"),
    (kinship.Kin("spouse_relative_spouse", 1, 1, spouse_sex="M", relative_sex="M"), "F", "sister-in-law", "жена деверя"),
    (kinship.Kin("spouse_relative_spouse", 2, 1, spouse_sex="F", relative_sex="F"), "M", "wife's aunt's husband",
     "муж тёти жены"),
    (kinship.Kin("blood", 3, 5), "F", "second cousin twice removed", "четвероюродная внучка"),
    (kinship.Kin("blood", 3, 1), "M", "great-uncle", "двоюродный дедушка"),
    (kinship.Kin("blood", 1, 0, relation="step"), "F", "stepmother", "мачеха"),
    (kinship.Kin("spouse_relative", 1, 1, spouse_sex="M"), "F", "sister-in-law", "золовка"),
    (kinship.Kin("relative_spouse", 2, 2, relative_sex="M"), "F", "first cousin's wife", "жена двоюродного брата"),
])
def test_kinship_naming(kin, sex, en, ru):
    assert kinship.describe(kin, sex, "en") == en and kinship.describe(kin, sex, "ru") == ru


def test_report_kinship_field_is_optional():
    tree, people = _kin_tree()
    plain = report.build_report(tree, "family", people["Me"])
    assert all(e.kinship == "" for s in plain.sections for e in s.entries)
    rep = report.build_report(tree, "family", people["Me"], fields=("kinship",), lang="ru")
    headings = [e.heading for s in rep.sections for e in s.entries]
    assert any(h.endswith(". Me") for h in headings) and any(h.endswith(". Wife — жена") for h in headings)


def test_settings_file_defaults_and_validation(storage):
    assert storage.load_settings() == {"life_status": "deceased", "date_format": "iso"}
    storage.settings_path.write_text('{"life_status": "sometimes", "date_format": "roman", "other": 1}')
    assert storage.load_settings() == {"life_status": "deceased", "date_format": "iso"}
    storage.save_settings({"life_status": "both", "date_format": "text"})
    assert storage.load_settings() == {"life_status": "both", "date_format": "text"}


@pytest.mark.parametrize("value,text,iso", [
    ("12 MAR 1980", "12 March 1980", "1980-03-12"), ("MAR 1980", "March 1980", "1980-03"),
    ("1980-3-5", "5 March 1980", "1980-03-05"), ("ABT 950", "about 950", "about 0950"),
    ("BET 1850 AND 1855", "between 1850 and 1855", "between 1850 and 1855"),
    ("44 B.C.", "44 BC", "0044 BC"), ("(about Easter)", "(about Easter)", "(about Easter)")])
def test_display_date_formats(value, text, iso):
    from mygentree.dates import FORMAT_KEY, display_date
    assert display_date(value) == text
    assert display_date(value, {FORMAT_KEY: "iso"}) == iso


def test_dangling_start_person_is_dropped_on_load(storage):
    tree, gp, p, c = make_tree()
    tree["start_person"] = "gone"
    storage.save(tree)
    assert storage.load()["start_person"] == ""


def test_family_dates_scope_types_and_order():
    from mygentree import family_dates
    tree, gp, p, c = make_tree()
    spouse = model.new_person(given_names="Spo", surname="Use", events=[model.new_event("BIRT", "1 JAN 1951")])
    tree["people"][spouse["id"]] = spouse
    fam = tree_ops.find_or_create_family(tree, [p["id"], spouse["id"]])
    fam["events"].append(model.new_event("MARR", "5 JUN 1975", "Town, Land"))
    gp["events"].append(model.new_event("BIRT", "2 DEC 1920"))
    p["events"].append(model.new_event("DEAT", ""))  # undated: skipped
    p["events"].append(model.new_event("OCCU", "1970"))  # not an important-date type
    dates = family_dates.collect(tree, "descendants", p["id"])
    assert [(r.date, r.event, r.people) for r in dates.rows] == [
        ("about 1950", "Birth", "Par Ent"), ("1 January 1951", "Birth", "Spo Use"),
        ("5 June 1975", "Marriage", "Par Ent & Spo Use"), ("12 March 1980", "Birth", "Chi Ld")]
    assert dates.subtitle == "Descendants of Par Ent"
    calendar = family_dates.collect(tree, "all", order="calendar")
    assert [r.date for r in calendar.rows] == ["1 January 1951", "12 March 1980", "5 June 1975", "2 December 1920",
                                               "about 1950"]
    only_marriages = family_dates.collect(tree, "ancestors", c["id"], types=("MARR",))
    assert [r.event for r in only_marriages.rows] == ["Marriage"]


def test_family_dates_formats():
    from mygentree import family_dates
    rows = [family_dates.DateRow("1 May 1900", "Birth", "A | B", "Town, Land", ())]
    dates = family_dates.DateList("Important dates", "Family tree", rows)
    assert "1 May 1900  Birth: A | B — Town, Land" in family_dates.render(dates, "txt")
    assert "| 1 May 1900 | Birth | A \\| B | Town, Land |" in family_dates.render(dates, "md")
    out = family_dates.render(dates, "csv")
    assert out.startswith("\ufeffDate,Event,People,Place\r\n") and '"Town, Land"' in out


def test_data_repo_credentials_stay_out_of_args_and_messages(monkeypatch):
    import subprocess
    from mygentree import data_repo
    seen = {}

    def fake_run(cmd, env, **kw):
        seen.update(cmd=cmd, env=env, flags=kw.get("creationflags"))
        return subprocess.CompletedProcess(cmd, 128, "", "fatal: could not read from https://u:tok@host/r.git\n")

    monkeypatch.setattr(data_repo.subprocess, "run", fake_run)
    with pytest.raises(data_repo.DataRepoError) as exc:
        data_repo.clone("https://u:tok@host/r.git", "/tmp/x", branch="main", username="u", password="tok")
    assert "tok" not in str(exc.value) and "https://u@host/r.git" in str(exc.value)
    assert seen["env"]["GIT_CONFIG_VALUE_0"] == "Authorization: Basic dTp0b2s="
    assert "tok" not in " ".join(seen["cmd"][:-2]) and "--branch" in seen["cmd"]
    assert "BatchMode=yes" in seen["env"]["GIT_SSH_COMMAND"]
    assert seen["flags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console pop-ups on Windows


def test_sync_merge_combines_edits_to_different_details():
    import copy
    from mygentree import sync
    base_tree, gp, p, c = make_tree()
    base = {"tree": base_tree, "settings": {"date_format": "iso"}}
    local, remote = copy.deepcopy(base), copy.deepcopy(base)
    local["tree"]["people"][c["id"]]["events"][0]["date"] = "13 MAR 1980"     # same event, different details
    remote["tree"]["people"][c["id"]]["events"][0]["place"] = "Town"
    local["tree"]["people"][p["id"]]["notes"] = "local note"
    remote["tree"]["people"][p["id"]]["surname"] = "Remote"
    new_local, new_remote = model.new_person(given_names="L"), model.new_person(given_names="R")
    local["tree"]["people"][new_local["id"]] = new_local
    remote["tree"]["people"][new_remote["id"]] = new_remote
    remote["tree"]["people"][p["id"]]["alternative_names"] = ["Alias"]
    tree_ops.delete_person(remote["tree"], gp["id"])
    remote["settings"]["date_format"] = "text"

    merged, conflicts = sync.merge(base, local, remote)
    t = merged["tree"]
    assert conflicts == []
    assert t["people"][c["id"]]["events"][0] == {**c["events"][0], "date": "13 MAR 1980", "place": "Town"}
    assert t["people"][p["id"]]["notes"] == "local note" and t["people"][p["id"]]["surname"] == "Remote"
    assert t["people"][p["id"]]["alternative_names"] == ["Alias"]
    assert {new_local["id"], new_remote["id"]} <= set(t["people"]) and gp["id"] not in t["people"]
    assert merged["settings"]["date_format"] == "text"
    assert not errors(validate_tree(t))


def test_sync_merge_conflicts_follow_choices_and_repair_references():
    import copy
    from mygentree import sync
    base_tree, gp, p, c = make_tree()
    base = {"tree": base_tree, "settings": {}}
    local, remote = copy.deepcopy(base), copy.deepcopy(base)
    local["tree"]["people"][p["id"]]["given_names"] = "Mine"
    remote["tree"]["people"][p["id"]]["given_names"] = "Theirs"
    # remote deletes the grandparent; here the grandparent gets a new partner
    tree_ops.delete_person(remote["tree"], gp["id"])
    spouse = model.new_person(given_names="Spouse")
    local["tree"]["people"][spouse["id"]] = spouse
    tree_ops.find_or_create_family(local["tree"], [gp["id"], spouse["id"]])

    merged, conflicts = sync.merge(base, local, remote)
    assert [c.path for c in conflicts] == [("tree", "people", p["id"], "given_names")]
    assert conflicts[0].local == "Mine" and conflicts[0].remote == "Theirs"
    assert merged["tree"]["people"][p["id"]]["given_names"] == "Mine"  # default: this copy
    # the grandparent is still needed by the new family, so it comes back
    assert gp["id"] in merged["tree"]["people"] and not errors(validate_tree(merged["tree"]))

    merged, _ = sync.merge(base, local, remote, {conflicts[0].id: "remote"})
    assert merged["tree"]["people"][p["id"]]["given_names"] == "Theirs"
