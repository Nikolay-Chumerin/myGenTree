# Backup and restore

## What to back up

Everything is in the data directory (`./data` locally, `/app/data` in the container):

- `tree.json` — the whole tree
- `media/` — uploaded files
- `portraits/` — person portraits
- `backups/` — automatic safety copies (JSON only)

Copying that directory (e.g. with Synology Hyper Backup or a nightly `rsync`) is a complete backup.

## From the web UI (*Backup* page)

- **Download JSON** — just `tree.json`.
- **Download ZIP** — `tree.json` + `media/` + `portraits/`. Restoring this reproduces the whole tree.
- **Restore** — upload a JSON or ZIP backup. The current tree is first saved to
  `backups/tree-<timestamp>-pre-restore.json`, then replaced. ZIPs are validated: only `tree.json`
  and `media/<basename>` / `portraits/<basename>` entries are accepted, and the total uncompressed size must stay under
  `MAX_ZIP_UNCOMPRESSED_MB`.

## Automatic safety copies

`backups/tree-<UTC timestamp>-<label>.json` is written before every destructive operation:
`pre-import` (replace-mode GEDCOM import), `pre-restore`, `pre-sample`. They are never deleted
automatically; prune them by hand if the folder grows.

## Manual recovery

1. Stop the container (`docker compose stop`).
2. Copy the desired `backups/tree-….json` over `data/tree.json`.
3. Start again. The file is validated on load; if it is corrupt the app logs an error and exits.

For a full disaster recovery: restore the `data/` folder from your NAS backup and start the
container with the same bind mount.
