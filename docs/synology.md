# Deploying on a Synology DS918+ (DSM 7)

The DS918+ is x86_64 (Intel Celeron J3455), so the standard `linux/amd64` image works.
You need **Container Manager** (DSM 7.2+; called *Docker* on older DSM 7) installed from
Package Center.

## 1. Prepare the folder

In **File Station** create a shared folder or subfolder, e.g. `/volume1/docker/mygentree`, with:

```
mygentree/
  compose.yaml       (from this repo)
  .env               (copy of .env.example, filled in)
  data/              (empty; the container writes here)
```

Generate secrets on any machine with Python:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"   # SECRET_KEY
python3 -m mygentree hash-password                            # ADMIN_PASSWORD_HASH (run from a checkout)
```

Put them into `.env`. The hash line must stay single-quoted (`ADMIN_PASSWORD_HASH='scrypt:…'`) because
Container Manager interpolates `$` in `.env` files. Keep `HOST_PORT=8080` (or another free port) and `DATA_PATH=./data`.

The container runs as UID/GID 10001. Give that user write access to `data/`: in an SSH session
on the NAS run `sudo chown -R 10001:10001 /volume1/docker/mygentree/data`, or, if you prefer to
avoid SSH, set the folder permission to *Everyone: Read/Write* in File Station.

## 2. Get the image onto the NAS

Option A – build on your workstation and push a tarball:

```bash
docker build --platform linux/amd64 -t mygentree:latest .
docker save mygentree:latest | gzip > mygentree.tar.gz
# copy mygentree.tar.gz to the NAS (File Station upload or scp), then in
# Container Manager → Image → Add → Add from file, choose the tarball.
```

Option B – copy the whole repository to `/volume1/docker/mygentree` and let Container Manager
build it (the `compose.yaml` contains a `build:` section).

## 3. Create the project

Container Manager → **Project** → **Create**:

- Project name: `mygentree`
- Path: `/volume1/docker/mygentree`
- Source: *Use existing docker-compose.yml* → pick `compose.yaml`

Click through; Container Manager reads `.env` from the same folder. After start, the container
shows a green **healthy** status (the health check calls `/healthz` every 30 s).

Open `http://<nas-ip>:8080` in a browser on the LAN and log in.

## 4. Keep it LAN-only (or add HTTPS)

- Do **not** create a router port-forward for 8080. Do not add it to QuickConnect.
- If you want HTTPS or a nicer hostname on the LAN: **Control Panel → Login Portal → Advanced →
  Reverse Proxy**, source `https://tree.<your-nas>.local:443` → destination
  `http://localhost:8080`. Attach a DSM certificate, then set `SESSION_COOKIE_SECURE=true` in
  `.env` and restart the project.
- For remote access use Synology VPN Server rather than exposing the app.

## 5. Update without losing data

Data is in the bind-mounted `data/` folder, never inside the container.

1. Build/import the new image (step 2) or `git pull` the new sources.
2. Container Manager → Project → `mygentree` → **Action → Build** (or **Stop**, then **Start**
   after importing a new image tarball with the same tag).
3. Verify the container is *healthy* and open the site.

`restart: unless-stopped` makes the container come back after a NAS reboot.

### Deploy from a Gitea repository on the NAS

With [Gitea](https://about.gitea.com/) (e.g. the SynoCommunity package, HTTP on port 8418) and a Gitea
Actions runner on the NAS, pushing a version tag (`git tag v0.4.0 && git push nas v0.4.0`) or *Actions →
Deploy to NAS → Run workflow* (for any branch or tag) redeploys the app; plain pushes to `main` do not.
`.gitea/workflows/deploy.yml` runs `deploy/nas-upgrade.sh`. It builds the image from that commit and
archives the data folder to `data/backups/deploy-<time>.tar.gz` (the last 5 are kept). It then replaces the
running container, keeping its environment, mounts and port (a missing `SECRET_KEY` is generated once and
kept from then on; a container without a `/app/credentials` mount gets the named volume
`<name>-credentials` there, so the *Sync* access token survives deploys). Repository secrets `ADMIN_PASSWORD` (or `ADMIN_PASSWORD_HASH`), `ADMIN_USERNAME` and
`SECRET_KEY` (*Settings → Actions → Secrets*) and variables `DSM_URL`, `DSM_ALLOWED_USERS` (*Settings →
Actions → Variables*), when set, override those settings. Without a `DSM_URL` the deploy sets it to this NAS's
DSM as seen from the container (`http://<docker bridge gateway>:5000`), so every NAS account can sign in;
limit that with `DSM_ALLOWED_USERS`. Anyone who signs in can edit everything. If the new container does
not answer `/healthz` with the new version, or nobody could sign in (DSM unreachable and no admin password),
the previous container is restored. Requirements:

- an `act_runner` container on the host network (so Gitea is `http://127.0.0.1:8418`), registered with the
  label `nas:host`, with the host's `/var/run/docker.sock` mounted and a Docker CLI in its image (DSM 7.1's
  Docker 20.10 needs a CLI of that age, e.g. the static `docker-20.10.24.tgz` from download.docker.com);
- Actions enabled for the repository (*Settings → Repository → Actions*);
- an existing myGenTree container (the first deploy takes over whichever container runs a myGenTree image)
  that publishes its port itself. Don't expose it through a Web Station web portal for the container: that
  is tied to the old container and its internal IP and blocks the port. For a host name or HTTPS, point a
  *Login Portal → Reverse Proxy* rule at `http://localhost:8080` instead.

The runner can control every container on the NAS, so only give push access to people you trust.

## 6. Backups

Point **Hyper Backup** (or a Snapshot Replication schedule) at `/volume1/docker/mygentree`.
That captures the tree, media, `.env` and the automatic safety copies. See
[backup-restore.md](backup-restore.md).

## Troubleshooting

- *Container exits immediately*: check **Container → Log**. Usual causes: `.env` missing,
  `ADMIN_PASSWORD_HASH`/`ADMIN_PASSWORD` unset, or `data/` not writable by UID 10001.
- *Login always fails*: the hash was pasted incomplete or without single quotes (it must start with
  `scrypt:` and be about 160 characters long). Regenerate it with `python -m mygentree hash-password`.
- *"unhealthy"*: the app is not answering on port 8080 inside the container; check the log.
- *Logged out after every restart*: `SECRET_KEY` is not set.
