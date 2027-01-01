#!/bin/sh
# Back up the running appliance into a new folder.
#
#     sh scripts/backup.sh /var/backups/modelbox
#
# The folder is named for the time, in UTC, and holds what a restore needs:
#   database.sql        every record, from pg_dump
#   env                 .env: the keys that read the stored connection secrets
#   model_router.yaml   the router file
#   SHA256SUMS          what scripts/restore.sh checks them against
#
# It holds the appliance's secrets, so only the user who runs this can read it.
# A backup that does not finish leaves no folder, and exits with an error.
#
# COMPOSE_FILE, if you start the appliance with it, is used here too.
set -eu

fail() {
    echo "Backup failed: $1" >&2
    exit 1
}

[ "$#" -eq 1 ] || fail "name the folder to keep backups in, and nothing else."

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

compose() {
    if [ -n "${COMPOSE_FILE:-}" ]; then
        docker compose --env-file "$root/.env" "$@"
    else
        docker compose --env-file "$root/.env" -f "$root/docker/docker-compose.appliance.yml" "$@"
    fi
}

[ -f "$root/.env" ] || fail "$root/.env does not exist."

umask 077
mkdir -p -- "$1"
folder=$(CDPATH= cd -- "$1" && pwd)
name="modelbox-$(date -u +%Y%m%dT%H%M%SZ)"
[ ! -e "$folder/$name" ] || fail "$folder/$name already exists."
partial=$(mktemp -d "$folder/.unfinished-XXXXXX")
trap 'rm -rf -- "${partial:?}"' EXIT
trap 'exit 1' HUP INT TERM

# --no-privileges: the application's database account is not in a dump, so its
# grants are left out; the appliance writes them again when it starts.
compose exec -T postgres-db pg_dump -U modelbox -d modelbox_metadata --no-privileges \
    </dev/null >"$partial/database.sql" || fail "the database could not be read. Is the appliance running?"
tail -n 10 "$partial/database.sql" | grep -q '^-- PostgreSQL database dump complete' ||
    fail "the copy of the database is not complete."

cp -- "$root/.env" "$partial/env"
cp -- "$root/config/model_router.yaml" "$partial/model_router.yaml"
(cd -- "$partial" && sha256sum database.sql env model_router.yaml >SHA256SUMS)

mv -- "$partial" "$folder/$name"
trap - EXIT
echo "Backup written to $folder/$name"
