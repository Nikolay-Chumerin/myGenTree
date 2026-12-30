# myGenTree

> 🇷🇺 **[Руководство на русском языке — README.ru.md](README.ru.md)**: что это за программа, как ей
> пользоваться, установка на Windows и подключение к общему семейному древу.

A small, private, self-hosted family-tree web application for a single household.
Flask + Jinja2 + vanilla JavaScript, JSON-file storage, GEDCOM 5.5.1 import/export,
interactive SVG tree, backups, and a single Docker container that runs on a Synology DS918+.

No external services, no CDN assets, no telemetry. Everything stays on your NAS.

## Features

- People, unions (families: partners + children with birth/adopted/foster/step relation), events, notes, media.
- Adding a partner lists the person's children whose other parent is unknown; the ticked ones (all of them for a first partner, none when there is already a known partner) get the new partner as their other parent, so no union has to be fixed up afterwards.
- Names in two spellings (Latin + native script, e.g. Russian); the UI language decides which is shown first.
- Portraits (JPEG/PNG/GIF/WebP), stored as `data/portraits/<Given_Surname>_<birth date>.<ext>`; shown on the profile, in the people list and on tree cards. A person can keep several photos with one of them as the main portrait. A picture is stored once and can serve several people (e.g. an old group photo): each person places their own circle on it (*Choose an existing picture*; uploading an identical file reuses it too). Deceased people carry a black mourning ribbon on their tree card.
- One page per person for viewing and editing: the profile is read-only until **Edit**, which turns it into the editor in place (names, status, events and notes, plus the portrait, photo, media and relative actions); edit mode stays on across those quick actions until *Save changes* or *Cancel*.
- Russian (default) and English interface; dark (default) and light theme, switchable from the header and remembered per browser.
- Interactive tree, shown on start for the start person chosen in **Settings** (else the oldest ancestor): ancestors and descendants together, horizontal or vertical layout, large branches folded until selected, a child's partner placed beside the child on the side away from the siblings (so brothers and sisters stay together), animated transitions, pan with left/middle mouse and wheel zoom, phone- and touch-friendly (one-finger pan, pinch zoom, readable zoom, vertical layout and a taller tree view on phones), per-card edit shortcut, a card actions menu (right-click, long press or the context-menu key: open, edit, center the tree on the person, add parent/partner/child/sibling in a dialog without leaving the tree, delete), partner links that open the partner's tree, plus an accessible text outline. **People** combines the register overview (counts, surnames, recent activity) with the searchable list of people; **Data** holds Import, Export and Backup & restore on one page.
- Settings: tree-wide start person and whether profiles, lists and tree cards show “living”/“deceased” (nothing, only deceased — the default — or both).
- GEDCOM 5.5.1 import (add, merge with per-person matching and per-field conflict resolution, or replace; with preview, duplicate detection and validation) and export (all / ancestors / descendants).
- Readable report of the whole tree, ancestors or descendants of a person (with their partners), their immediate family (parents, siblings, partners) and descendants, or all of their relatives (**Data → Export** in the menu or **Export** on a profile, next to GEDCOM export) as HTML, Markdown, Word (DOCX) or PDF: a numbered list by generation where every relative is a link to their entry in the same document. Names, birth/death dates and parents/partners/children by default; the relationship to the focus person ("aunt", "first cousin once removed", "тёща"), places, siblings, other events, alternative names and notes on request.
- Important dates (births, deaths, weddings…; event types selectable) for the whole tree or a person's ancestors, descendants, family or relatives, in date or calendar-day order, as plain text, Markdown or CSV (**Export**).
- Full backup (JSON or ZIP with media) and restore; automatic safety backups before import/restore/replace.
- Two-way sync with a private git repository (e.g. GitHub) from **Data → Sync**: enter the address and an access token, click *Sync now*. Changes made here and elsewhere are merged person by person and field by field; you only choose when the same detail was changed differently in both copies.
- Single administrator login, CSRF protection, secure session cookies, upload limits, path-traversal-safe media storage.
- Human-readable `data/tree.json` you can version or copy anywhere.

