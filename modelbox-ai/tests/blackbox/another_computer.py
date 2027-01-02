"""The appliance over HTTPS, as another computer meets it. Not a test itself.

`test_printed_guide.py` runs this in a container that is outside the appliance's
network and reaches the server by name. It reads what to do as JSON from standard
input, so that no password is an argument, trusts the authority in
`/authority.pem` and no other, and prints what it found as JSON.
"""

from __future__ import annotations

import hashlib
import json
import socket
import ssl
import sys

import httpx


def main() -> None:
    asked = json.load(sys.stdin)
    host, found = asked["host"], {}
    trusting = ssl.create_default_context(cafile="/authority.pem")
    with (socket.create_connection((host, 443), timeout=10) as plain,
          trusting.wrap_socket(plain, server_hostname=host) as secure):
        found["certificate"] = hashlib.sha256(secure.getpeercert(binary_form=True) or b"").hexdigest()
    with httpx.Client(base_url=f"https://{host}", verify=trusting, timeout=120) as client:
        signed_in = client.post("/api/v1/auth/token",
                                data={"username": asked["email"], "password": asked["password"]})
        found["signed in"] = str(signed_in.status_code)
        client.headers["Authorization"] = f"Bearer {signed_in.json().get('access_token', '')}"
        imported = client.post("/api/v1/import/ddl", params={"workspace_id": asked["workspace"]},
                               data={"dialect": "oracle", "title": "Over HTTPS"},
                               files={"file": ("hr.sql", asked["ddl"].encode(), "application/sql")})
        model = imported.json().get("model_id", "")
        read = client.get(f"/api/v1/model/{model}").json()
        found["imported"] = f"{imported.status_code} {len(read.get('entities', []))} tables"
        exported = client.get(f"/api/v1/model/{model}/export", params={"format": "ddl", "dialect": "postgres"})
        found["exported"] = f"{exported.status_code} {'CREATE TABLE' in exported.text}"
    try:
        with socket.create_connection((host, asked["plain_port"]), timeout=10):
            found["plain port"] = "reached"
    except OSError as exc:
        found["plain port"] = type(exc).__name__
    try:
        httpx.get(f"https://{host}", timeout=10)
        found["not trusting the authority"] = "answered"
    except httpx.HTTPError as exc:
        found["not trusting the authority"] = str(exc)
    print(json.dumps(found))


if __name__ == "__main__":
    main()
