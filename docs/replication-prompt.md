# Prompt: rebuild myGenTree from scratch

Paste everything below the line into a capable coding agent (Claude Opus class) running in an empty
repository on a Linux machine with Python 3.12, git and Docker. It describes the current myGenTree
system: behaviour, data formats and the lessons already learned, not the code line by line.

---

You are a senior full-stack engineer. Build **myGenTree**, a private, self-hosted family-tree web
application for one household, in this repository. Deliver a working, tested product, not a mock-up.

## Working rules

- Before coding, state your assumptions and a short plan, with a verifiable check for each step. Then implement
  in vertical slices, run the tests after every slice and iterate until they pass. Never claim
  something works without having run it.
- Prefer the simplest design that meets the spec. Do not add ORMs, service layers, plugin systems or
  speculative options. Keep functions small and names explicit. Readability is the main quality goal.
- Commit after each coherent step with a descriptive message and no AI or co-author attribution.

## Stack and hard constraints

- Python 3.12, Flask, Jinja2 server-rendered pages, minimal vanilla JS, `waitress` as the server,
  `fpdf2` for PDF only. Pin direct dependencies (`requirements.txt`; `requirements-dev.txt` adds pytest).
- No database (no SQLite either), SPA framework, Node build, CDN, external API, telemetry or web fonts.
  Every asset is served locally. The app makes no outbound network calls.
- One Docker container (pinned `python:3.12.x-slim-bookworm`, linux/amd64 for a Synology DS918+ on DSM 7).

## Layout

```
mygentree/
  __init__.py      create_app(), config_from_env(), Jinja globals, /healthz, __version__
  __main__.py      CLI: serve | init [--force] | hash-password | desktop; .env discovery
  desktop.py       desktop launcher: 127.0.0.1, free port, per-run sign-in token, opens the browser
  model.py         plain-dict entities, constructors, name/patronymic/portrait-name helpers
  dates.py         GEDCOM date parser → ParsedDate(sort_key, display(words), year…)
  storage.py       Storage(data_dir): load/save, backups, path_in(); write_atomic(), safe_name()
  credentials.py   per-user token store outside the data dir (CREDENTIALS_DIR/credentials.json, 600)
  tree_ops.py      relationship queries & edits, generations() BFS, family_graph() for the tree view
  validation.py    validate_tree() → [(level, message)]
  gedcom.py        parse/import/export GEDCOM; merge.py: match + resolve external trees
  report.py        format-neutral readable report; report_formats.py: HTML/MD/DOCX/PDF renderers
  family_dates.py  important dates of a scope as text/Markdown/CSV
  kinship.py       standalone (stdlib only): Kinship(focus, parents, children, partners, sex).find()
                   → Kin; describe(kin, sex, lang) → English/Russian term; tree_ops.kinship() adapts
  auth.py          login/logout/prefs, CSRF, login_required, local_url(), web_url()
  forms.py         form parsing/cleaning, uploaded_file(); i18n.py: _(), _n(), TRANSLATIONS["ru"]
  views_people.py  people, families, tree, portraits; views_data.py: media, GEDCOM,
                   report, backup/restore, settings
  templates/  static/ (app.css, tree.js, favicon.svg)  sample_tree.json (fictional)
tests/ (test_core.py, test_gedcom.py, test_web.py, conftest.py, fixtures/*.ged)
docs/ (schema, gedcom, backup-restore, synology, limitations, security, windows)  README.ru.md (Russian user guide)  Dockerfile compose.yaml .env.example
packaging/ (mygentree.spec for PyInstaller, desktop_main.py, smoke_test.py)  .github/workflows/desktop.yml
```

The modules model, dates, storage, tree_ops, validation, gedcom, merge, kinship, report, report_formats and family_dates
**must not import Flask**. The web layer is a thin shell around them.

## Data model (`data/tree.json`, `schema_version: 1`)

One UTF-8 JSON document with `indent=2`, sorted keys and a trailing newline. It is written to a temp
file, fsynced, then moved into place with `os.replace` under a process-wide `threading.Lock`. On load,
missing keys get defaults and other schema versions are rejected. Top level: `people`, `families`,
`media` (each a dict keyed by UUID4), plus `gedcom_unknown_records` (raw line lists)
and `start_person` (one person id or "": the tree-wide start node, not a per-person flag; dropped on
load if dangling and cleared when that person is deleted).

