#!/usr/bin/env python3
"""Build the install kit: what a server needs to run the published images.

The kit is one archive, laid out as this folder is, so a command in
`docs/OPERATOR_GUIDE.md` is the same in both. Three files are made from the
repository's own, and nothing else is changed:

* the compose file, with each ModelBox image named by its digest and nothing to
  build. The web page is published to the server itself only, an HTTPS service
  is added behind the profile `tls`, and the local model server is left out;
* the router file, with one line that keeps ModelBox from trying a local model
  server that is not there;
* `IMAGES` and `SHA256SUMS`.

The same inputs give the same archive, byte for byte.

Usage::

    python scripts/build_kit.py --backend NAME@sha256:… --frontend NAME@sha256:… --out dist
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import re
import sys
import tarfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = "docker/docker-compose.appliance.yml"
ROUTER = "config/model_router.yaml"
BY_DIGEST = re.compile(r"[^@\s]+@sha256:[0-9a-f]{64}")

#: Copied as they are: (in this folder, in the kit).
COPIED = (
    (".env.example", ".env.example"),
    ("kit/Caddyfile", "docker/Caddyfile"),
    ("scripts/init-env.sh", "scripts/init-env.sh"),
    ("scripts/backup.sh", "scripts/backup.sh"),
    ("scripts/restore.sh", "scripts/restore.sh"),
    ("scripts/diagnostics.sh", "scripts/diagnostics.sh"),
    ("scripts/remove_secrets.py", "scripts/remove_secrets.py"),
    ("docs/OPERATOR_GUIDE.md", "docs/OPERATOR_GUIDE.md"),
    ("docs/AVAILABILITY.md", "docs/AVAILABILITY.md"),
    ("docs/SECURITY_FAQ.md", "docs/SECURITY_FAQ.md"),
    ("docs/USER_GUIDE.md", "docs/USER_GUIDE.md"),
    ("docs/OUTSTANDING_ISSUES.md", "docs/OUTSTANDING_ISSUES.md"),
)

HEADER = """\
# ModelBox AI @VERSION@, from the published images. Made by scripts/build_kit.py
# from the repository's docker/docker-compose.appliance.yml, which explains each
# setting. Every image is named by its digest, and nothing is built here.
#
# The web page is published on 127.0.0.1 only. To reach it from other computers,
# turn on HTTPS: docs/OPERATOR_GUIDE.md.

"""

#: The tag names the release; the digest (the multi-arch index, read from
#: registry-1.docker.io on 2027-01-01) is what is pulled. Change both together.
TLS: dict[str, Any] = {
    "image": "caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0",
    "profiles": ["tls"],
    "ports": ["${HTTPS_PORT:-443}:443"],
    "volumes": ["./Caddyfile:/etc/caddy/Caddyfile:ro", "../tls:/certs:ro"],
    "depends_on": ["modelbox-ui"],
    "restart": "unless-stopped",
}

_OLLAMA = '    base_url: "http://ollama-engine:11434"\n'
_NO_LOCAL_MODEL = (
    "    # Never set LOCAL_OLLAMA_KEY. This setup offers no local model, and while\n"
    "    # that variable has no value, ModelBox does not try one.\n"
    '    api_key_env: "LOCAL_OLLAMA_KEY"\n'
)


class CannotBuild(Exception):
    """An input is not what the kit is made from."""


def kit_compose(text: str, version: str, backend: str, frontend: str) -> str:
    """The appliance's compose file, for images that are pulled by digest."""
    spec = yaml.safe_load(text)
    services = spec["services"]
    for name, service in services.items():
        if "build" in service:
            del service["build"]
            service["image"] = frontend if name == "modelbox-ui" else backend
    del services["ollama-engine"], spec["volumes"]["ollama_storage"]
    services["modelbox-ui"]["ports"] = ["127.0.0.1:${UI_PORT:-3000}:3000"]
    services["modelbox-tls"] = TLS
    for name, service in services.items():
        if not BY_DIGEST.fullmatch(service["image"]):
            raise CannotBuild(f"{name} does not name its image by digest: {service['image']}")
    written = yaml.safe_dump(spec, sort_keys=False, width=1000)
    # The kit is for Linux, and holds the one script.
    return HEADER.replace("@VERSION@", version) + written.replace("scripts/init-env.ps1 or ", "")


def kit_router(text: str) -> str:
    """The shipped router file and one setting, with its comment."""
    if text.count(_OLLAMA) != 1 or "LOCAL_OLLAMA_KEY" in text:
        raise CannotBuild(f"{ROUTER} does not hold the local model server where it is expected")
    return text.replace(_OLLAMA, _OLLAMA + _NO_LOCAL_MODEL)


def kit_files(root: Path, version: str, backend: str, frontend: str) -> dict[str, bytes]:
    """Every file of the kit, by its path in it."""
    def read(path: str) -> str:
        return (root / path).read_bytes().decode("utf-8").replace("\r\n", "\n")

    files = {into: read(path) for path, into in COPIED}
    files[COMPOSE] = kit_compose(read(COMPOSE), version, backend, frontend)
    files[ROUTER] = kit_router(read(ROUTER))
    # The folder must exist before Docker mounts it, or Docker makes it as root.
    files["tls/README.txt"] = "Your certificate and key go here: docs/OPERATOR_GUIDE.md, \"Turn on HTTPS\".\n"
    files["README.txt"] = read("kit/README.txt").replace("@VERSION@", version)
    files["IMAGES"] = f"modelbox-backend {backend}\nmodelbox-frontend {frontend}\n"
    kit = {path: text.encode("utf-8") for path, text in files.items()}
    sums = "".join(f"{hashlib.sha256(kit[path]).hexdigest()}  {path}\n" for path in sorted(kit))
    return {**kit, "SHA256SUMS": sums.encode("utf-8")}


def archive(name: str, files: dict[str, bytes]) -> bytes:
    """A .tar.gz that depends on nothing but its contents."""
    tarred = io.BytesIO()
    with tarfile.open(fileobj=tarred, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path in sorted(files):
            entry = tarfile.TarInfo(f"{name}/{path}")
            entry.size, entry.mode = len(files[path]), 0o755 if path.endswith(".sh") else 0o644
            tar.addfile(entry, io.BytesIO(files[path]))
    zipped = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=zipped, mode="wb", mtime=0) as out:
        out.write(tarred.getvalue())
    return zipped.getvalue()


def version_of(root: Path) -> str:
    found = re.search(r'^__version__\s*=\s*"(\d+\.\d+\.\d+)"',
                      (root / "backend/app/__version__.py").read_text(encoding="utf-8"), re.MULTILINE)
    if found is None:
        raise CannotBuild("backend/app/__version__.py names no version")
    return found[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", required=True, help="the backend image, name@sha256:…")
    parser.add_argument("--frontend", required=True, help="the web image, name@sha256:…")
    parser.add_argument("--out", type=Path, required=True, help="the folder to write the archive to")
    args = parser.parse_args(argv)
    try:
        version = version_of(ROOT)
        name = f"modelbox-{version}"
        made = archive(name, kit_files(ROOT, version, args.backend, args.frontend))
    except CannotBuild as exc:
        print(f"build_kit: {exc}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / f"{name}.tar.gz"
    target.write_bytes(made)
    digest = hashlib.sha256(made).hexdigest()
    (args.out / f"{name}.tar.gz.sha256").write_bytes(f"{digest}  {name}.tar.gz\n".encode())
    print(f"{target} {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
