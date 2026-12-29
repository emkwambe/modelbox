#!/bin/sh
# Start a fresh ModelBox appliance with AI off, run the evidence scenario on it,
# and leave one folder of artifacts for each step. The appliance is built from
# this checkout, or runs published images that you name by digest.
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
#
# To run on published images and build nothing, set both of these, each to an
# image named by its digest (name@sha256:…). A tag is refused, because it can
# move. Check out the release's own tag first, so the settings match the images.
#   EVIDENCE_BACKEND_IMAGE
#   EVIDENCE_FRONTEND_IMAGE
#
# To record the demonstration in a browser instead of running the scenario, set
# EVIDENCE_RECORD=1. It also needs Node, and Playwright installed in e2e/.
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

by_digest() {
    printf '%s\n' "$2" | grep -Eq '^[^@ ]+@sha256:[0-9a-f]{64}$' || refuse "$1 must name an image by its digest, name@sha256:…"
}

images=compose.yml
if [ -n "${EVIDENCE_BACKEND_IMAGE:-}${EVIDENCE_FRONTEND_IMAGE:-}" ]; then
    by_digest EVIDENCE_BACKEND_IMAGE "${EVIDENCE_BACKEND_IMAGE:-}"
    by_digest EVIDENCE_FRONTEND_IMAGE "${EVIDENCE_FRONTEND_IMAGE:-}"
    images=published.yml
fi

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
    -f "$root/docker/docker-compose.appliance.yml" -f "$root/evidence/$images"
compose() {
    docker compose -p "$project" --env-file "$root/.env" \
        -f "$root/docker/docker-compose.appliance.yml" -f "$root/evidence/$images" "$@"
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

if [ "$images" = published.yml ]; then
    compose up -d --no-build
else
    compose up -d --build
fi
mkdir -p "$out"
if [ "${EVIDENCE_RECORD:-0}" = 1 ]; then
    "$python" "$root/evidence/run.py" --record --base-url "http://localhost:$UI_PORT" --out "$out" -- "$@"
else
    "$python" "$root/evidence/run.py" --base-url "http://localhost:$UI_PORT" --out "$out" -- "$@"
fi