- **Person**:
  - `id`, `given_names`, `patronymic`, `surname`, `birth_surname`, `native_given_names`,
    `native_surname`
  - `alternative_names[]`, `sex` (`M|F|X|U|""`), `events[]`, `notes`,
    `media[]` (ids)
  - `living` (bool), `portrait` (basename), `portrait_crop` ({x, y, zoom, ratio} or {}),
    `photos[]` (other kept photos `{file, crop}`)
  - `gedcom_id`, `gedcom_extra[]` (raw unknown sub-lines)
- **Family**: `id`, `partners[]` (0–2), `children[]` of `{person_id, relation: birth|adopted|foster|step}`,
  `events[]`, `notes`, `media[]`, `gedcom_id`, `gedcom_extra[]`.
- **Event**: `{type, description, date, place, notes}`.
  - Person types: BIRT DEAT BURI CHR RESI OCCU EVEN.
  - Family types: MARR DIV ENGA EVEN.
- **Media** `{id, path (basename in data/media), title, mime_type}`. Allowed media types: jpg, png,
  gif, webp, pdf. Check both the extension and the MIME type.
- Data dir: `tree.json`, `media/<uuid>.<ext>`, `portraits/<Given_Surname>_<birth date>.<ext>` (with a
  `-2` suffix on collisions; renamed when the name or birth date changes), `backups/tree-<UTC stamp>-<label>.json`, `tmp/`.
- **Dates are stored verbatim.** Parse for sorting, validation and display only:
  - `[[day] MON] year`, ISO `YYYY-MM[-DD]`, `ABT/CAL/EST`, `BEF/AFT`, `BET x AND y`, `FROM x TO y`,
    `B.C.`, dual years `1700/01`, `(free text)`.
  - Unparseable values are kept and reported as warnings.
  - Display follows the date-format setting: `iso` (default) shows `1980-03-12`, `1980-03`, `1980`;
    `text` shows `12 March 1980` with localized month words. Qualifiers are localized words in both.
- **Patronymic**:
  - Migrate on load: a last given name with a patronymic suffix (-вич, -вна, -ична, -ич, -ovich,
    -evna…) moves to `patronymic`.
  - The edit form suggests male and female forms from the father's given name.
- Alternative names that only repeat words already present in the main name are dropped on load.

## Validation (`validate_tree`)

- **Errors**:
  - dangling references; duplicate ids;
  - a person as their own parent, partner or child; ancestry cycles; duplicate edges;
  - more than 2 partners; media paths escaping `media/`; missing required fields.
- **Warnings**: unparseable dates, implausible ages or orderings (death before birth, parent too
  young or old). Warnings never block saving.
- Every import, restore or merge is applied only if the resulting tree has no errors. Otherwise
  nothing changes.

## Features and pages (all require login except /login and /healthz)

