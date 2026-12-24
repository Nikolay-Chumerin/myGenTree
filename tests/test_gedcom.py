from pathlib import Path

import pytest

from mygentree import dates, gedcom, merge, model, tree_ops
from tests.conftest import make_tree

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def by_gedcom_id(tree, coll, gid):
    return next(r for r in tree[coll].values() if r["gedcom_id"] == gid)


def test_import_551_creates_expected_records():
    res = gedcom.import_gedcom(load("sample551.ged"), current_year=2026)
    t = res.tree
    assert {k: len(res.tree[k]) for k in ("people", "families", "sources", "media")} == \
        {"people": 5, "families": 1, "sources": 1, "media": 1}
    assert res.version == "5.5.1"

    a = by_gedcom_id(t, "people", "@I1@")
    assert (a["given_names"], a["surname"], a["sex"]) == ("Aurelio", "Vantablack", "M")
    birth = model.event_of(a, "BIRT")
    assert birth["date"] == "12 MAR 1901" and birth["place"] == "Nowhere-upon-Sea, Fictionland"
    assert birth["sources"][0]["page"] == "p. 14"
    assert model.event_of(a, "DEAT")["date"] == "ABT 1975"
    assert model.event_of(a, "OCCU")["description"] == "Lighthouse keeper"
    even = model.event_of(a, "EVEN")
    assert even["description"] == "Emigration" and even["date"] == "BET 1920 AND 1922"
    assert a["notes"] == "Liked long walks\nand short sentences."
    assert a["living"] is False
    assert len(a["media"]) == 1 and t["media"][a["media"][0]]["path"] == "portrait.jpg"
    assert t["media"][a["media"][0]]["mime_type"] == "image/jpeg"
    assert a["gedcom_extra"] == ["1 _CUSTOM some vendor value", "2 _SUB nested custom"]

    b = by_gedcom_id(t, "people", "@I2@")
    assert b["birth_surname"] == "Umbra"
    assert b["alternative_names"] == ["Bea Q."]
    assert b["notes"] == "Shared note text with concatenation."
    assert b["living"] is False  # born 1905 -> older than 110

    c = by_gedcom_id(t, "people", "@I3@")
    fam = by_gedcom_id(t, "families", "@F1@")
    assert fam["partners"] == [a["id"], b["id"]]
    assert {ch["person_id"]: ch["relation"] for ch in fam["children"]} == {
        c["id"]: "adopted", by_gedcom_id(t, "people", "@I4@")["id"]: "birth"}
    assert c["living"] is True
    assert model.event_of(c, "RESI")["date"] == "FROM 1950 TO 1960"
    marr = model.event_of(fam, "MARR")
    assert marr["date"] == "2 FEB 1929" and marr["sources"]
    assert fam["notes"] == "Family note."

    d = by_gedcom_id(t, "people", "@I4@")
    assert model.event_of(d, "BIRT")["date"] == "(in the spring)"

    s = by_gedcom_id(t, "sources", "@S1@")
    assert s["title"] == "Parish register of Nowhere"
    assert s["citation"] == "Baptisms 1890-1910"
    assert s["repository"] == "Fictionland Archive"
    assert s["url"] == "https://example.invalid/archive"

    assert t["gedcom_unknown_records"] == [["0 @X1@ _VENDOR", "1 DATA opaque"]]
    assert any("_VENDOR" in w.message for w in res.warnings)


def test_import_drops_unknown_name_placeholders():
    text = ("0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME (1) /?/\n0 @I2@ INDI\n1 NAME Катя /(?)/\n"
            "0 @I3@ INDI\n1 NAME (?) /Гурпа/\n0 @I4@ INDI\n1 NAME Пётр /-/\n0 @I5@ INDI\n1 NAME Anne-Marie /O?Neil/\n0 TRLR\n")
    people = gedcom.import_gedcom(text, current_year=2026).tree["people"].values()
    names = sorted((p["given_names"], p["surname"]) for p in people)
    assert names == [("", ""), ("", "Гурпа"), ("Anne-Marie", "O?Neil"), ("Катя", ""), ("Пётр", "")]


def test_import_reports_duplicates_but_does_not_merge():
    res = gedcom.import_gedcom(load("sample551.ged"))
    assert len(res.tree["people"]) == 5
    assert len(res.duplicates) == 1
    a, b, reason = res.duplicates[0]
    assert {res.tree["people"][a]["gedcom_id"], res.tree["people"][b]["gedcom_id"]} == {"@I3@", "@I5@"}


def test_import_warnings_have_line_context():
    res = gedcom.import_gedcom(load("dangling.ged"))
    msgs = {(w.lineno, w.message) for w in res.warnings}
    assert (8, "reference to missing SOUR record @S9@") in msgs
    assert (11, "reference to missing INDI record @I99@") in msgs
    fam = next(iter(res.tree["families"].values()))
    assert len(fam["children"]) == 0 and len(fam["partners"]) == 1


