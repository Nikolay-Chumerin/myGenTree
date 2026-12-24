# GEDCOM support

myGenTree imports GEDCOM 5.5 / 5.5.1 (and parses GEDCOM 7 best-effort) and exports
**GEDCOM 5.5.1, UTF-8**.

## Import

Workflow: *Import* → upload → **preview** (people/families/sources counts, warnings, duplicates
against the current tree) → choose **Add** (append everything as new people), **Merge** (see below) or
**Replace** (start over; a `pre-import` backup is written first) → **Apply**. Apply refuses to run if the result
would fail validation (dangling references, cycles); the current data is left untouched.

Mapping:

| GEDCOM | myGenTree |
|---|---|
| `INDI` `NAME` (`Given /Surname/`, `GIVN`, `SURN`) | `given_names`, `surname`; a last given name with a patronymic ending (`-вич`, `-вна`, `-ична`, `-ич`, `-ovich`, `-evna`, …) → `patronymic` (exported back as part of the given names, since GEDCOM has no patronymic tag); a second `NAME` with `TYPE birth`/`maiden` → `birth_surname`, `TYPE native` → `native_given_names`/`native_surname`, other extra `NAME`s → `alternative_names` |
| `SEX` | `sex` |
| `BIRT DEAT BURI CHR RESI OCCU EVEN` (+`DATE PLAC NOTE SOUR TYPE`) | person events; a death with neither date nor place is exported as `1 DEAT Y` |
| `FAM` `HUSB WIFE CHIL` | `partners`, `children` |
| `CHIL` … `PEDI` (`adopted/foster/step`, also `_PEDI`) | `children[].relation` |
| `MARR DIV ENGA EVEN` | family events |
| `SOUR` records (`TITL AUTH PUBL REPO NOTE`) | sources; inline `SOUR text` becomes a source record |
| `SOUR @X@` + `PAGE`/`NOTE` | citations |
| `NOTE` (inline, `CONC`, `CONT`, and `@N@` note records) | notes |
| `OBJE` `FILE`/`TITL`/`FORM` | media entry (basename only; **files are not copied**) |
| `_LIVING Y/N` | `living` (otherwise guessed: no death/burial and born < 110 years ago) |
| any other sub-tag | kept verbatim in `gedcom_extra` |
| any other level-0 record | kept in `gedcom_unknown_records` |

Not imported: `HEAD`, `SUBM`, `SUBN`, `TRLR`. Xrefs are kept in `gedcom_id`; every entity gets a
fresh internal UUID. Unknown-name placeholders that other programs write instead of an empty name
(`?`, `(?)`, `-`, `(1)`) are dropped from name parts. Duplicate detection (same normalised name + birth year) only **reports**
candidates; *Add* never merges.

Character sets: UTF-8 (with or without BOM). Files that are not valid UTF-8 are decoded as Latin-1, which only approximates ANSEL.

### Merge

*Merge* combines an external tree with the current one in two review steps:

1. **Match people.** Every imported person whose first given name and a surname (current, maiden
   or native spelling) match someone in your tree gets up to five candidates, ranked by birth/death
   year agreement, sex and other identical fields (contradicting years or sex count strongly
   against). The best non-conflicting match is pre-selected; pick another or choose
   "not in my tree, add as new". Imported people without a candidate are added.
2. **Resolve differences.** For each matched pair, the fields that differ (names, native names,
   sex, birth/death date and place, notes) are listed with both versions. Pick one or type the
   merged value; notes default to both texts combined, other fields to your tree's value.

Everything else is combined automatically: other events, alternative names, citations and media
are unioned; sources are deduplicated by title; a family is joined with an existing family that has
the same partners (or a subset of them plus a shared child). A `pre-merge` backup is written first
and the merge is refused if the result would fail validation. Family-level fields are not reviewed
individually (family notes are joined, events unioned).

## Export

*Export* → scope **All**, **Ancestors of …** or **Descendants of …** (partners of included people
are included so families stay complete). Output includes `HEAD` (`GEDC 5.5.1`, `CHAR UTF-8`, a
minimal `SUBM`), all entities in the scope, preserved `gedcom_extra`/unknown records (full export
only) and `TRLR`. Long values are split with `CONC`/`CONT` at 200 characters. Original xrefs are
reused where present; new ones are `@I1@`, `@F1@`, `@S1@`, `@M1@`.

Custom tags emitted: `_LIVING`, `_PEDI` (for `step`, which GEDCOM 5.5.1 `PEDI` lacks).

## Round trip

`import → export → import` is lossless for all fields in the table above; `tests/test_gedcom.py`
checks this. Fields outside the model survive through `gedcom_extra`.
