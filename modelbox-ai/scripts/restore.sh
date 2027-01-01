#!/bin/sh
# Check a backup made by scripts/backup.sh, or replace the database with it.
#
#     sh scripts/restore.sh /var/backups/modelbox/modelbox-20270101T020000Z
#     sh scripts/restore.sh /var/backups/modelbox/modelbox-20270101T020000Z --replace-database
#
# The first changes nothing. The second makes the same checks, and only if they
# all pass stops the appliance, deletes its database, loads the backup into a
# new one, and starts the appliance. Every record made since the backup is lost.
#
# Checked first, with everything still in place: the files are the ones that
# were backed up, the copy of the database is complete, .env holds the
# encryption key it was made with, and this release can read its version.
#
# COMPOSE_FILE, if you start the appliance with it, is used here too.
set -eu

fail() {
    echo "Not restored: $1" >&2
    echo "Nothing was changed." >&2
    exit 1
}

replace=no
case "$#:${2:-}" in
    1:) ;;
    2:--replace-database) replace=yes ;;
    *) fail "name one backup folder, then --replace-database to restore it." ;;
esac

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
backup=$(CDPATH= cd -- "$1" 2>/dev/null && pwd) || fail "$1 is not a folder."

compose() {
    if [ -n "${COMPOSE_FILE:-}" ]; then
        docker compose --env-file "$root/.env" "$@"
    else
        docker compose --env-file "$root/.env" -f "$root/docker/docker-compose.appliance.yml" "$@"
    fi
}

# --- Checks: nothing is changed until all of them pass ------------------------

for file in database.sql env model_router.yaml SHA256SUMS; do
    [ -f "$backup/$file" ] || fail "$backup has no $file."
done
for file in database.sql env model_router.yaml; do
    grep -q "^[0-9a-f]\{64\} [ *]$file\$" "$backup/SHA256SUMS" || fail "SHA256SUMS does not name $file."
done
(cd -- "$backup" && sha256sum --check --quiet SHA256SUMS) >&2 ||
    fail "a file is not the one that was backed up."
tail -n 10 "$backup/database.sql" | grep -q '^-- PostgreSQL database dump complete' ||
    fail "the copy of the database is not complete."

# The value is compared and never printed.
encryption_key() {
    sed -n 's/^ENCRYPTION_KEY=//p' "$1" | tr -d '\r' | tail -n 1
}
[ -f "$root/.env" ] || fail "$root/.env does not exist. Put the backup's env file there first."
[ -n "$(encryption_key "$backup/env")" ] || fail "the backup's env file has no ENCRYPTION_KEY."
[ "$(encryption_key "$root/.env")" = "$(encryption_key "$backup/env")" ] ||
    fail "ENCRYPTION_KEY in .env is not the backup's, so stored connection secrets could not be read."

revision=$(awk '/^COPY public\.alembic_version / { getline; print; exit }' "$backup/database.sql")
case "$revision" in
    '' | *[!0-9A-Za-z_]*) fail "the copy of the database does not name its version." ;;
esac
compose run --rm --no-deps -T modelbox-migrate python -m alembic show "$revision" </dev/null >/dev/null 2>&1 ||
    fail "this release could not read database version $revision. Is the backup from a later release?"

project=$(compose config | sed -n 's/^name: //p')
[ -n "$project" ] || fail "the appliance's name could not be read from its compose file."

echo "The backup is complete. Database version: $revision."
cmp -s "$backup/model_router.yaml" "$root/config/model_router.yaml" ||
    echo "config/model_router.yaml is not the backup's. A restore leaves it as it is."
if [ "$replace" = no ]; then
    echo "Nothing was changed. To replace the database, run this again with --replace-database."
    exit 0
fi

# --- From here the database is replaced ---------------------------------------

unfinished() {
    echo "The restore did not finish, and the appliance is not ready for use." >&2
    echo "The backup is unchanged: put right what is reported above, and run this again." >&2
}
trap unfinished EXIT
trap 'exit 1' HUP INT TERM

echo "Stopping the appliance."
compose rm --stop --force modelbox-ui modelbox-backend modelbox-worker modelbox-migrate postgres-db </dev/null

echo "Replacing the database."
docker volume ls --quiet --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.volume=pgdata" |
    while read -r volume; do docker volume rm -- "$volume" >/dev/null; done
compose up -d --wait postgres-db </dev/null
# A new database first answers on its own socket only, while it is being made,
# and then restarts. Over TCP it answers once it is ready to be loaded.
tries=0
until compose exec -T postgres-db pg_isready -q -h 127.0.0.1 -U modelbox -d modelbox_metadata </dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 60 ] || { echo "The new database did not start." >&2; exit 1; }
    sleep 1
done
query() {
    compose exec -T postgres-db psql -X -q -U modelbox -d modelbox_metadata -v ON_ERROR_STOP=1 "$@"
}
[ "$(query -tAc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'" </dev/null)" = 0 ] ||
    { echo "The new database is not empty." >&2; exit 1; }
query --single-transaction -o /dev/null <"$backup/database.sql"
[ "$(query -tAc 'SELECT version_num FROM alembic_version' </dev/null)" = "$revision" ] ||
    { echo "The restored database is not at version $revision." >&2; exit 1; }

echo "Starting the appliance."
compose up -d </dev/null

trap - EXIT
echo "Restored from $backup"