def test_import_rejects_bad_levels():
    with pytest.raises(gedcom.GedcomError, match="line 6"):
        gedcom.import_gedcom(load("bad_levels.ged"))
    with pytest.raises(gedcom.GedcomError):
        gedcom.import_gedcom("this is not gedcom")


def test_import_gedcom7_best_effort():
    res = gedcom.import_gedcom(load("gedcom7.ged"))
    p = next(iter(res.tree["people"].values()))
    assert p["sex"] == "X" and p["surname"] == "Point-O"
    assert any("7.0" in w.message for w in res.warnings)


def test_export_validates_and_roundtrips():
    res = gedcom.import_gedcom(load("sample551.ged"), current_year=2026)
    text = gedcom.export_gedcom(res.tree, app_version="test")
    assert gedcom.validate_syntax(text) == []
    assert "1 CHAR UTF-8" in text and "2 VERS 5.5.1" in text
    # original xrefs and unknown data survive
    assert "0 @I1@ INDI" in text and "1 _CUSTOM some vendor value" in text
    assert "0 @X1@ _VENDOR" in text
    assert "2 PEDI adopted" in text

    again = gedcom.import_gedcom(text, current_year=2026)
    assert semantic(again.tree) == semantic(res.tree)


def test_export_scopes():
    tree, gp, p, c = make_tree()
    anc = gedcom.import_gedcom(gedcom.export_gedcom(tree, "ancestors", c["id"])).tree
    assert {x["given_names"] for x in anc["people"].values()} == {"Grand", "Par", "Chi"}
    anc_p = gedcom.import_gedcom(gedcom.export_gedcom(tree, "ancestors", p["id"])).tree
    assert {x["given_names"] for x in anc_p["people"].values()} == {"Grand", "Par"}
    desc = gedcom.import_gedcom(gedcom.export_gedcom(tree, "descendants", p["id"])).tree
    assert {x["given_names"] for x in desc["people"].values()} == {"Par", "Chi"}
    only_p = list(desc["people"].values())
    child = next(x for x in only_p if x["given_names"] == "Chi")
    assert tree_ops.parents_of(desc, child["id"])[0][1] == "adopted"


def test_export_handles_long_notes_and_step_children():
    tree, gp, p, c = make_tree()
    p["notes"] = "x" * 600 + "\nsecond line"
    fam = tree_ops.families_as_partner(tree, p["id"])[0]
    fam["children"][0]["relation"] = "step"
    p["sex"] = "X"
    text = gedcom.export_gedcom(tree)
    assert gedcom.validate_syntax(text) == []
    assert "2 _PEDI step" in text
    again = gedcom.import_gedcom(text).tree
    assert semantic(again) == semantic(tree)


def test_step_relation_and_living_roundtrip_via_custom_tags():
    tree, gp, p, c = make_tree()
    c["living"] = True
    gp["living"] = False
    again = gedcom.import_gedcom(gedcom.export_gedcom(tree), current_year=2026).tree
    people = {x["given_names"]: x for x in again["people"].values()}
    assert people["Chi"]["living"] is True and people["Grand"]["living"] is False


def test_undated_death_exported_as_deat_y_and_reimported():
    tree, gp, p, c = make_tree()
    gp["events"].append(model.new_event("DEAT"))
    text = gedcom.export_gedcom(tree)
    assert "1 DEAT Y" in text
    again = gedcom.import_gedcom(text, current_year=2026).tree
    grand = next(x for x in again["people"].values() if x["given_names"] == "Grand")
    assert model.event_of(grand, "DEAT") == model.event_of(gp, "DEAT")


def test_patronymic_exported_with_given_names_and_split_on_import():
    tree, gp, p, c = make_tree()
    gp["given_names"], gp["patronymic"] = "Иван", "Петрович"
    text = gedcom.export_gedcom(tree)
    assert "1 NAME Иван Петрович /Parent/" in text and "2 GIVN Иван Петрович" in text
    back = next(x for x in gedcom.import_gedcom(text, current_year=2026).tree["people"].values() if x["surname"] == "Parent")
    assert (back["given_names"], back["patronymic"]) == ("Иван", "Петрович")


def test_iso_dates_exported_in_gedcom_notation():
    tree, gp, p, c = make_tree()
    gp["events"] = [model.new_event("BIRT", "1977-07-29"), model.new_event("DEAT", "BET 2001-01 AND 2001-03-05")]
    text = gedcom.export_gedcom(tree)
    assert "2 DATE 29 JUL 1977" in text and "2 DATE BET JAN 2001 AND 5 MAR 2001" in text
    assert dates.to_gedcom("(1977-07-29 or so)") == "(1977-07-29 or so)"


def test_find_duplicates_against_existing():
    tree, gp, p, c = make_tree()
    imported = model.empty_tree()
    dup = model.new_person(given_names="Chi", surname="Ld", events=[model.new_event("BIRT", "1980")])
    imported["people"][dup["id"]] = dup
    dups = gedcom.find_duplicates(imported, against=tree)
    assert dups == [(dup["id"], c["id"], "same name and birth year as an existing person")]