- `/` opens the interactive tree for `start_person`, else the oldest named root ancestor. `/overview` redirects to People.
- Navigation: Tree, People, Data, Settings.
- **Tree** (`/tree?focus=&depth=`):
  - Data comes from `tree_ops.family_graph`; `tree.js` renders SVG.
  - Shows ancestors and descendants together, in a horizontal or vertical layout.
  - Large branches start folded and expand on click; transitions are animated.
  - Pan with the left or middle mouse button and the wheel; each card has an edit shortcut.
  - Touch: one finger pans, two fingers pinch-zoom. On phones (≤ 700 px wide) the tree opens at a readable
    zoom around the chosen card (*Fit* still shows everything), defaults to the vertical layout when upright,
    and a height-only resize (the browser toolbar sliding away) keeps the zoom. On phones the page header,
    quick search and hints shrink so the tree stage gets most of the screen.
  - Partner links open the partner's tree. Deceased people get a black mourning ribbon, subject to
    the life-status setting.
  - Card actions menu (static `#tree-menu` markup in `tree.html`, wired by `tree.js`): right-click, a
    500 ms long press with touch/pen (cancelled by moving > 10 px or a second finger; the release click is
    swallowed) or the context-menu key on a focused card. Items: Open profile, Edit, Center the tree here
    (not on the focus card), Add parent/partner/child/sibling…, Delete…. Arrow/Home/End move, Escape closes;
    outside press, wheel, scroll or resize close it. Desktop: at the pointer, clamped to the viewport;
    phones: a bottom sheet. The card's long-press text selection / iOS callout is disabled.
  - The *Add …* items open one `<dialog>` with the profile's quick relate fields (shared
    `relate_fields` macro) posting to `/people/<id>/relate`. A *Union* select appears when there is a
    choice: for a child each of the person's unions ("union with X", partnerless) plus "new union" unless a
    partnerless one exists; for a partner "new union" or an open union; for a parent the person's
    parents' unions that still lack a partner, or "new". Defaults: opposite sex for a partner / second
    parent, surname and *living* for a child or sibling; the person can't be picked as their own relative.
    Edit, the card's ✎ and the dialog pass `back=<tree URL>#sel=<id>`; `person_relate`, `person_edit`
    and `person_delete` redirect there (only local paths, via `local_url`), and the tree reselects that
    card without animation and drops the marker from the address.
  - Also render an accessible nested-list outline and a no-JS fallback.
  - Depth defaults to 3, maximum 8.
- **People** (`/people`): the register overview (counts, validation summary, surnames, recent
  activity) on top of the list with substring search (surname-first, sorted), profile, create/edit/delete.
  - The profile is the only person page, viewed and edited in place. View mode shows the details
    read-only and hides every editing control (marked `edit-only`). **Edit** (`?edit=1`; `GET
    /people/<id>/edit` redirects there, keeping `back`) swaps Events/Notes for the details form (names,
    sex, status, alternative names, event table, notes; posts to `person_edit`) and shows the portrait,
    photo, media and relative actions, Save changes / Cancel / Delete. Edit mode is remembered per person
    in `sessionStorage` across the reloads of those quick actions; saving or cancelling ends it, and
    leaving the page with unsaved details asks first. New people use a separate form with the same fields.
  - On phones the profile puts a smaller portrait beside the name, uses icon-only portrait buttons, moves
    Export/Delete into a ⋯ menu and keeps each button group on one (swipeable) row.
  - Delete asks for confirmation, removes the person from every family and drops empty families.
    It also deletes media used only by that person, along with their files.
  - Quick relate form: add a new or existing parent, sibling, partner or child, with relation type. A new
    child or sibling gets the patronymic filled in. A parent joins the person's parents' union that
    still lacks a partner; a sibling joins the person's (birth-first) parents' union, or a new union
    with no partners that holds both.
  - Event table editor.
- **Portraits**: one main portrait per person plus other kept photos.
  - Upload, use an attached image as the portrait, delete; replacing keeps the old portrait as a photo.
  - A *Photos* card adds photos, makes one the main portrait (each keeps its own crop) or removes one.
  - Pictures are stored once: *Choose an existing picture* reuses another person's picture (a group
    photo) and opens *Adjust*; an upload identical to a used file reuses that file. A file is deleted
    when nobody uses it and renamed with a person only while that person alone uses it.
  - The profile has an *Adjust* dialog: drag the focal point and zoom (up to 20×), stored as `portrait_crop`.
  - Shown on the profile, in lists and on tree cards.
- **Families**: edit partners, children (with relation), events and notes; unlink a member; merge
  one of a person's unions into another of their unions; delete with confirmation.
- **No sources**: sources and citations are not supported. `sources` keys in older files are dropped
  on load; GEDCOM `SOUR`/`REPO` records and citations are skipped with one warning.
- **Media**: upload attached to a person or family, served only through an authenticated route,
  delete (removes references and the file).
- **Data** (`/data`): one page with Import, Export and Backup & restore sections (anchors `#import`,
  `#export`, `#backup`); `/gedcom/import` (GET), `/export` and `/backup` redirect there.