## Quick start (local)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
SECRET_KEY=dev ADMIN_USERNAME=admin ADMIN_PASSWORD=change-me python -m mygentree
```

Or put the settings in a `.env` file in the working directory (see `.env.example`); `python -m mygentree`
reads it automatically, with real environment variables taking precedence (`ENV_FILE=path` to use another file).
To run it from anywhere, see the next section.

Open http://127.0.0.1:8080 and log in. Data is written to `./data`.
(The virtual environment is required on Debian/Ubuntu: installing into the system Python
fails with `externally-managed-environment`.)
Use **Settings → Load sample tree** to try it with fictional data.

## Install as a command (any directory, no venv activation)

```bash
pipx install ~/git/myGenTree        # or: uv tool install ~/git/myGenTree
mygentree init                      # asks for the admin login, writes ~/.config/mygentree/.env
mygentree                           # http://127.0.0.1:8080, data in ~/.local/share/mygentree
```

`init` generates a `SECRET_KEY`, stores only the password hash, and sets `DATA_DIR`, `HOST=127.0.0.1` and
`PORT`; edit that file to change them (e.g. `HOST=0.0.0.0` for access from the LAN, or `DATA_DIR` pointing
at an existing `data/` folder). Settings are taken from `$ENV_FILE`, else `./.env`, else
`~/.config/mygentree/.env`; a relative `DATA_DIR` is relative to that file. To pick up new code after
`git pull`, run `pipx install --force ~/git/myGenTree` (or install once with `pipx install -e` to track the checkout).

## Desktop app (Windows, Linux)

Step-by-step Windows instructions (download, SmartScreen, Git for Windows for *Sync*): [docs/windows.md](docs/windows.md).

A single executable that needs no Python, no `.env` and no password: it runs the app on `127.0.0.1`
(a free port, or `PORT`), opens it in the default browser and signs that browser in with a random
per-run token. The Windows build opens no console window: the app is stopped with **Close myGenTree**
in the page header (instead of *Sign out*), and startup errors appear in a message box. On Linux and
macOS the launcher prints its address in the terminal; Ctrl+C also stops it. Starting it again while it
runs just reopens the browser. If a *different* version is still running on the same data folder (e.g. after an
update), the new one stops the old process first and then starts; only if that fails does it exit with a
message naming the old one's address and process. From a source install the same launcher is `mygentree desktop [FOLDER]`.

To keep the tree somewhere else (another disk, a synced folder, an existing `data/` folder), enter the
folder under **Settings → Data folder** and press *Use this folder*: the tree there opens at once (an empty
tree if the folder has no `tree.json`; nothing is copied or moved) and is used at every later start.
Alternatively start the app once with the folder:

```bash
myGenTree.exe "D:\Family\tree-data"      # Windows; or drop the folder onto myGenTree.exe
./myGenTree-*-linux-x64 ~/Family/tree-data      # Linux
./myGenTree-*-macos-arm64 ~/Family/tree-data    # macOS (Apple Silicon)
```

The choice is saved in `%APPDATA%\myGenTree\desktop.json` (Windows) or `~/.config/mygentree/desktop.json`
(Linux, macOS); start with another folder to change it. Without a saved folder the data lives in
`%APPDATA%\myGenTree` or `~/.local/share/mygentree`. A `DATA_DIR` environment variable overrides both. If
the saved folder is missing (e.g. an unplugged drive) the app stops with a message instead of starting
an empty tree.

Downloads are built by the [Desktop app workflow](.github/workflows/desktop.yml): pushing a tag such as
`v0.1.0` builds, tests and smoke-tests `myGenTree-<version>-windows-x64.exe`, `myGenTree-<version>-linux-x64` and `myGenTree-<version>-macos-arm64` (version from `mygentree.__version__`) and attaches
them to a GitHub Release (a platform whose build fails or never gets a runner is skipped; *Re-run failed jobs* adds it
later); *Actions → Desktop app → Run workflow* builds them as artifacts only. Build
locally (for the current OS) with:

```bash
pip install -r requirements-dev.txt pyinstaller   # on Windows also: pillow resvg-py (for the icon)
pyinstaller packaging/mygentree.spec              # -> dist/myGenTree[.exe]
python packaging/smoke_test.py dist/myGenTree     # optional check
```

The executables are unsigned, so Windows SmartScreen asks for confirmation on first start. To avoid the
antivirus false positives ("Trojan:Win32/…") that PyInstaller's stock bootloader triggers, the Windows build
compiles its own bootloader and carries a version resource; only code signing removes the SmartScreen prompt
(see [docs/windows.md](docs/windows.md#antivirus-warnings)). On macOS
run `chmod +x myGenTree-*-macos-arm64 && xattr -d com.apple.quarantine myGenTree-*-macos-arm64` once. PDF export
uses Arial on Windows; on Linux install DejaVu fonts (or set `PDF_FONT`). The Linux binary needs glibc 2.35+.
Don't run the desktop app and a server instance on the same data folder at the same time.

## Quick start (Docker)

```bash
cp .env.example .env            # edit SECRET_KEY and the admin credentials
python -m mygentree hash-password  # paste the printed line (with its quotes) into .env
docker compose up -d --build
```

The app listens on `http://<host>:8080`; data lives in `./data` (bind mount). See
[docs/synology.md](docs/synology.md) for DSM 7 deployment.

