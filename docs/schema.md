# Data model (`data/tree.json`)

The whole tree is one UTF-8 JSON document, written atomically (temp file + `os.replace`)
with `indent=2`, sorted keys and a trailing newline, so it diffs cleanly under version control.

```json
{
  "schema_version": 1,
  "people":   { "<uuid>": { ...Person } },
  "families": { "<uuid>": { ...Family } },
  "sources":  { "<uuid>": { ...Source } },
  "media":    { "<uuid>": { ...Media } },
  "gedcom_unknown_records": [ ["0 @X1@ _CUSTOM", "1 NOTE ..."] ],
  "start_person": "<uuid> or empty: the person the tree view opens on"
}
```

Files with a different `schema_version` are rejected on load. Missing keys in older files are
filled with defaults.

## Person

| Field | Type | Notes |
|---|---|---|
| `id` | string | UUID4, stable across edits. |
| `given_names` | string | |
| `patronymic` | string | Отчество, e.g. `Петрович`. Trees saved before this field existed are migrated on load: a last given name ending in a patronymic suffix (`-вич`, `-вна`, `-ична`, `-ич`, `-ovich`, `-evna`, …) moves here. The edit form suggests one from the father's given name (`model.patronymic_from`), and quick-added children get it filled in. |
| `surname` | string | Current / primary surname. |
| `native_given_names`, `native_surname` | string | Same name in the native script (e.g. Cyrillic). Shown first when the UI language is Russian. |
| `portrait` | string | File name of the portrait in `data/portraits/`, or `""`. Named `<Given_Surname>_<birth date>.<ext>` (e.g. `Ivan_Petrov_1950-03-12.jpg`, `-2` suffix on collisions, `unknown` when no birth date); renamed automatically when the name or birth date changes. |
| `portrait_crop` | object | How the portrait sits in its circle, set with *Adjust* on the profile: `x`, `y` focal point in percent (0–100), `zoom` (1–5, 1 = cover) and `ratio` (image width/height). `{}` means centred; reset when a new portrait is set. |
| `birth_surname` | string | Maiden name, if different; shown in brackets after the surname. |
| `alternative_names` | string[] | Aliases, spellings. On load, variants whose words all appear in the main name fields or in an earlier variant (in any order, case- and ё/е-insensitive) are dropped. |
| `sex` | `"M"`, `"F"`, `"X"`, `"U"` or `""` | |
| `events` | Event[] | Person events (`BIRT`, `DEAT`, `BURI`, `CHR`, `RESI`, `OCCU`, `EVEN`). |
| `notes` | string | Free text. |
| `sources` | Citation[] | Person-level citations. |
| `media` | string[] | Media ids. |
| `living` | bool | Controls the "living" badge; exported as `_LIVING`. |
| `gedcom_id` | string | Xref from import (e.g. `@I12@`), reused on export. |
| `gedcom_extra` | string[] | Raw, unrecognised GEDCOM sub-lines (level-adjusted) preserved for re-export. |

## Family

| Field | Type | Notes |
|---|---|---|
| `id` | string | UUID4. |
| `partners` | string[] | 0–2 person ids; order is not significant. |
| `children` | `{person_id, relation}[]` | `relation` ∈ `birth`, `adopted`, `foster`, `step`. |
| `events` | Event[] | `MARR`, `DIV`, `ENGA`, `EVEN`. |
| `notes`, `sources`, `media`, `gedcom_id`, `gedcom_extra` | | As for Person. |

A person may belong to several families as partner (multiple marriages) and, rarely, to several
families as child (birth and adoptive parents).

## Event

```json
{ "type": "BIRT", "description": "", "date": "ABT 1852", "place": "Vellmoor", "notes": "", "sources": [Citation] }
```

`date` is stored **verbatim** as entered. Supported forms for sorting/validation: exact
(`12 MAR 1900`, `MAR 1900`, `1900`, or ISO `1900-03-12` / `1900-03`, written to GEDCOM as
`12 MAR 1900`), `ABT`/`CAL`/`EST`, `BEF`/`AFT`, `BET … AND …`, `FROM … TO …`,
and free-text phrases in parentheses. Unparseable dates are kept and reported as a warning.

## Citation

```json
{ "source_id": "<uuid>", "page": "p. 12", "notes": "" }
```

## Source

`id`, `title`, `citation` (author/publication), `repository`, `url`, `notes`.

## Media

`id`, `path` (basename only; the file is at `data/media/<path>`), `title`, `mime_type`.
Allowed types: JPEG, PNG, GIF, WebP, PDF.

## Directory layout

```
data/
  tree.json           the tree
  settings.json       display options, e.g. {"life_status": "deceased", "date_format": "iso"}
                      (life_status: none | deceased | both; date_format: iso = 1980-03-12 | text = 12 March 1980)
  media/              uploaded files, named <uuid>.<ext>
  portraits/          one portrait per person, named <Given_Surname>_<birth date>.<ext>
  backups/            tree-YYYYmmddTHHMMSSZ-<label>.json safety copies
  tmp/                pending GEDCOM imports (transient)
```
