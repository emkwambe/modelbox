"""Which hosts a download of the appliance's images asks, held to the operator guide's list.

A Docker of its own, in a container, is given no name server and a proxy that
records each host and passes the bytes on. Anything that it reaches, it reaches
through the proxy, so the record is complete. It then pulls the two ModelBox
images of a published release, and the three others that the kit names.

A registry chooses, at each download, which of its hosts sends the files. So one
run need not ask every host on the list, and a pass shows only that this download
asked no other.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import threading
import time
from collections.abc import Iterator

import pytest
from conftest import ROOT, check

pytestmark = pytest.mark.registry

#: `docker:29-dind`, read from registry-1.docker.io on 2027-01-01.
DOCKER = "docker@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c"
NAME = "blackbox-registry-hosts"
#: The release under test, where it is published: Verify Release names it. In CI
#: this version has no images yet, so the newest published release stands in.
PUBLISHED = os.environ.get("MODELBOX_RELEASE") or "1.15.2"


class _Proxy:
    """Answers CONNECT, records the host and port, and passes bytes both ways."""

    def __init__(self) -> None:
        self.asked: set[str] = set()
        self._listening = socket.create_server(("0.0.0.0", 0))
        self.port = self._listening.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                near, _ = self._listening.accept()
            except OSError:
                return
            threading.Thread(target=self._answer, args=(near,), daemon=True).start()

    def _answer(self, near: socket.socket) -> None:
        with near:
            head = b""
            while b"\r\n\r\n" not in head:
                more = near.recv(4096)
                if not more:
                    return
                head += more
            method, target, _ = head.split(b"\r\n", 1)[0].decode().split(" ", 2)
            self.asked.add(target if method == "CONNECT" else f"{method} {target}")
            if method != "CONNECT":
                return
            host, port = target.rsplit(":", 1)
            with socket.create_connection((host, int(port)), timeout=30) as far:
                far.settimeout(None)
                near.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                back = threading.Thread(target=self._pass, args=(far, near), daemon=True)
                back.start()
                self._pass(near, far)
                back.join()

    @staticmethod
    def _pass(source: socket.socket, target: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def close(self) -> None:
        self._listening.close()


def _docker(*args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False, timeout=600)
    assert done.returncode == 0 or not ok, f"docker {' '.join(args[:3])}: {done.stderr[-800:]}"
    return done


@pytest.fixture()
def proxy() -> Iterator[_Proxy]:
    opened = _Proxy()
    address = f"http://proxy.blackbox.test:{opened.port}"
    try:
        _docker("run", "-d", "--name", NAME, "--privileged", "--dns", "127.0.0.1",
                "--add-host", "proxy.blackbox.test:host-gateway", "-e", "DOCKER_TLS_CERTDIR=",
                "-e", f"HTTP_PROXY={address}", "-e", f"HTTPS_PROXY={address}", DOCKER)
        deadline = time.time() + 90
        while _docker("exec", NAME, "docker", "info", ok=False).returncode != 0:
            assert time.time() < deadline, _docker("logs", "--tail", "30", NAME).stderr
            time.sleep(1)
        yield opened
    finally:
        _docker("rm", "-f", "-v", NAME, ok=False)
        opened.close()


def _images() -> list[str]:
    compose = (ROOT / "docker" / "docker-compose.appliance.yml").read_text(encoding="utf-8")
    kit = (ROOT / "scripts" / "build_kit.py").read_text(encoding="utf-8")
    others = re.findall(r"image: ((?:postgres|redis):\S+@sha256:\w+)", compose)
    others += re.findall(r'"image": "(caddy:\S+@sha256:\w+)"', kit)
    assert len(others) == 3, f"fixture sanity: the images that are not ours: {others}"
    return [*(f"ghcr.io/emkwambe/modelbox-{part}:{PUBLISHED}" for part in ("backend", "frontend")), *others]


def _listed() -> set[str]:
    guide = (ROOT / "docs" / "OPERATOR_GUIDE.md").read_text(encoding="utf-8")
    downloads = guide.split("## Hosts to allow", 1)[1].split("To use AI", 1)[0]
    return set(re.findall(r"^\| `([a-z0-9.-]+)` \|", downloads, re.MULTILINE))


def _not_listed(asked: set[str], listed: set[str]) -> list[str]:
    return sorted(asked - listed)


def test_a_download_asks_only_the_hosts_that_the_guide_lists(proxy: _Proxy) -> None:
    for image in _images():
        before = set(proxy.asked)
        # A registry can fail for a moment. Each try is recorded like the first.
        tries = 1
        while _docker("exec", NAME, "docker", "pull", "-q", image, ok=tries == 4).returncode != 0:
            time.sleep(10 * tries)
            tries += 1
        print(f"{image.split('@')[0]}: {sorted(proxy.asked - before)}")
    asked = {target.removesuffix(":443") for target in proxy.asked}
    assert {"ghcr.io", "registry-1.docker.io"} <= asked, f"the record is not complete: {sorted(asked)}"
    listed = _listed()
    print(f"in the guide, and not asked this time: {sorted(listed - asked)}")
    # Negative control: for each host that was asked, a guide without it is refused.
    for host in asked & listed:
        assert host in _not_listed(asked, listed - {host}), f"control: {host} is not missed"
    check(_not_listed(asked, listed) == [], f"asked and not in the guide: {_not_listed(asked, listed)}")
