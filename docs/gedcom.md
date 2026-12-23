# GEDCOM support

myGenTree imports GEDCOM 5.5 / 5.5.1 (and parses GEDCOM 7 best-effort) and exports
**GEDCOM 5.5.1, UTF-8**.

## Import

Workflow: *Import* → upload → **preview** (people/families/sources counts, warnings, duplicates
against the current tree) → choose **Add** (merge into the current tree) or **Replace** (start
over; a `pre-import` backup is written first) → **Apply**. Apply refuses to run if the result
would fail validation (dangling references, cycles); the current data is left untouched.

Mapping:

| GEDCOM | myGenTree |
|---|---|
| `INDI` `NAME` (`Given /Surname/`, `GIVN`, `SURN`) | `given_names`, `surname`; a second `NAME` with `TYPE birth`/`maiden` → `birth_surname`, `TYPE native` → `native_given_names`/`native_surname`, other extra `NAME`s → `alternative_names` |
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
fresh internal UUID. Duplicate detection (same normalised name + birth year) only **reports**
candidates; nothing is merged automatically.

Character sets: UTF-8 (with or without BOM). Files that are not valid UTF-8 are decoded as Latin-1, which only approximates ANSEL.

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
