# Copilot Instructions

Read [CODING.md](../CODING.md) before making changes. Its behavioral rules
apply to all work in this repository:

- State assumptions and ask for clarification when requirements have multiple
  reasonable interpretations.
- Prefer the smallest solution that satisfies the request; do not add
  speculative features or abstractions.
- Keep changes surgical. Do not refactor or clean up unrelated code.
- Define a verifiable success criterion for multi-step work and validate the
  requested behavior.

## Project scope

`myGenTree` is a private, self-hosted family-tree web application (Flask +
Jinja2 + vanilla JS, JSON-file storage, GEDCOM 5.5.1 import/export) packaged
as a single Docker container for a Synology NAS. `TASK.md` is the spec.

## Layout

- `mygentree/` – application package. `model.py`, `dates.py`, `storage.py`,
  `tree_ops.py`, `validation.py`, `gedcom.py`, `merge.py`, `kinship.py`
  (relationship terms), `report.py` (readable report model), `report_formats.py` (HTML/MD/DOCX/PDF renderers) `family_dates.py` (important dates as text/MD/CSV) `data_repo.py` (git clone/push of a data repository), `credentials.py` (per-user token store outside the data dir) and `sync.py` (three-way tree merge for *Sync*) are pure Python with no Flask
  dependency; `__init__.py` (`create_app`), `auth.py`, `forms.py`,
  `views_people.py`, `views_data.py` are the web layer. `desktop.py` is the
  desktop launcher (`mygentree desktop`), packaged by `packaging/mygentree.spec` (PyInstaller) and
  built for Windows/Linux/macOS by `.github/workflows/desktop.yml`.
- `mygentree/templates/`, `mygentree/static/` – Jinja2 templates, `app.css`,
  `tree.js` (SVG tree renderer, card actions menu + relate dialog). No external/CDN assets.
- Quick relate forms (profile and tree dialog) share the `relate_fields` macro and post to
  `people.person_relate`; pages that send users elsewhere pass a local `back` URL (`auth.local_url`).
- `tests/` – pytest suite (`test_core.py`, `test_gedcom.py`, `test_web.py`,
  fixtures in `tests/fixtures/`). `mygentree/sample_tree.json` is fictional sample data.
- `deploy/nas-upgrade.sh` + `.gitea/workflows/deploy.yml` – redeploy on the NAS from a Gitea repo.
- `docs/` – schema, GEDCOM mapping, backup/restore, Synology, limitations.

## Commands

```bash
pip install -r requirements-dev.txt
python3 -m pytest                          # full suite
python3 -m pytest tests/test_gedcom.py     # one file
python3 -m pytest -k "round_trip"          # by name
SECRET_KEY=dev ADMIN_PASSWORD=x python3 -m mygentree   # run locally on :8080 (also reads ./.env)
pipx install . && mygentree init && mygentree     # user-wide command (~/.config/mygentree/.env)
docker compose up -d --build               # container (needs .env)
```

## Conventions

- Tree data is a plain dict tree (`model.py`); mutate then `storage.save()`.
  Never write `tree.json` directly.
- Dates are stored verbatim strings; parse with `dates.parse_date`.
- Every POST form must include the `csrf_token` hidden field (`_macros.html`).
- Environment variables are the only configuration (`__init__.py`
  `config_from_env`); document new ones in `README.md` and `.env.example`.
- UI strings: wrap in `_("English text")` (templates and flashes) and add the
  Russian entry to `TRANSLATIONS["ru"]` in `mygentree/i18n.py`; counts use
  `_n(singular, plural, n)`. Default language is `ru`, default theme `dark`
  (cookies `lang`/`theme`, set via `POST /prefs`). Web tests set `lang=en`.
  Sex-dependent words go through helpers like `i18n.living_label(sex)` rather than `_()`.
- Per-person files live in `data/portraits/` (`person["portrait"]` holds the basename, built by
  `model.portrait_stem`); go through `Storage.portrait_path` / `free_portrait_name`, never raw paths.
- Secrets (repository tokens) never go into `DATA_DIR` or the repo: use `CredentialStore`
  (`app.extensions["credentials"]`). The repo is public: never commit binaries or screenshots.
- `kinship.py` must stay a single standard-library-only file (reusable elsewhere); tree access goes
  through the `tree_ops.kinship` adapter.
- Write private files with `storage.write_atomic`; validate file names with `storage.safe_name`.
- Add tests for new behaviour in the matching `tests/test_*.py` file.

## Git workflow

- Every new feature or fix goes on its own branch off `main`, named with a type prefix:
  `feature/…`, `fix/…` (also `docs/…`, `refactor/…`, `chore/…` as appropriate).
- Merge into `main` only after the full test suite (`python3 -m pytest`) and any other
  evaluation pass on the branch; never commit work directly to `main`.
- After merging, bump the version if needed (user-visible change): update `__version__` and
  `__release_date__` (UTC, ISO `YYYY-MM-DDTHH:MM:SSZ`) in `mygentree/__init__.py`, commit as `Release X.Y.Z`, and tag `vX.Y.Z`.
- After each tag bump, push `main` and the new tag to both remotes (`github` and `nas`).
