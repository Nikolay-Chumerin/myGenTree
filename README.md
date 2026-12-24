# myGenTree

A small, private, self-hosted family-tree web application for a single household.
Flask + Jinja2 + vanilla JavaScript, JSON-file storage, GEDCOM 5.5.1 import/export,
interactive SVG tree, backups, and a single Docker container that runs on a Synology DS918+.

No external services, no CDN assets, no telemetry. Everything stays on your NAS.

## Features

- People, families (partners + children with birth/adopted/foster/step relation), events, notes, sources, media.
- Names in two spellings (Latin + native script, e.g. Russian); the UI language decides which is shown first.
- One portrait per person (JPEG/PNG/GIF/WebP), stored as `data/portraits/<Given_Surname>_<birth date>.<ext>`; shown on the profile, in the people list and on tree cards. Deceased people carry a black mourning ribbon on their tree card.
- Russian (default) and English interface; dark (default) and light theme, switchable from the header and remembered per browser.
- Interactive tree, shown on start for the oldest ancestor: ancestors and descendants together, horizontal or vertical layout, large branches folded until selected, animated transitions, pan with left/middle mouse and wheel zoom, per-card edit shortcut, partner links that open the partner's tree, plus an accessible text outline. The dashboard is at `/overview`.
- GEDCOM 5.5.1 import (add, merge with per-person matching and per-field conflict resolution, or replace; with preview, duplicate detection and validation) and export (all / ancestors / descendants).
- Readable report of the whole tree, ancestors, descendants or all relatives of a person (**Report** in the menu or on a profile) as HTML, Markdown, Word (DOCX) or PDF: a numbered list by generation where every relative is a link to their entry in the same document. Names, birth/death dates and parents/partners/children by default; places, siblings, other events, alternative names, notes and sources on request.
- Full backup (JSON or ZIP with media) and restore; automatic safety backups before import/restore/replace.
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

Open http://127.0.0.1:8080 and log in. Data is written to `./data`.
(The virtual environment is required on Debian/Ubuntu: installing into the system Python
fails with `externally-managed-environment`.)
Use **Settings → Load sample tree** to try it with fictional data.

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
| `SESSION_COOKIE_SECURE` | `false` | Set `true` when served over HTTPS. |
| `MAX_UPLOAD_MB` | `64` | Max request body (media, GEDCOM, backups). |
| `MAX_ZIP_UNCOMPRESSED_MB` | `1024` | Max total uncompressed size accepted when restoring a ZIP. |
| `DATA_DIR` | `data` (`/app/data` in Docker) | Where `tree.json`, `media/`, `backups/` live. |
| `PORT` / `HOST` | `8080` / `0.0.0.0` | Listen address. |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `PDF_FONT` | first DejaVu/Liberation/Arial found | Unicode `.ttf` used for PDF reports (a `-Bold` sibling is used for headings if present). The Docker image ships DejaVu. |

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

## Security notes

This is a LAN application. Do not expose port 8080 directly to the Internet. If you need remote
access, put it behind the Synology reverse proxy with HTTPS (set `SESSION_COOKIE_SECURE=true`)
and a VPN or DSM's own access controls.
