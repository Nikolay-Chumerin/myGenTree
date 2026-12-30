# Data model (`data/tree.json`)

The whole tree is one UTF-8 JSON document, written atomically (temp file + `os.replace`)
with `indent=2`, sorted keys and a trailing newline, so it diffs cleanly under version control.

```json
{
  "schema_version": 1,
  "people":   { "<uuid>": { ...Person } },
  "families": { "<uuid>": { ...Family } },
  "media":    { "<uuid>": { ...Media } },
  "gedcom_unknown_records": [ ["0 @X1@ _CUSTOM", "1 NOTE ..."] ],
  "start_person": "<uuid> or empty: the person the tree view opens on"
}
```

Files with a different `schema_version` are rejected on load. Missing keys in older files are
filled with defaults. Sources and citations are no longer part of the model: `sources` keys in
older files (top level, people, families, events) are dropped on load.

## Person

| Field | Type | Notes |
|---|---|---|
| `id` | string | UUID4, stable across edits. |
| `given_names` | string | |
| `patronymic` | string | Отчество, e.g. `Петрович`. Trees saved before this field existed are migrated on load: a last given name ending in a patronymic suffix (`-вич`, `-вна`, `-ична`, `-ич`, `-ovich`, `-evna`, …) moves here. The edit form suggests one from the father's given name (`model.patronymic_from`), and quick-added children get it filled in. |
| `surname` | string | Current / primary surname. |
| `native_given_names`, `native_surname` | string | Same name in the native script (e.g. Cyrillic). Shown first when the UI language is Russian. |
| `portrait` | string | File name of the main portrait in `data/portraits/`, or `""`. Named `<Given_Surname>_<birth date>.<ext>` (e.g. `Ivan_Petrov_1950-03-12.jpg`, `-2` suffix on collisions, `unknown` when no birth date) after the person who added it; renamed automatically when the name or birth date changes, unless other people use the file too. A file may be shared by several people (a group photo), each with their own `portrait_crop`; it is deleted when nobody uses it any more. |
| `portrait_crop` | object | How the portrait sits in its circle, set with *Adjust* on the profile: `x`, `y` focal point in percent (0–100), `zoom` (1–20, 1 = cover) and `ratio` (image width/height). `{}` means centred; a newly set portrait starts centred. |
| `photos` | `{file, crop}[]` | Other photos kept besides the main portrait: `file` in `data/portraits/`, `crop` like `portrait_crop` (restored when the photo is made the main portrait again). Replacing the portrait moves the old one here. |
| `birth_surname` | string | Maiden name, if different; shown in brackets after the surname. |
| `alternative_names` | string[] | Aliases, spellings. On load, variants whose words all appear in the main name fields or in an earlier variant (in any order, case- and ё/е-insensitive) are dropped. |
| `sex` | `"M"`, `"F"`, `"X"`, `"U"` or `""` | |
| `events` | Event[] | Person events (`BIRT`, `DEAT`, `BURI`, `CHR`, `RESI`, `OCCU`, `EVEN`). |
| `notes` | string | Free text. |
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
| `notes`, `media`, `gedcom_id`, `gedcom_extra` | | As for Person. |

A person may belong to several families as partner (multiple marriages) and, rarely, to several
families as child (birth and adoptive parents).

## Event

```json
{ "type": "BIRT", "description": "", "date": "ABT 1852", "place": "Vellmoor", "notes": "" }
```

`date` is stored **verbatim** as entered. Supported forms for sorting/validation: exact
(`12 MAR 1900`, `MAR 1900`, `1900`, or ISO `1900-03-12` / `1900-03`, written to GEDCOM as
`12 MAR 1900`), `ABT`/`CAL`/`EST`, `BEF`/`AFT`, `BET … AND …`, `FROM … TO …`,
and free-text phrases in parentheses. Unparseable dates are kept and reported as a warning.
Dates typed in everyday words in the editor (`около 1850`, `до 1900`, `12.03.1901`, `март 1901`,
`между 1850 и 1852`, or the English `about`/`before`/`after`/`between … and …`) are turned into the
GEDCOM form on save (`dates.normalize`); anything else is stored as typed.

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
  portraits/          portraits and photos (each stored once, possibly shared), named <Given_Surname>_<birth date>.<ext>
  backups/            tree-YYYYmmddTHHMMSSZ-<label>.json safety copies
  tmp/                pending GEDCOM imports (transient)
```
