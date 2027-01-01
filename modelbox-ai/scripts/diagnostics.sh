#!/bin/sh
# Write one text file that says how the appliance is, to read and then send.
#
#     sh scripts/diagnostics.sh report.txt
#     sh scripts/diagnostics.sh report.txt --with-logs
#
# It collects what is listed below and nothing else. Of a setting in .env it says
# whether it has a value, and never what the value is. What Docker or the
# database reports as an error is not copied, because it can quote a value.
#
# --with-logs adds the last lines of each service's log, with secrets, email
# addresses and session tokens taken out by scripts/remove_secrets.py. They can
# still hold names of tables and columns, and other text that people entered.
#
# Only the user who runs this can read the file. It changes nothing.
#
# COMPOSE_FILE, if you start the appliance with it, is used here too.
set -eu

fail() {
    echo "No report was written: $1" >&2
    exit 1
}

logs=no
case "$#:${2:-}" in
    1:) ;;
    2:--with-logs) logs=yes ;;
    *) fail "name the file to write, then --with-logs to add the logs." ;;
esac

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
[ -f "$root/.env" ] || fail "$root/.env does not exist."
[ ! -e "$1" ] || fail "$1 already exists."

compose() {
    if [ -n "${COMPOSE_FILE:-}" ]; then
        docker compose --env-file "$root/.env" "$@"
    else
        docker compose --env-file "$root/.env" -f "$root/docker/docker-compose.appliance.yml" "$@"
    fi
}

umask 077
partial=$(mktemp "$1.unfinished-XXXXXX") || fail "the file could not be made."
cleaned=$(mktemp "$1.unfinished-XXXXXX") || fail "the file could not be made."
trap 'rm -f -- "${partial:?}" "${cleaned:?}"' EXIT
trap 'exit 1' HUP INT TERM

section() {
    printf '\n== %s ==\n' "$1"
}
# Its output, or a line that says there is none. Never its error.
read_from() {
    "$@" 2>/dev/null </dev/null || echo "could not be read"
}

# Read inside the backend, which answers on its own port only.
HEALTH='
import json, urllib.request
h = json.load(urllib.request.urlopen("http://localhost:8000/health", timeout=10))
print("status:", h["status"])
print("version:", h["version"])
print("air-gapped:", h["airgapped"])
print("failed audit writes:", h["audit"]["write_failures"])
print("provider settings with a problem:", len(h["providers"]["problems"]))
for task, entry in sorted(h["providers"]["tasks"].items()):
    print("AI task", task + ":", "ready" if entry["ready"] else "no provider configured")
'

ROWS="SELECT tablename || ': ' || (xpath('/row/n/text()', query_to_xml(
    format('SELECT count(*) AS n FROM public.%I', tablename), false, true, '')))[1]::text
    FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"

query() {
    compose exec -T postgres-db psql -X -q -tA -U modelbox -d modelbox_metadata -c "$1"
}

# The names of the settings this release knows are in .env.example.
settings() {
    others=0
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            '' | '#'*) continue ;;
            [A-Z]*=*) name=${line%%=*} ;;
            *) others=$((others + 1)); continue ;;
        esac
        case "$name" in *[!A-Z0-9_]*) others=$((others + 1)); continue ;; esac
        value=$(printf '%s' "${line#*=}" | tr -d '\r')
        [ -n "$value" ] && state="has a value" || state="empty"
        if grep -q "^$name=" "$root/.env.example" || [ "$name" = COMPOSE_PROFILES ] || [ "$name" = HTTPS_PORT ]; then
            echo "$name: $state"
        else
            echo "$name: $state (not listed in .env.example)"
        fi
    done <"$root/.env"
    [ "$others" -eq 0 ] || echo "lines that are not a setting: $others"
}

{
    echo "ModelBox AI diagnostics, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "Read this before you send it."

    section "Server"
    read_from sed -n 's/^PRETTY_NAME=//p' /etc/os-release
    read_from uname -srm
    read_from docker version --format 'Docker {{.Server.Version}}'
    printf 'Compose '
    read_from docker compose version --short
    read_from sed -n 's/^\(MemTotal\|MemAvailable\): */\1: /p' /proc/meminfo
    printf 'Disk: '
    read_from df -Ph "$root" | awk 'NR == 2 { print $2 " in all, " $4 " free" } NR == 1 && /could/ { print }'

    section "Containers"
    read_from compose ps -a --format '{{.Service}}: {{.Status}}, {{.Image}}'

    section "Health"
    read_from compose exec -T modelbox-backend python -c "$HEALTH"

    section "Database"
    printf 'migration: '
    read_from query 'SELECT version_num FROM alembic_version'
    echo "rows in each table:"
    read_from query "$ROWS"

    section "Settings in .env"
    settings
} >"$partial"

if [ "$logs" = yes ]; then
    {
        cat -- "$root/.env"
        printf '\n%s\n' "=== the logs begin ==="
        compose logs --no-color --tail 500 2>/dev/null </dev/null
    } | compose run --rm --no-deps -T modelbox-backend \
        python -c "$(cat -- "$root/scripts/remove_secrets.py")" >"$cleaned" 2>/dev/null ||
        fail "secrets could not be taken out of the logs. Run it again without --with-logs."
    {
        section "Logs, the last 500 lines of each service"
        echo "Secrets, email addresses and session tokens are removed. Names of tables and"
        echo "columns, and other text that people entered, can remain."
        cat -- "$cleaned"
    } >>"$partial"
fi

mv -- "$partial" "$1"
rm -f -- "${cleaned:?}"
trap - EXIT
echo "Report written to $1"
echo "Read it before you send it."
