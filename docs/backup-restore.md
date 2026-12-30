# Backup and restore

## What to back up

Everything is in the data directory (`./data` locally, `/app/data` in the container,
`%APPDATA%\myGenTree` or `~/.local/share/mygentree` for the desktop app unless you chose another folder):

- `tree.json` — the whole tree
- `media/` — uploaded files
- `portraits/` — person portraits
- `backups/` — automatic safety copies (JSON only)
- `sync/` — repository settings with the access token and the copy of the last sync; don't share or commit it
- `desktop-instance.json` — only while the desktop app runs; holds its sign-in link, don't share or commit it

Copying that directory (e.g. with Synology Hyper Backup or a nightly `rsync`) is a complete backup.

## Versioning the data in a private git repository

The code repository ignores `data/`, so the data directory can be its own (private!) git
repository, nested inside the checkout:

```bash
cd data
git init -b main
printf 'tmp/\nbackups/\nsync/\ndesktop-instance.json\n' > .gitignore    # git history replaces the JSON safety copies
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
and `settings.json` too. It only reads from the repository and replaces local changes; use *Sync* (below) to merge both ways.

## Two-way sync from the web UI (*Data → Sync*)

The easiest way to keep the tree in a private repository, and to share it between several
installations (NAS, desktop app, a relative's computer):

1. Create an empty **private** repository, e.g. on GitHub.
2. Create a fine-grained personal access token (GitHub → Settings → Developer settings →
   Fine-grained tokens) for just that repository with *Contents: Read and write*.
3. On *Data → Sync* enter the repository's https address and the token, save, click **Sync now**.
   Do the same on every other installation that should share the tree.

The token is kept outside the data directory, in `credentials.json` in `CREDENTIALS_DIR` (default
`~/.config/mygentree`, `%LOCALAPPDATA%\myGenTree` on Windows, `/app/credentials` in Docker), with mode
600 in a 700 directory, so it is never part of a backup, a sync or a data folder that is itself a git
checkout. It is never shown again and never uploaded. A token saved by an older version in
`sync/config.json` (or inside the repository address) is moved there automatically. *Disconnect* deletes it. SSH URLs work too, with `DATA_REPO_SSH_KEY`
(the deploy key then needs write access). Other optional fields: branch and user name (Gitea etc.).

What *Sync now* does:

1. Clones the repository and reads its `tree.json` and `settings.json`.
2. Merges it with this tree **three-way**, using the copy saved at the end of the last sync
   (`sync/base.json`) to tell who changed what. People, families and files are matched by ID and
   merged detail by detail: a name corrected here and a birth place added elsewhere both survive;
   records added or deleted on either side are added or deleted. Events are matched by type
   (when a person has one of that type), children by person, other lists item by item.
3. If the same detail was changed differently on both sides (or a record was deleted on one side
   and edited on the other), a page lists those details with *This copy* / *Repository* choices.
   Nothing is written until you continue.
4. A record deleted on one side but newly used on the other (e.g. given a new partner) is kept;
   the result must pass validation, otherwise nothing changes.
5. Writes the result with exactly the portraits and media files it uses to the repository,
   commits (author: the signed-in user) and pushes. If somebody pushed in the meantime nothing is
   changed and you simply sync again.
6. Saves `backups/tree-<timestamp>-pre-sync.json`, then the merged tree, settings and missing files here.

The first sync with a repository has no common copy yet: an empty repository receives this tree,
an empty tree here receives the repository's, and if both hold data every detail that differs
between records with the same ID is offered as a choice. Two unrelated trees are simply combined —
use GEDCOM *Merge* to join duplicates instead. A file with the same name but different content in
both copies keeps this copy's version.

## From the web UI (*Backup* page)

- **Download JSON** — just `tree.json`.
- **Download ZIP** — `tree.json` + `media/` + `portraits/`. Restoring this reproduces the whole tree.
- **Restore** — upload a JSON or ZIP backup. The current tree is first saved to
  `backups/tree-<timestamp>-pre-restore.json`, then replaced. ZIPs are validated: only `tree.json`
  and `media/<basename>` / `portraits/<basename>` entries are accepted, and the total uncompressed size must stay under
  `MAX_ZIP_UNCOMPRESSED_MB`.

## Automatic safety copies

`backups/tree-<UTC timestamp>-<label>.json` is written before every destructive operation:
`pre-import` (replace-mode GEDCOM import), `pre-restore`, `pre-pull`, `pre-sync`, `pre-sample`. They are never deleted
automatically; prune them by hand if the folder grows.

## Undo

Deleting a person or a union, unlinking, merging unions and removing a portrait, photo or file show an
**Undo** button in the message that follows. Before the action, `backups/undo/<token>/` receives a copy of
`tree.json`; files the action removes are moved there instead of being deleted, and `meta.json` records a
hash of the tree as saved afterwards. Undo puts both back, but only while `tree.json` is unchanged since the
action — after any other edit it is refused. The newest 20 snapshots are kept for up to 7 days. They are not
part of the ZIP backup or of *Sync*.

## Manual recovery

1. Stop the container (`docker compose stop`).
2. Copy the desired `backups/tree-….json` over `data/tree.json`.
3. Start again. The file is validated on load; if it is corrupt the app logs an error and exits.

For a full disaster recovery: restore the `data/` folder from your NAS backup and start the
container with the same bind mount.
