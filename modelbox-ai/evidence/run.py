"""Run the evidence scenario against the appliance ``run_evidence.sh`` started.

Standard library only: urllib for the API, through the one published port, and
``docker compose`` for what an operator does at the console: create the first
owner, add the second person's account, and read the running configuration and
the ledger's row count.

The two people are invented. The first is made by ``create-owner``. ModelBox has
no page that creates an account, because accounts come from an identity
provider, SCIM or ``create-owner``; so the second is written to the database,
and then joins the workspace through the members API as an APPROVER.

No password, token or key is printed or written: every artifact is searched for
each of them at the end, and finding one is a failure.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from scenario import AI_OFF, SERVICES, EvidenceError, Reply, images_page, run_scenario

ROOT = Path(__file__).resolve().parents[1]
PROVIDER_KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "MISTRAL_API_KEY", "INTERNAL_VLLM_KEY")
PEOPLE = {"modeler": "modeler@evidence.example", "approver": "approver@evidence.example"}

_HASH = ("import sys; from app.core.security import hash_password; "
         "print(hash_password(sys.stdin.readline().strip()))")
_ADD_USER = """
INSERT INTO users (user_id, email, hashed_password, is_active, created_at)
VALUES (:'id', :'email', :'hash', true, now());
"""


def multipart(form: dict[str, str], file: Path) -> tuple[bytes, str]:
    """A multipart body holding ``form`` and ``file``, and its content type."""
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
             for name, value in form.items()]
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
            "Content-Type: application/sql\r\n\r\n").encode()
    return b"".join([*parts, head, file.read_bytes(), f"\r\n--{boundary}--\r\n".encode()]), \
        f"multipart/form-data; boundary={boundary}"


def leaked(out: Path, values: set[str]) -> list[str]:
    """The artifacts that hold any of ``values``."""
    found = []
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        text = path.read_text(encoding="utf-8", errors="replace")  # a recording is not text
        if any(value in text for value in values):
            found.append(path.relative_to(out).as_posix())
    return found


#: Each ModelBox service, and the variable that names its published image.
IMAGE_OF = {"modelbox-ui": "EVIDENCE_FRONTEND_IMAGE", "modelbox-backend": "EVIDENCE_BACKEND_IMAGE",
            "modelbox-worker": "EVIDENCE_BACKEND_IMAGE", "modelbox-migrate": "EVIDENCE_BACKEND_IMAGE"}


def asked_images(env: Mapping[str, str]) -> dict[str, str]:
    """Per service, the published image it was told to run. Empty when the appliance was built here."""
    return {service: env[name] for service, name in IMAGE_OF.items() if env.get(name)}


def wrong_images(running: dict[str, list[str]], asked: dict[str, str]) -> list[str]:
    """The services whose container does not run the image asked for. ``running``
    has, per service, each name-and-digest that Docker gives its image."""
    return sorted(service for service, image in asked.items() if image not in running.get(service, []))


class Console:
    """The appliance, over HTTP and through ``docker compose``."""

    def __init__(self, base: str, compose: list[str]) -> None:
        self.base, self.compose = base, compose
        self.workspace_id = ""
        self.tokens: dict[str, str] = {}
        self.passwords: dict[str, str] = {}
        self.secrets: set[str] = set()

    # --- docker compose ------------------------------------------------------
    def _docker(self, *args: str) -> str:
        done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False, timeout=60)
        if done.returncode != 0:
            raise EvidenceError(f"setup: docker {args[0]} exited {done.returncode}: {done.stderr[-400:]}")
        return done.stdout.strip()

    def _compose(self, *args: str, given: str | None = None, env: dict[str, str] | None = None) -> str:
        done = subprocess.run([*self.compose, *args], cwd=ROOT, input=given, capture_output=True, text=True,
                              check=False, env={**os.environ, **(env or {})}, timeout=300)
        if done.returncode != 0:
            # The command's name only: its output could carry what it was given.
            raise EvidenceError(f"setup: docker compose {args[0]} exited {done.returncode}: {done.stderr[-400:]}")
        return done.stdout.strip()

    def _backend(self, *command: str, given: str) -> str:
        return self._compose("exec", "-T", "modelbox-backend", "python", *command, given=given + "\n")

    def _sql(self, script: str, **variables: str) -> str:
        chosen = [arg for name, value in variables.items() for arg in ("-v", f"{name}={value}")]
        return self._compose("exec", "-T", "-e", "PGPASSWORD", "postgres-db", "psql", "-h", "127.0.0.1", "-U",
                             "modelbox", "-d", "modelbox_metadata", "-v", "ON_ERROR_STOP=1", "-qAt", *chosen, "-f",
                             "-", given=script, env={"PGPASSWORD": env_file()["POSTGRES_PASSWORD"]})

    # --- HTTP ------------------------------------------------------------------
    def request(self, method: str, path: str, person: str | None, *, params: dict[str, str] | None = None,
                body: Any = None, form: dict[str, str] | None = None, file: Path | None = None) -> Reply:
        url = self.base + path + (f"?{urllib.parse.urlencode(params)}" if params else "")
        headers = {"Authorization": f"Bearer {self.tokens[person]}"} if person else {}
        data = None
        if file is not None:
            data, headers["Content-Type"] = multipart(form or {}, file)
        elif form is not None:
            data, headers["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        call = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(call, timeout=120) as reply:
                return Reply(reply.status, reply.read().decode("utf-8"))
        except urllib.error.HTTPError as refused:
            return Reply(refused.code, refused.read().decode("utf-8"))

    def wait(self, seconds: int = 240) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if self.request("GET", "/api/health", None).status == 200:
                    return
            except OSError:
                pass  # not listening yet
            time.sleep(3)
        raise EvidenceError(f"setup: the appliance did not answer /api/health in {seconds} seconds")

    # --- the two people ----------------------------------------------------------
    def _password(self) -> str:
        password = secrets.token_hex(24)
        self.secrets.add(password)
        return password

    def _sign_in(self, person: str, password: str) -> None:
        reply = self.request("POST", "/api/v1/auth/token", None,
                             form={"username": PEOPLE[person], "password": password})
        if reply.status != 200:
            raise EvidenceError(f"setup: the {person} could not sign in: HTTP {reply.status}")
        self.tokens[person], self.passwords[person] = reply.json()["access_token"], password
        self.secrets.add(self.tokens[person])

    def make_people(self) -> None:
        password = self._password()
        self._backend("-m", "app.cli", "create-owner", "--email", PEOPLE["modeler"], "--workspace-name",
                      "Merger evidence (invented)", "--password-stdin", given=password)
        self._sign_in("modeler", password)
        (workspace,) = self.request("GET", "/api/v1/workspaces", "modeler").json()
        self.workspace_id = workspace["workspace_id"]

        password = self._password()
        self._sql(_ADD_USER, id=str(uuid.uuid4()), email=PEOPLE["approver"],
                  hash=self._backend("-c", _HASH, given=password))
        joined = self.request("POST", f"/api/v1/workspaces/{self.workspace_id}/members", "modeler",
                              body={"email": PEOPLE["approver"], "role": "APPROVER"})
        if joined.status != 201:
            raise EvidenceError(f"setup: the approver could not join: HTTP {joined.status}")
        self._sign_in("approver", password)

    # --- what the running appliance is -----------------------------------------
    def configuration(self) -> dict[str, dict[str, Any]]:
        read = ("import json, os; "
                f"print(json.dumps({{'controls': {{k: os.environ.get(k) for k in {tuple(AI_OFF)!r}}}, "
                f"'provider_keys_set': [k for k in {PROVIDER_KEYS!r} if os.environ.get(k)]}}))")
        return {service: json.loads(self._compose("exec", "-T", service, "python", "-c", read))
                for service in SERVICES}

    def images(self) -> dict[str, str]:
        """Read from each container, not from what Compose was told."""
        ids = {service: self._docker("inspect", "--format", "{{.Image}}", self._compose("ps", "-a", "-q", service))
               for service in IMAGE_OF}
        digests = {service: json.loads(self._docker("image", "inspect", "--format", "{{json .RepoDigests}}", image))
                   or [] for service, image in ids.items()}
        asked = asked_images(os.environ)
        wrong = wrong_images(digests, asked)
        if wrong:
            raise EvidenceError(f"setup: not running the image asked for: {', '.join(wrong)}")
        return asked or {service: f"built from this checkout, {image}" for service, image in ids.items()}

    def ledger_rows(self) -> int:
        return int(self._sql("SELECT count(*) FROM egress_audit;"))

    # --- the recording ---------------------------------------------------------
    def record(self, out: Path) -> None:
        """The demonstration, driven and filmed by Playwright (``e2e/demo/``), with AI off throughout."""
        (out / "IMAGES.md").write_text(images_page(self.images()), encoding="utf-8", newline="\n")
        for service, found in self.configuration().items():
            if found != {"controls": AI_OFF, "provider_keys_set": []}:
                raise EvidenceError(f"recording: {service} does not have AI switched off")
        filmed = subprocess.run(
            ["npx", "playwright", "test", "--config", "demo.config.ts"], cwd=ROOT / "e2e", check=False,
            env={**os.environ, "E2E_BASE_URL": self.base, "DEMO_OUT": str(out.resolve()),
                 **{f"DEMO_{person.upper()}_EMAIL": email for person, email in PEOPLE.items()},
                 **{f"DEMO_{person.upper()}_PASSWORD": value for person, value in self.passwords.items()}})
        if filmed.returncode != 0:
            raise EvidenceError(f"recording: Playwright exited {filmed.returncode}")
        if self.ledger_rows() != 0:
            raise EvidenceError("recording: the egress ledger is not empty")


def env_file() -> dict[str, str]:
    lines = (ROOT / ".env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the evidence scenario. Use run_evidence.sh.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--record", action="store_true", help="film the demonstration instead")
    parser.add_argument("compose", nargs="+", help="the docker compose command that reaches the appliance")
    args = parser.parse_args()

    console = Console(args.base_url, args.compose)
    console.secrets.update(value for name, value in env_file().items()
                           if value and name in ("JWT_SECRET", "ENCRYPTION_KEY", "POSTGRES_PASSWORD",
                                                 "MODELBOX_APP_DB_PASSWORD"))
    try:
        console.wait()
        console.make_people()
        run = console.record(args.out) if args.record else run_scenario(console, args.out)
        holding = leaked(args.out, console.secrets)
        if holding:
            raise EvidenceError(f"a password, token or key is in {', '.join(holding)}")
    except EvidenceError as failed:
        print(f"EVIDENCE FAILED: {failed}", file=sys.stderr)
        return 1
    if run is None:
        print(f"The recording is in {args.out}.")
        return 0
    for step, what in run.checks:
        print(f"shown  {step}: {what}")
    print(f"{len(run.checks)} checks passed. The pack is in {args.out}; start with EVIDENCE_INDEX.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
