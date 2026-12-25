# Backup and restore

## What to back up

Everything is in the data directory (`./data` locally, `/app/data` in the container,
`%APPDATA%\myGenTree` or `~/.local/share/mygentree` for the desktop app unless you chose another folder):

- `tree.json` — the whole tree
- `media/` — uploaded files
- `portraits/` — person portraits
- `backups/` — automatic safety copies (JSON only)
- `desktop-instance.json` — only while the desktop app runs; holds its sign-in link, don't share or commit it

Copying that directory (e.g. with Synology Hyper Backup or a nightly `rsync`) is a complete backup.

## Versioning the data in a private git repository

The code repository ignores `data/`, so the data directory can be its own (private!) git
repository, nested inside the checkout:

```bash
cd data
git init -b main
printf 'tmp/\nbackups/\ndesktop-instance.json\n' > .gitignore    # git history replaces the JSON safety copies
git add -A && git commit -m "Initial snapshot"
git remote add origin git@github.com:<you>/<tree-data-repo>.git   # create it as PRIVATE first
git push -u origin main
```

After editing the tree: `cd data && git add -A && git commit -m "Update tree" && git push`.
On another machine, clone the code, then clone the data repository into `data/`.
Share the data repository only with family members (GitHub → Settings → Collaborators).

To load that repository into a running instance (e.g. the NAS) from the web UI, set `DATA_REPO_URL`
(and `DATA_REPO_BRANCH` if not the default branch) and give the app read access:

- **SSH URL** (`git@github.com:<you>/<tree-data-repo>.git`): create a key pair without passphrase
  (`ssh-keygen -t ed25519 -N '' -f data-repo-key`), add the public key to the repository as a read-only
  *deploy key* (GitHub → Settings → Deploy keys), mount the private key into the container and set
  `DATA_REPO_SSH_KEY` to its path. The file must be readable by the app user (uid 10001 in Docker) and
  not by others (`chmod 600`). The host key is accepted on first use.
- **https URL**: set `DATA_REPO_USERNAME` and `DATA_REPO_PASSWORD`; for GitHub use a fine-grained
  personal access token limited to that repository with *Contents: read-only* (any user name works).

*Backup → Pull from data repository* then clones the repository, validates its `tree.json`, saves
`backups/tree-<timestamp>-pre-pull.json` and replaces the tree with it, copying `portraits/`, `media/`
and `settings.json` too. It only reads from the repository; local changes are not pushed back.

## From the web UI (*Backup* page)

- **Download JSON** — just `tree.json`.
- **Download ZIP** — `tree.json` + `media/` + `portraits/`. Restoring this reproduces the whole tree.
- **Restore** — upload a JSON or ZIP backup. The current tree is first saved to
  `backups/tree-<timestamp>-pre-restore.json`, then replaced. ZIPs are validated: only `tree.json`
  and `media/<basename>` / `portraits/<basename>` entries are accepted, and the total uncompressed size must stay under
  `MAX_ZIP_UNCOMPRESSED_MB`.

## Automatic safety copies

`backups/tree-<UTC timestamp>-<label>.json` is written before every destructive operation:
`pre-import` (replace-mode GEDCOM import), `pre-restore`, `pre-pull`, `pre-sample`. They are never deleted
automatically; prune them by hand if the folder grows.

## Manual recovery

1. Stop the container (`docker compose stop`).
2. Copy the desired `backups/tree-….json` over `data/tree.json`.
3. Start again. The file is validated on load; if it is corrupt the app logs an error and exits.

For a full disaster recovery: restore the `data/` folder from your NAS backup and start the
container with the same bind mount.
