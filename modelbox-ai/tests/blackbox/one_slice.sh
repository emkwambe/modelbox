#!/bin/sh
# Put every container of a CI machine in one control group, modelbox.slice, so that
# test_printed_guide.py can limit them together and read what they use. The install
# kit's own compose file is then tested unchanged.
#
# It restarts Docker, so it runs before any container is started, and only in CI.
set -eu
[ -n "${CI:-}" ] || { echo "one_slice.sh changes this machine's Docker; it is for CI only" >&2; exit 1; }

file=/etc/docker/daemon.json
held=$(sudo cat "$file" 2>/dev/null || echo '{}')
printf '%s' "$held" |
  jq '. + {"exec-opts": ["native.cgroupdriver=systemd"], "cgroup-parent": "modelbox.slice"}' |
  sudo tee "$file"
sudo systemctl start modelbox.slice
sudo systemctl restart docker
docker info --format '{{.CgroupDriver}} {{.CgroupVersion}}' | grep -x 'systemd 2'