def semantic(tree):
    """Compare the supported semantic content independent of IDs."""
    def name(pid):
        return model.display_name(tree["people"][pid])

    def cites(cs):
        return sorted((tree["sources"][c["source_id"]]["title"], c["page"], c["notes"]) for c in cs)

    def events(evs):
        return sorted((e["type"], e["description"], e["date"], e["place"], e["notes"], cites(e["sources"]))
                      for e in evs)

    people = sorted(
        (p["given_names"], p["surname"], p["birth_surname"], sorted(p["alternative_names"]), p["sex"],
         events(p["events"]), p["notes"], cites(p["sources"]),
         sorted(tree["media"][m]["path"] for m in p["media"]), p["living"], p["gedcom_extra"])
        for p in tree["people"].values())
    families = sorted(
        (sorted(name(x) for x in f["partners"]),
         sorted((name(c["person_id"]), c["relation"]) for c in f["children"]),
         events(f["events"]), f["notes"], cites(f["sources"]))
        for f in tree["families"].values())
    sources = sorted((s["title"], s["citation"], s["repository"], s["url"], s["notes"])
                     for s in tree["sources"].values())
    media = sorted((m["path"], m["title"], m["mime_type"]) for m in tree["media"].values())
    return {"people": people, "families": families, "sources": sources, "media": media,
            "unknown": sorted(map(tuple, tree["gedcom_unknown_records"]))}


def test_native_name_roundtrips_as_typed_name():
    tree, gp, p, c = make_tree()
    p["native_given_names"], p["native_surname"] = "Пётр", "Энт"
    text = gedcom.export_gedcom(tree)
    assert "1 NAME Пётр /Энт/\n2 TYPE native" in text
    again = gedcom.import_gedcom(text).tree
    back = next(x for x in again["people"].values() if x["given_names"] == "Par")
    assert (back["native_given_names"], back["native_surname"]) == ("Пётр", "Энт")
    assert back["alternative_names"] == []


# ---------- merging an imported tree ----------

MERGE_GED = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Par /Ent/
1 SEX M
1 BIRT
2 DATE 1950
2 PLAC Kyiv
1 DEAT
2 DATE 2020
1 OCCU Teacher
1 NOTE Imported note.
1 FAMS @F1@
0 @I2@ INDI
1 NAME Chi /Ld/
1 BIRT
2 DATE 12 MAR 1980
1 FAMC @F1@
0 @I3@ INDI
1 NAME New /Kid/
1 FAMC @F1@
0 @I4@ INDI
1 NAME Spo /Use/
1 SEX F
1 FAMS @F1@
0 @I5@ INDI
1 NAME Chi /Ld/
1 SEX F
1 BIRT
2 DATE 1930
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I4@
1 CHIL @I2@
1 CHIL @I3@
0 TRLR
"""


def test_merge_suggests_matches_by_name_year_and_sex():
    tree, gp, p, c = make_tree()
    imported = gedcom.import_gedcom(MERGE_GED).tree
    candidates, defaults = merge.suggest(tree, imported)
    par, chi, old_chi = (by_gedcom_id(imported, "people", g)["id"] for g in ("@I1@", "@I2@", "@I5@"))
    assert defaults == {par: p["id"], chi: c["id"]}
    # a namesake born 50 years earlier is offered but never pre-selected
    assert candidates[old_chi] == [c["id"]] and old_chi not in defaults


def test_merge_trees_resolves_fields_and_combines_the_rest():
    tree, gp, p, c = make_tree()
    imported = gedcom.import_gedcom(MERGE_GED).tree
    par, chi, kid, spouse = (by_gedcom_id(imported, "people", g)["id"] for g in ("@I1@", "@I2@", "@I3@", "@I4@"))
    assert [(f, a, b) for f, a, b in merge.differences(p, imported["people"][par])] == [
        ("sex", "", "M"), ("BIRT.date", "ABT 1950", "1950"), ("BIRT.place", "", "Kyiv"),
        ("DEAT.date", "", "2020"), ("notes", "", "Imported note.")]
    out = merge.merge_trees(tree, imported, {par: p["id"], chi: c["id"]}, {(par, "BIRT.date"): "ABT 1951"})
    merged = out["people"][p["id"]]
    assert model.event_of(merged, "BIRT")["date"] == "ABT 1951"  # edited by the user
    assert model.event_of(merged, "BIRT")["place"] == "Kyiv"  # filled from the import by default
    assert model.event_of(merged, "DEAT")["date"] == "2020" and model.event_of(merged, "OCCU")
    assert merged["sex"] == "M" and merged["notes"] == "Imported note."
    assert len(out["people"]) == 3 + 3 and kid in out["people"] and spouse in out["people"]
    assert par not in out["people"] and chi not in out["people"]
    # the imported couple joins the existing family of Par: the known child keeps its relation
    fam = next(f for f in out["families"].values() if p["id"] in f["partners"])
    assert set(fam["partners"]) == {p["id"], spouse}
    assert {(k["person_id"], k["relation"]) for k in fam["children"]} == {(c["id"], "adopted"), (kid, "birth")}
    assert tree["people"][p["id"]]["sex"] == ""  # inputs are not mutated
