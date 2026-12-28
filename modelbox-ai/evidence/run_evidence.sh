#!/bin/sh
# Build a fresh ModelBox appliance with AI off, run the evidence scenario on it,
# and leave one folder of artifacts for each step.
#
#   sh evidence/run_evidence.sh [output folder]
#
# The output folder is evidence/artifacts unless you name one. It must be empty
# or absent: nothing is overwritten. Start with EVIDENCE_INDEX.md in it. Exit 0
# means every check passed; any other exit means the pack is not complete.
#
# Needs Docker with Compose, and Python 3.9 or later. Run it from a fresh clone:
# it writes modelbox-ai/.env with new secrets, and refuses if that file exists,
# so your own settings and provider keys are never read. The appliance is the
# Compose project "modelbox-evidence", apart from any other you run, and is
# removed at the end with its database and that .env.
#
#   UI_PORT        the port to publish (13080)
#   EVIDENCE_KEEP  set to 1 to leave the appliance and its .env in place
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
project=modelbox-evidence
out=${1:-$root/evidence/artifacts}

# Both AI controls, off. The shell's value wins over the one in .env.
# CI's negative control sets EVIDENCE_AIRGAPPED=false and requires step 7 to fail.
AIRGAPPED=${EVIDENCE_AIRGAPPED:-true}
MODELBOX_ALLOW_PROVIDER_CALLS=0
UI_PORT=${UI_PORT:-13080}
export AIRGAPPED MODELBOX_ALLOW_PROVIDER_CALLS UI_PORT

refuse() {
    echo "run_evidence: $1" >&2
    exit 2
}

python=$(command -v python3 || command -v python) || refuse "Python 3 is not installed"
docker compose version > /dev/null || refuse "Docker Compose is not available"
[ ! -e "$root/.env" ] || refuse "$root/.env exists. Run this from a fresh clone, so your settings are not used."
if [ -e "$out" ] && [ -n "$(ls -A "$out")" ]; then
    refuse "$out is not empty. Name another folder, or move it away."
fi
label="label=com.docker.compose.project=$project"
if [ -n "$(docker ps -aq --filter "$label")$(docker volume ls -q --filter "$label")" ]; then
    refuse "an earlier run is still here. Remove it: docker compose -p $project down -v"
fi

set -- docker compose -p "$project" --env-file "$root/.env" \
    -f "$root/docker/docker-compose.appliance.yml" -f "$root/evidence/compose.yml"
compose() {
    docker compose -p "$project" --env-file "$root/.env" \
        -f "$root/docker/docker-compose.appliance.yml" -f "$root/evidence/compose.yml" "$@"
}

finish() {
    status=$?
    trap - EXIT
    if [ "$status" -ne 0 ]; then
        compose ps -a >&2 || true
        compose logs --no-color --tail 100 modelbox-migrate modelbox-backend >&2 || true
    fi
    if [ "${EVIDENCE_KEEP:-0}" = 1 ]; then
        echo "run_evidence: left running. Remove it: docker compose -p $project down -v" >&2
    else
        compose down -v --remove-orphans > /dev/null 2>&1 || echo "run_evidence: could not remove $project" >&2
        rm -f -- "${root:?}/.env"
    fi
    exit "$status"
}

sh "$root/scripts/init-env.sh"
trap finish EXIT
trap 'exit 130' INT TERM

compose up -d --build
mkdir -p "$out"
"$python" "$root/evidence/run.py" --base-url "http://localhost:$UI_PORT" --out "$out" -- "$@"
