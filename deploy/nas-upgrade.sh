#!/bin/sh
# Rebuild the myGenTree image from a source checkout and replace the running container, keeping its
# settings (app environment variables), data mount and port. Used by .gitea/workflows/deploy.yml on a
# self-hosted runner that talks to the host's Docker daemon; works the same when run by hand as root.
#
# usage: sh deploy/nas-upgrade.sh [SOURCE_DIR]
# env:   MYGENTREE_CONTAINER (default mygentree), MYGENTREE_BACKUP_DIR (host path, default
#        /volume1/docker/mygentree/backups)
#
# Before switching, the data folder is archived to $MYGENTREE_BACKUP_DIR/data-<time>.tar.gz. The previous
# container is kept stopped as <name>-old until the next deploy; if the new one does not report the new
# version within a minute, the previous one is restored.
set -eu
SRC=${1:-.}
NAME=${MYGENTREE_CONTAINER:-mygentree}
BACKUP_DIR=${MYGENTREE_BACKUP_DIR:-/volume1/docker/mygentree/backups}
APP_VARS='^(SECRET_KEY|ADMIN_USERNAME|ADMIN_PASSWORD|ADMIN_PASSWORD_HASH|SESSION_COOKIE_SECURE|MAX_UPLOAD_MB|MAX_ZIP_UNCOMPRESSED_MB|LOG_LEVEL|PDF_FONT|DATA_DIR|PORT)='
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/mygentree/__init__.py")
STAMP=$(date +%Y%m%d-%H%M%S)

# The current container: $NAME, or (first deploy) whichever container runs a myGenTree image.
if docker inspect "$NAME" >/dev/null 2>&1; then
    OLD=$NAME
else
    OLD=$(docker ps -a --format '{{.Names}} {{.Image}}' | awk 'tolower($2) ~ /gentree/ && $1 !~ /-old$/ {print $1; exit}')
fi
[ -n "$OLD" ] || { echo "no existing myGenTree container found; create the first one as in docs/synology.md" >&2; exit 1; }
echo "deploying myGenTree $VERSION over container $OLD ($(docker inspect -f '{{.Config.Image}}' "$OLD"))"

ENVFILE=$(mktemp)
trap 'rm -f "$ENVFILE"' EXIT
docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$OLD" | grep -E "$APP_VARS" > "$ENVFILE" || true
grep -q '^SECRET_KEY=' "$ENVFILE" || { echo "$OLD has no SECRET_KEY; aborting" >&2; exit 1; }
grep -qE '^ADMIN_PASSWORD(_HASH)?=' "$ENVFILE" || { echo "$OLD has no admin password; aborting" >&2; exit 1; }
echo "settings carried over: $(cut -d= -f1 "$ENVFILE" | tr '\n' ' ')"

DATA=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{if eq .Type "volume"}}{{.Name}}{{else}}{{.Source}}{{end}}{{end}}{{end}}' "$OLD")
[ -n "$DATA" ] || { echo "$OLD has no /app/data mount; aborting so no data is lost" >&2; exit 1; }
if [ "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$OLD")" = host ]; then
    NET="--network host"
else
    HOSTPORT=$(docker inspect -f '{{with index .HostConfig.PortBindings "8080/tcp"}}{{(index . 0).HostPort}}{{end}}' "$OLD")
    NET="-p ${HOSTPORT:-8080}:8080"
fi
echo "data: $DATA  network: $NET"

docker build --label org.mygentree.deploy=1 -t "mygentree:$VERSION" -t mygentree:latest "$SRC"

echo "backing up data to $BACKUP_DIR/data-$STAMP.tar.gz"
docker run --rm --user 0 --volumes-from "$OLD" -v "$BACKUP_DIR:/backups" --entrypoint tar "mygentree:$VERSION" \
    czf "/backups/data-$STAMP.tar.gz" -C /app data

docker rm -f "$NAME-old" >/dev/null 2>&1 || true
docker stop "$OLD" >/dev/null
docker rename "$OLD" "$NAME-old"
docker update --restart=no "$NAME-old" >/dev/null

rollback() {
    echo "myGenTree $VERSION did not become healthy; restoring the previous container" >&2
    docker logs --tail 40 "$NAME" >&2 || true
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    docker rename "$NAME-old" "$OLD"
    docker update --restart=unless-stopped "$OLD" >/dev/null
    docker start "$OLD" >/dev/null
    exit 1
}

# shellcheck disable=SC2086
docker run -d --name "$NAME" --restart unless-stopped --env-file "$ENVFILE" $NET \
    -v "$DATA:/app/data" "mygentree:$VERSION" >/dev/null || rollback

HEALTH="import os,urllib.request; print(urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8080'), timeout=3).read().decode())"
i=0
until docker exec "$NAME" python -c "$HEALTH" 2>/dev/null | grep -q "\"version\":\"$VERSION\""; do
    i=$((i + 1))
    [ $i -lt 30 ] || rollback
    sleep 2
done
echo "OK: $(docker exec "$NAME" python -c "$HEALTH")"
echo "previous container kept stopped as $NAME-old (removed by the next deploy)"
# images of earlier deploys that lost their tags to this build
docker image prune -f --filter label=org.mygentree.deploy=1 >/dev/null || true