## Configuration

All configuration is via environment variables (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | random per start (with warning) | Session signing key. **Set it**, or logins are lost on restart. |
| `ADMIN_USERNAME` | `admin` | Login name. |
| `ADMIN_PASSWORD_HASH` | – | Werkzeug password hash (`python -m mygentree hash-password`). Single-quote it in `.env` because of the `$` characters. |
| `ADMIN_PASSWORD` | – | Plain password, hashed at startup. Development only. |
| `DATA_REPO_URL` | – | Git repository holding a copy of the data directory (`tree.json`, `portraits/`, `media/`, `settings.json`), e.g. `git@github.com:<you>/<tree-data>.git` or an https URL. Enables *Backup → Pull from data repository* and *Data → Sync* (needs `git`). A repository saved on the *Sync* page replaces all `DATA_REPO_*` values except `DATA_REPO_SSH_KEY`. |
| `DATA_REPO_BRANCH` | the repository's default | Branch or tag to pull. |
| `DATA_REPO_SSH_KEY` | – | Private key file for SSH URLs of a private repository (e.g. a read-only deploy key; mount it into the container, readable by uid 10001). |
| `DATA_REPO_USERNAME` / `DATA_REPO_PASSWORD` | – | Credentials for https URLs of a private repository; for GitHub any user name and a fine-grained token with access to its contents (read and write for *Sync*). |
| `DSM_URL` | – | Synology DSM address, e.g. `http://172.17.0.1:5000`: NAS accounts can then sign in, checked by DSM's login API (2-step codes supported). The admin account keeps working. |
| `DSM_ALLOWED_USERS` | all NAS accounts | Comma-separated DSM user names allowed to sign in when `DSM_URL` is set. |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` when served over HTTPS. |
| `MAX_UPLOAD_MB` | `64` | Max request body (media, GEDCOM, backups). |
| `MAX_ZIP_UNCOMPRESSED_MB` | `1024` | Max total uncompressed size accepted when restoring a ZIP. |
| `DATA_DIR` | `data` next to the `.env` file used, else in the working directory (`/app/data` in Docker) | Where `tree.json`, `media/`, `backups/` live. |
| `CREDENTIALS_DIR` | `~/.config/mygentree` (`%LOCALAPPDATA%\myGenTree` on Windows, `/app/credentials` in Docker) | Where access tokens saved on the *Sync* page are kept (`credentials.json`, mode 600), deliberately outside `DATA_DIR` so they never end up in backups, syncs or a data folder that is a git checkout. |
| `PORT` / `HOST` | `8080` / `0.0.0.0` | Listen address. |
| `ENV_FILE` | `./.env`, else `~/.config/mygentree/.env` | Settings file read at startup (real environment variables win). |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `PDF_FONT` | first DejaVu/Liberation/Arial found | Unicode `.ttf` used for PDF reports (a `-Bold` sibling is used for headings if present). The Docker image ships DejaVu. |
| `MYGENTREE_NO_BROWSER` | – | Desktop app only: don't open the browser (used by the smoke test). |

## Development

```bash
pip install -r requirements-dev.txt
python3 -m pytest
```

## Documentation

- [docs/schema.md](docs/schema.md) – JSON data model
- [docs/gedcom.md](docs/gedcom.md) – supported GEDCOM subset and mapping
- [docs/backup-restore.md](docs/backup-restore.md) – backups, restore, manual recovery
- [docs/synology.md](docs/synology.md) – Synology DS918+ (DSM 7) deployment
- [docs/limitations.md](docs/limitations.md) – known limitations
- [docs/security.md](docs/security.md) – security measures, known risks and mitigations
- [docs/windows.md](docs/windows.md) – step-by-step Windows installation and sync setup
- [README.ru.md](README.ru.md) – short guide in Russian for family members (usage, Windows, shared tree)
- [docs/replication-prompt.md](docs/replication-prompt.md) – prompt for an AI agent to rebuild the system from scratch

## Security notes

This is a LAN application. Do not expose port 8080 directly to the Internet. If you need remote
access, put it behind the Synology reverse proxy with HTTPS (set `SESSION_COOKIE_SECURE=true`)
and a VPN or DSM's own access controls. Built-in protections and the remaining risks are listed
in [docs/security.md](docs/security.md).