- **GEDCOM import** (5.5/5.5.1; GEDCOM 7 best effort with a warning):
  - Upload → preview: counts, warnings with line numbers, likely duplicates by normalized name
    plus birth year.
  - Then choose *Add* (everything new, never auto-merge), *Merge* or *Replace* (backup first).
  - Decode UTF-8 (BOM allowed), else Latin-1. CONC/CONT and note records are supported.
  - `PEDI` and `_PEDI` map to the child relation; `_LIVING` maps to `living`, otherwise living is
    guessed (no death or burial and born less than 110 years ago).
  - Unknown sub-tags are kept in `gedcom_extra`; unknown level-0 records in `gedcom_unknown_records`.
  - Name placeholders such as `?` or `(1)` are dropped.
  - Pending imports are stored under `data/tmp/<32-hex token>.json`.
- **Merge** (two review screens):
  1. Match imported people to existing ones.
     - Candidates share the first given name and any surname variant (current, maiden or native).
     - Rank them by year, sex and field agreement; a contradiction counts heavily against.
     - Preselect the best match; offer "add as new".
  2. Resolve differing fields per matched pair (both values shown, or type a merged value).
     - Notes default to both texts joined.
  - Everything else is unioned: events, alternative names and media.
  - Families are joined by the same partners, or a subset of them plus a shared child.
  - Write a `pre-merge` backup first.
- **GEDCOM export**:
  - Scope: all, ancestors of X, or descendants of X (partners included).
  - Output: UTF-8 5.5.1 with HEAD (GEDC 5.5.1, CHAR UTF-8, a SUBM), TRLR, and CONC/CONT at 200
    characters.
  - Reuse original xrefs, otherwise `@I1@/@F1@/@M1@`. Emit `_LIVING` and `_PEDI` (for step).
  - Write preserved extras only in a full export.
  - Include a syntax validator for tests. Import → export → import must preserve every mapped field.
- **Export section** (`/data#export`, linked from each profile with `?focus=`, which preselects the person): one
  page with three forms: a readable report (POST `/report`), important dates (POST `/export/dates`) and
  GEDCOM (POST `/gedcom/export`). GET on `/report` and `/gedcom/export` redirects to `/data#export`.
- **Important dates** (`family_dates.py`, pure):
  - Uses the same scopes and people selection as the report.
  - Event types: birth, death, burial, christening, engagement, marriage, divorce. Birth, death and
    marriage are checked by default.
  - Lists dated events only. A family event appears once, as "A & B", when either partner is in
    scope.
  - Order: chronological, or by calendar day (month, day; no month last) for birthdays and
    anniversaries.
  - Formats:
    - plain text: aligned "date  Event: people — place";
    - Markdown: a table with `|` escaped;
    - CSV: header row, CRLF line endings, UTF-8 BOM for spreadsheet programs.
- **Readable report**:
  - Scope: all, ancestors, descendants, family (parents, siblings, partners and descendants), or
    relatives (blood relatives plus partners). Ancestors and descendants also include the partners of
    everyone included, at the same generation.
  - Optional generation limit (blank means unlimited, maximum 99).
  - Fields: dates and relatives (parents, partners, children) by default. Optional: relationship
    to the focus person, places, siblings, other events and unions, other names, notes.
    Names are always included.
  - Relationship (`kinship.py`): a single standard-library-only file that other projects can copy.
    The graph is injected as four callables (`parents(pid)` → `(id, relation)` pairs, `children`,
    `partners`, `sex`), so it knows nothing about `tree.json`; `tree_ops.kinship(tree, focus)` is the
    adapter. `Kinship.find(pid)` returns a frozen `Kin(via, up, down, relation, half, spouse_sex,
    relative_sex)`; `describe(kin, sex, lang)` turns it into a term.
    - Search order: blood kin via the nearest common ancestor (generations up and down), else spouse,
      step-sibling (child of a parent's partner), co-parent-in-law (parent of a child's partner), else
      the shortest relative's-partner / partner's-relative / partner's-relative's-partner path.
    - English: "3rd great-grandfather" style greats, ordinal cousins "once/twice/N times removed",
      half-/step-siblings, parents-/children-/siblings-in-law, "nephew's wife", "son-in-law's father".
    - Russian (ru.wikipedia «Свойство»): двоюродный/троюродный…, пра-, единокровный/единоутробный,
      сводный брат, тесть/тёща (wife's parents), свёкор/свекровь (husband's parents), зять (husband
      of a daughter/sister), невестка (son's/brother's wife), шурин/свояченица (wife's siblings),
      деверь/золовка (husband's siblings), свояк (husband of the wife's sister), сват/сватья,
      отчим/мачеха/пасынок/падчерица, descriptive "жена племянника", "жена деверя".
    - Unknown sex shows both forms "M / F". Shown after the entry heading ("Name — aunt"), never for
      the focus.
  - Formats: self-contained HTML, Markdown, DOCX and PDF.
  - Output is a numbered list grouped under "Generation −2, −1, 0, +1…" (a single list for scope
    all); the focus person comes first, then people in surname order.
  - Every relative inside the report is a link to that person's entry: HTML ids, Markdown
    `<a id>` anchors, DOCX bookmarks with `w:hyperlink w:anchor`, PDF internal links. Relatives
    outside the report are plain text.
  - DOCX is hand-written WordprocessingML in a zip, with no extra dependency.
  - PDF uses fpdf2 with a Unicode TTF: `PDF_FONT`, else the DejaVu, Liberation or Arial paths.
    With no font, return a translated 400. The Docker image installs `fonts-dejavu-core`.
  - Labels use the UI language and must be grammatically neutral (Birth/Death, not Born/Died).
- **Backup**:
  - Download `tree.json` or a ZIP with tree, media and portraits.
  - Restore from JSON or ZIP, validated before applying, with a `pre-restore` backup.
  - With `DATA_REPO_URL` set, "Pull from data repository": shallow `git clone` of a (private) repository
    holding a copy of the data directory (SSH key file or https user/token), validated like a restore,
    with a `pre-pull` backup; copies `portraits/`, `media/` and `settings.json` too.
  - Access tokens entered in the app are never written inside the data directory (it may be a git
    checkout, a synced folder or a backup): they go to `credentials.json` in `CREDENTIALS_DIR`
    (default `~/.config/mygentree`, `%LOCALAPPDATA%\myGenTree` on Windows, `/app/credentials` in
    Docker; directory 700, file 600, written atomically), keyed by the repository address without
    user info, trailing `/` or `.git`. A token in an older `sync/config.json` or inside a saved URL is
    moved there on first use; a token is never sent to a different host.
  - ZIP restore accepts only `tree.json`, `media/<basename>` and `portraits/<basename>` entries.
    It rejects `..`, slashes, dot-files, total uncompressed size over the limit, and non-UTF-8
    `tree.json`.
- **Settings/about**: app and schema version, data dir, "Load sample tree" (with a `pre-sample`
  backup), and the validation report.
  - The report is a full-width `<details>` below the cards, folded by default; its summary shows
    only error and warning count pills.
  - Inside, errors (open) and warnings (folded) are listed in a fixed-layout two-column table
    (record link | message) that wraps long values.
  - The People page's issue link goes to `/settings?issues=1#validation`, which opens it.
- **Tree options** (form on Settings, POST `/settings`):
  - Start person (select; empty = automatic), saved in `tree.json`.
  - Life status: `none` | `deceased` (default) | `both`, saved in `DATA_DIR/settings.json`
    (validated against allowed values, defaults on any error, read once per request).
  - The life status controls the "living"/"deceased" pill (sex-agreed: жив/жива, умер/умерла) on
    profiles and the People list, the "– living" lifespan text, and on tree cards the "living"
    text and the mourning ribbon. Deceased means there is a death event.
  - Date format: `iso` (YYYY-MM-DD, default) | `text`, also in `settings.json`; applies to every
    displayed date (pages, tree, reports, important-dates export), never to stored values or GEDCOM.

## UI, i18n, theme

- Restrained, responsive, accessible design: semantic HTML, labelled controls, keyboard use, good
  contrast. Use your own visual design, not geni.com's.
- Dark (default) and light themes; Russian (default) and English. Both are stored in cookies via
  `POST /prefs`.
- All UI strings use `_("English")`, with entries in `TRANSLATIONS["ru"]`. Counts use
  `_n(singular, plural, n)` with Russian one/few/many forms. Sex-dependent words go through helpers
  (жив/жива, умер/умерла).
- In Russian, native-script names are shown first. Names display as given + patronymic + surname,
  with the maiden name in brackets.

## Security (each item needs a test)

- One admin account from env: `ADMIN_USERNAME`, plus `ADMIN_PASSWORD_HASH` (Werkzeug scrypt) or a
  dev-only `ADMIN_PASSWORD`. No registration and no password reset.
- Login throttle: after 5 failed sign-ins from one address within 5 minutes answer 429 without
  checking credentials; success clears the counter (in memory, per process).
- Every response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: same-origin`, CSP `frame-ancestors 'none'; object-src 'none'; base-uri 'self'`.
- Session cookies are HttpOnly and SameSite=Lax; `SESSION_COOKIE_SECURE` is set from env.
- A session CSRF token is required on every POST, using a hidden field from a shared macro.
- `next` and `back` redirect targets pass through `local_url()`. Reject schemes, hosts, `//` and
  backslash variants.
- Autoescape everywhere; never render user URLs unless they are http or https.
- Uploads: allow-listed extension that agrees with the MIME type, server-generated names,
  `MAX_UPLOAD_MB` request limit, 2 MB form memory limit.
- Stored media are served with the Content-Type of their allow-listed extension (else
  `application/octet-stream`), never the `mime_type` from tree data.
- All file access goes through `Storage.path_in(folder, name)`, which rejects hidden names and
  symlinks escaping the folder; the ZIP backup and repository pulls skip symlinks. Every private file (tree, `.env`, credentials) is written with
  `storage.write_atomic`: temp file mode 600 in the same directory, fsync, `os.replace`.
- The desktop launcher only talks to an instance URL of the form `http://127.0.0.1:<port>`.
- Logs contain no passwords or personal details.

## Configuration and CLI

- Server configuration comes only from environment variables (UI options above excepted): SECRET_KEY, ADMIN_USERNAME,
  ADMIN_PASSWORD_HASH, ADMIN_PASSWORD, SESSION_COOKIE_SECURE, MAX_UPLOAD_MB,
  MAX_ZIP_UNCOMPRESSED_MB, DATA_DIR, HOST, PORT, LOG_LEVEL, PDF_FONT and ENV_FILE. Document each one in
  README and `.env.example`.
- Without a SECRET_KEY, use a random key and log a warning.
- `.env` lookup order: `$ENV_FILE`, `./.env`, `~/.config/mygentree/.env` (respect XDG). Real
  environment variables take precedence. A relative or default DATA_DIR resolves next to the file
  that was used.
- `pyproject.toml` (setuptools, package data for templates, static and the sample) defines the
  console script `mygentree`. `pipx install .` then provides the command anywhere.
- `mygentree init` writes the per-user `.env` with mode 600: generated SECRET_KEY, prompted username,
  password hash, `DATA_DIR=~/.local/share/mygentree`, `HOST=127.0.0.1`.
- `mygentree hash-password` prints a single-quoted line for `.env`.
- Unknown arguments print the usage text.
- `mygentree desktop [FOLDER]` (and the PyInstaller executable `myGenTree [FOLDER]`) needs no `.env`.
  Data folder: DATA_DIR, else FOLDER (saved as `{"data_dir": …}` in `desktop.json` under `%APPDATA%\myGenTree`
  or `~/.config/mygentree`), else the saved folder (exit with a message if it no longer exists), else
  `%APPDATA%\myGenTree` or `~/.local/share/mygentree`. In desktop mode Settings shows a "Data folder" form
  (`POST /settings/data-dir`, 404 otherwise): an absolute folder path swaps `app.extensions["storage"]`
  and `DATA_DIR` at runtime, moves `desktop-instance.json` along and saves the folder in `desktop.json`; waitress on 127.0.0.1 with a free port (or PORT);
  a random SECRET_KEY and DESKTOP_TOKEN per run; `GET /desktop-login?token=…` signs the browser in
  (404 on a wrong token or outside desktop mode). "Sign out" is replaced by "Close myGenTree"
  (`POST /quit`, CSRF-protected, 404 outside desktop mode) that shows a "closed" page and stops the
  launcher: waitress serves from a daemon thread while the main thread waits on an event (with a
  timeout, so Ctrl+C works), because waitress only returns after browsers drop keep-alive connections.
  Without a console (`sys.stderr is None`, Windows build) startup errors use a native message box. The login URL is written
  to `desktop-instance.json` (mode 600, `{"url", "pid"}`) in the data dir; a second start that finds it
  answering `/healthz` with the same version only reopens the browser, and with another version sends
  SIGTERM to the recorded pid, waits up to 10 s for it to stop answering and starts; if that fails it exits
  with a message naming that version, address and pid. `MYGENTREE_NO_BROWSER` suppresses opening the browser.

## Deployment

- Desktop executables: `.github/workflows/desktop.yml` runs on `v*` tags and manually; a matrix of
  `windows-latest`, `ubuntu-22.04` and `macos-latest` installs requirements plus pinned PyInstaller (on Windows from the sdist with
  `PYINSTALLER_COMPILE_BOOTLOADER=1`, so the bootloader is not the widely reused stock one that antivirus
  engines flag), runs pytest, builds
  `packaging/mygentree.spec` (one file, no console window on Windows, a Windows version resource from `__version__`, a Windows icon rendered at build
  time from `favicon.svg` by `packaging/make_icon.py` with resvg-py + Pillow at 16–256 px, bundling templates, static and the sample), runs
  `packaging/smoke_test.py` (start, `/healthz`, desktop login, Close stops the process cleanly) and uploads the artifact; on a tag a
  release job attaches `myGenTree-<version>-windows-x64.exe`, `myGenTree-<version>-linux-x64` and
  `myGenTree-<version>-macos-arm64` (version from `mygentree.__version__`) with `gh release create`. The release job runs even if one build fails and
  uploads with `--clobber` into an existing release, so re-running a failed build completes it.
- Dockerfile:
  - non-root uid 10001, `DATA_DIR=/app/data`, `CREDENTIALS_DIR=/app/credentials` (mode 700),
    `VOLUME /app/data /app/credentials`, `EXPOSE 8080`;
  - HEALTHCHECK on `/healthz` using Python urllib;
  - no runtime data in the image.
- `compose.yaml`: one service, `restart: unless-stopped`, `${DATA_PATH}:/app/data`, a named
  `credentials` volume on `/app/credentials`,
  `${HOST_PORT}:8080`, `env_file: .env`, `platform: linux/amd64`.
- `docs/synology.md`, exact DSM 7 Container Manager steps:
  - shared folder; project folder with compose and `.env`; build;
  - verify health; LAN access only; update without data loss;
  - back up with Hyper Backup; optional HTTPS reverse proxy.
- `docs/windows.md`: download from the latest release, SmartScreen "Run anyway", antivirus false
  positives (restore from quarantine, report to Microsoft, code signing as the only full fix), data and token
  locations, Git for Windows for *Sync* (restart the app afterwards), start from an empty tree before
  the first sync, owner-issued fine-grained tokens vs. collaborator classic tokens, troubleshooting.
- `README.ru.md`: a short Russian guide for family members (what the app does, everyday use with the
  Russian UI labels, Windows install, joining a shared tree), linked prominently at the top of
  `README.md`.

## Tests and acceptance

- Write pytest tests alongside each feature:
  - storage atomicity and determinism; the date grammar; validation rules;
  - relationship edits without dangling references;
  - GEDCOM fixtures (5.5.1, extras, PEDI, CONC/CONT, Latin-1) and the round trip;
  - merge matching and resolution;
  - report scopes, links pointing only to existing anchors in every format, the PDF font error;
  - web flows through the Flask test client with the `lang=en` cookie;
  - auth, CSRF, open redirects, XSS, path traversal, upload limits, unsafe ZIPs,
    restore of invalid data leaving the tree untouched;
  - `.env` discovery.
- Done means all of the following hold:
  - `python -m pytest` is green;
  - the app starts on an empty data dir, and the sample loads and can be browsed;
  - the Docker image builds and passes its health check;
  - data survives a container restart;
  - the README commands have been executed as written;
  - the repository contains no credentials or runtime data.
- Finish with a report: features, architecture and dependency choices, exact test and build
  output, known limitations (single user, whole-file JSON rewrite per change, ANSEL approximated,
  GEDCOM media files not copied, no backup rotation), and startup instructions.
