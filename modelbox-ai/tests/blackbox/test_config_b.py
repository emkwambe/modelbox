"""Configuration B: the appliance as installed, checked from outside.

`.env` from init-env, ENVIRONMENT=production (the appliance compose file sets
it), the owner made with `create-owner`. Every check must pass.

The same file runs against the insecure profile (conftest, Amendment 3). A
check marked `weakened_by_insecure` must then fail on its own check. The
others cover weaknesses no configuration can put back, and each names the
in-process negative control that shows it able to fail:

* VIEWER cannot transform: authorisation is code, not configuration.
  `test_route_policy.py` (the fake unguarded route in a nested router) and
  `test_role_authorization.py`.
* API key scoped to its workspace: `test_api_key_scope.py`
  (`test_negative_control_without_the_workspace_scope_a_key_reaches_b`).
* audit events and /health: `test_audit_sink_unpatched.py`
  (`test_negative_control_without_get_sessionmaker_nothing_is_stored`,
  `test_negative_control_without_the_counter_health_stays_ok`).
* the application role cannot rewrite a ledger: `test_ledger_roles_postgres.py`
  (`test_negative_control_an_extra_ledger_grant_fails_the_check`), on Postgres.

The insecure profile's defaulted database password is not observable from
outside: the database publishes no port in either profile. Its refusal in
production is `test_config_secrets.py` (`postgres_password`) and
`test_appliance_configuration.py`
(`test_negative_control_a_defaulted_secret_fails_the_check[POSTGRES_PASSWORD]`).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import socket
import subprocess
import time
import uuid

import bcrypt
import httpx
import pytest
from conftest import (
    DEV_EMAIL,
    DEV_PASSWORD,
    SHIPPED_JWT_SECRET,
    World,
    bearer,
    check,
    compose,
    import_fixture,
    login,
    psql,
    remember_secret,
    sql_ok,
    token,
    weakened_by_insecure,
)

pytestmark = pytest.mark.config_b


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _hs256(payload: dict, secret: str) -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(payload).encode())
    signature = hmac.new(secret.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{_b64(signature)}"


# --- B1: the dev account ----------------------------------------------------------


@weakened_by_insecure("the dev account is seeded in development")
def test_b1_the_dev_account_cannot_sign_in(client: httpx.Client) -> None:
    response = login(client, DEV_EMAIL, DEV_PASSWORD)
    check(response.status_code == 401, f"dev@modelbox.ai signed in: HTTP {response.status_code}")


# --- B2: a token signed with the shipped secret ------------------------------------------


@weakened_by_insecure("JWT_SECRET is the shipped dev-secret-change-me")
def test_b2_a_token_signed_with_the_shipped_secret_is_rejected(
    client: httpx.Client, world: World
) -> None:
    genuine = client.get(
        "/api/v1/auth/me", headers=bearer(token(client, world.owner.email, world.owner.password))
    )
    assert genuine.status_code == 200, "fixture sanity: a real token for the owner works"
    forged = _hs256({"sub": world.owner.user_id, "exp": int(time.time()) + 3600}, SHIPPED_JWT_SECRET)
    response = client.get("/api/v1/auth/me", headers=bearer(forged))
    check(response.status_code == 401, f"a token signed with the shipped secret got HTTP {response.status_code}")


# --- B3: nothing but the UI is published -------------------------------------------------


def _reachable(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


@pytest.mark.parametrize(
    "port",
    [
        pytest.param(4000, id="4000"),
        pytest.param(8000, id="8000-backend", marks=weakened_by_insecure("the backend port is published")),
        pytest.param(11434, id="11434-ollama", marks=weakened_by_insecure("the Ollama port is published")),
        pytest.param(5432, id="5432-postgres"),
        pytest.param(6379, id="6379-redis"),
    ],
)
def test_b3_only_the_ui_port_is_reachable(client: httpx.Client, port: int) -> None:
    assert _reachable(int(client.base_url.port)), "fixture sanity: the UI port answers"
    check(not _reachable(port), f"127.0.0.1:{port} is reachable from the host")


# --- B4: self-registration --------------------------------------------------------------


@weakened_by_insecure("self-registration is open in development")
def test_b4_self_registration_is_refused(client: httpx.Client) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"walk-in-{uuid.uuid4().hex[:8]}@blackbox.test",
            "password": remember_secret("walk-in-" + uuid.uuid4().hex),
        },
    )
    check(response.status_code == 403, f"POST /auth/register got HTTP {response.status_code}")


# --- B5: a VIEWER cannot transform ----------------------------------------------------------


def test_b5_a_viewer_cannot_transform_a_model(client: httpx.Client, world: World) -> None:
    viewer = bearer(token(client, world.viewer.email, world.viewer.password))
    readable = client.get(f"/api/v1/model/{world.model_a}", headers=viewer)
    assert readable.status_code == 200, "fixture sanity: the VIEWER can read the model"
    response = client.post(
        f"/api/v1/model/{world.model_a}/transform-paradigm",
        headers=viewer,
        json={"target_paradigm": "DATA_VAULT"},
    )
    check(response.status_code == 403, f"a VIEWER's transform-paradigm got HTTP {response.status_code}")


# --- B6: an API key stays in its workspace ------------------------------------------------


def test_b6_a_key_minted_in_a_is_refused_in_b(client: httpx.Client, world: World) -> None:
    owner = bearer(token(client, world.owner.email, world.owner.password))
    minted = client.post(
        "/api/v1/auth/api-keys",
        headers=owner,
        json={"name": "blackbox", "workspace_id": world.workspace_a},
    )
    assert minted.status_code == 201, f"setup: minting a key got HTTP {minted.status_code}"
    key = {"X-API-Key": remember_secret(minted.json()["api_key"])}
    assert client.get(f"/api/v1/model/{world.model_a}", headers=key).status_code == 200, (
        "fixture sanity: the key works in its own workspace"
    )
    assert client.get(f"/api/v1/model/{world.model_b}", headers=owner).status_code == 200, (
        "fixture sanity: the key's creator can read workspace B"
    )
    response = client.get(f"/api/v1/model/{world.model_b}", headers=key)
    check(response.status_code == 403, f"a key from workspace A read workspace B: HTTP {response.status_code}")


# --- B7: sign-ins are audited, and the sink is healthy ---------------------------------------


def test_b7_sign_ins_reach_the_owners_export_and_health_is_ok(
    client: httpx.Client, world: World
) -> None:
    failed = login(client, world.owner.email, "not-the-password")
    assert failed.status_code == 401, "setup: a wrong password is refused"
    owner = bearer(token(client, world.owner.email, world.owner.password))
    export = client.get("/api/v1/audit/appliance-export", headers=owner)
    assert export.status_code == 200, f"setup: the appliance export got HTTP {export.status_code}"
    mine = {
        row["action"]
        for row in map(json.loads, export.text.splitlines())
        if row.get("actor_email") == world.owner.email
    }
    check({"AUTH_LOGIN", "AUTH_LOGIN_FAILED"} <= mine, f"the owner's export has {sorted(mine)}")
    health = client.get("/api/health").json()
    check(
        health["status"] == "ok" and health["audit"]["write_failures"] == 0,
        f"/health reports {health['status']!r}, audit {health['audit']}",
    )


# --- B8: the application role cannot rewrite a ledger ----------------------------------------


def test_b8_the_application_role_cannot_update_the_egress_ledger(client: httpx.Client) -> None:
    readable = psql("SELECT count(*) FROM egress_audit;", role="app")
    assert readable.returncode == 0, f"fixture sanity: modelbox_app connects and reads: {readable.stderr[-300:]}"
    rewrite = psql("UPDATE egress_audit SET error = error;", role="app")
    check(
        rewrite.returncode != 0 and "permission denied" in rewrite.stderr,
        f"modelbox_app's UPDATE on egress_audit: exit {rewrite.returncode}, {rewrite.stderr[-200:]!r}",
    )


# --- B9: read your writes ---------------------------------------------------------------

READ_YOUR_WRITES_ROUNDS = 50


def test_b9_a_write_the_appliance_acknowledged_is_visible_to_the_next_request(
    client: httpx.Client, world: World
) -> None:
    """Mint a key, then use it at once, fifty times.

    A success response must describe committed work: a key the appliance has
    just returned works on the very next request. One round can pass by luck
    of timing, which is why there are fifty. Configuration cannot weaken this;
    the in-process control is `test_session_commit_order.py`
    (`test_negative_control_request_scope_responds_before_committing`).
    """
    owner = bearer(token(client, world.owner.email, world.owner.password))
    for round_number in range(1, READ_YOUR_WRITES_ROUNDS + 1):
        minted = client.post(
            "/api/v1/auth/api-keys",
            headers=owner,
            json={"name": f"read-your-writes-{round_number}", "workspace_id": world.workspace_a},
        )
        assert minted.status_code == 201, f"setup: round {round_number} minting got {minted.status_code}"
        key = remember_secret(minted.json()["api_key"])
        status = client.get(f"/api/v1/model/{world.model_a}", headers={"X-API-Key": key}).status_code
        check(
            status == 200,
            f"round {round_number} of {READ_YOUR_WRITES_ROUNDS}: a key the appliance had just "
            f"returned got HTTP {status} on the next request",
        )


# --- B10: genuine exports import with zero reconciliation gaps -------------------------


@pytest.mark.parametrize(
    ("fixture", "dialect"),
    [("oracle/hr.sql", "oracle"), ("tsql/adventureworks.sql", "tsql")],
    ids=["oracle-hr", "adventureworks"],
)
def test_b10_a_genuine_export_imports_with_zero_gaps(
    client: httpx.Client, world: World, fixture: str, dialect: str
) -> None:
    """The file travels over HTTP to the running appliance, which reconciles it.

    Three readings, each from a different place: the import response, the
    stored report as the import page downloads it, and the model's row read
    with SQL. Configuration cannot weaken an import; the in-process controls
    that a dropped statement is a gap are `test_ddl_import_core.py`
    (`test_negative_control_a_statement_the_importer_drops_is_a_gap_by_statement`)
    and `test_ddl_import_api.py` (`test_an_import_with_gaps_is_saved_unreconciled`),
    and the journey's Snowflake path shows an unreconciled import through the UI.
    """
    imported = import_fixture(client, world, fixture, dialect)
    reconciliation = imported["report"]["reconciliation"]
    check(imported["status"] == "reconciled" and reconciliation["gaps"] == [],
          f"{fixture}: status {imported['status']!r}, gaps {reconciliation['gaps'][:3]}")

    owner = bearer(token(client, world.owner.email, world.owner.password))
    stored = client.get(f"/api/v1/model/{imported['model_id']}/import-report",
                        params={"format": "json"}, headers=owner)
    assert stored.status_code == 200, f"setup: the stored report got HTTP {stored.status_code}"
    stored_report = json.loads(stored.text)
    check(stored_report["reconciliation"]["gaps"] == [],
          f"{fixture}: the stored report has gaps {stored_report['reconciliation']['gaps'][:3]}")

    row = sql_ok("SELECT reconciliation_status FROM data_models WHERE model_id = :'model_id';",
                 variables={"model_id": imported["model_id"]})
    check(row == "reconciled", f"{fixture}: the database records {row!r}")


# --- B11: an operator resets a forgotten password ------------------------------------------


def _reset(email: str, password: str) -> subprocess.CompletedProcess[str]:
    """`reset-password` in the backend container, the password on standard input."""
    return compose("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", "reset-password",
                   "--email", email, input_text=password + "\n")


def test_b12_an_operator_creates_an_account_and_the_password_appears_nowhere(
    client: httpx.Client, world: World
) -> None:
    """The world has two workspaces, so the command must be told which.

    Configuration cannot weaken this. The in-process controls are in
    `test_create_user.py`.
    """
    email, password = f"second-{uuid.uuid4().hex[:8]}@blackbox.test", remember_secret("bb-" + uuid.uuid4().hex)
    command = ("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", "create-user", "--email", email,
               "--role", "APPROVER", "--created-by", "Black-box operator")
    unsaid = compose(*command, input_text=password + "\n")
    check(unsaid.returncode == 1 and world.workspace_a in unsaid.stderr and world.workspace_b in unsaid.stderr,
          f"with two workspaces and none named: exit {unsaid.returncode}, {unsaid.stderr[-400:]}")
    check(login(client, email, password).status_code == 401, "a refused command made an account")

    made = compose(*command, "--workspace", world.workspace_a, input_text=password + "\n")
    check(made.returncode == 0, f"create-user: exit {made.returncode}, {made.stderr[-400:]}")
    mine = client.get("/api/v1/workspaces", headers=bearer(token(client, email, password))).json()
    check([w["workspace_id"] for w in mine] == [world.workspace_a], f"the new account's workspaces: {mine}")

    owner = bearer(token(client, world.owner.email, world.owner.password))
    export = client.get("/api/v1/audit/export", headers=owner, params={"workspace_id": world.workspace_a})
    events = [row["detail"] for row in map(json.loads, export.text.splitlines())
              if row["action"] == "USER_CREATED" and row["detail"]["account"] == email]
    check([(e["role"], e["created_by"], e["created_by_checked"]) for e in events]
          == [("APPROVER", "Black-box operator", False)], f"the audit trail's events for it: {events}")

    logs = compose("logs", "--no-color")
    dump = compose("exec", "-T", "postgres-db", "pg_dump", "-U", "modelbox", "-d", "modelbox_metadata", "--data-only")
    places = {"the command's output": made.stdout + made.stderr + unsaid.stdout + unsaid.stderr,
              "the logs": logs.stdout + logs.stderr, "the database": dump.stdout, "the audit export": export.text}
    for place, trace in (("the command's output", email), ("the logs", "/auth/token"), ("the database", email),
                         ("the audit export", email)):
        assert trace in places[place], f"fixture sanity: {place} holds no trace of this test"
    found = [place for place, held in places.items() if password in held]
    check(found == [], f"the password is in {found}")


def test_b11_an_operator_resets_a_password_and_it_appears_nowhere(client: httpx.Client, world: World) -> None:
    """On an account of its own, because it ends the account's sessions.

    Configuration cannot weaken a reset. The in-process controls are in
    `test_password_reset.py`.
    """
    email, user_id = f"forgetful-{uuid.uuid4().hex[:8]}@blackbox.test", str(uuid.uuid4())
    old, new = (remember_secret("bb-" + uuid.uuid4().hex) for _ in range(2))
    sql_ok("INSERT INTO users (user_id, email, hashed_password, is_active, created_at) "
           "VALUES (:'id', :'email', :'hash', true, now());",
           variables={"id": user_id, "email": email, "hash": bcrypt.hashpw(old.encode(), bcrypt.gensalt()).decode()})
    session = bearer(token(client, email, old))
    assert client.get("/api/v1/auth/me", headers=session).status_code == 200, "fixture sanity: the session is open"

    unknown = _reset("nobody@blackbox.test", new)
    check(unknown.returncode == 1 and "No account for nobody@blackbox.test" in unknown.stderr,
          f"resetting an unknown account: exit {unknown.returncode}")
    check(login(client, email, old).status_code == 200, "a refused reset changed a password")

    reset = _reset(email, new)
    check(reset.returncode == 0, f"reset-password: exit {reset.returncode}, {reset.stderr[-400:]}")
    after = {"the old password": login(client, email, old).status_code,
             "the new password": login(client, email, new).status_code,
             "the open session": client.get("/api/v1/auth/me", headers=session).status_code}
    check(after == {"the old password": 401, "the new password": 200, "the open session": 401},
          f"after the reset: {after}")

    owner = bearer(token(client, world.owner.email, world.owner.password))
    export = client.get("/api/v1/audit/appliance-export", headers=owner)
    events = [row for row in map(json.loads, export.text.splitlines())
              if row["action"] == "PASSWORD_RESET" and row["resource_id"] == user_id]
    check(len(events) == 1 and bool(events[0]["occurred_at"]), f"the audit trail holds {len(events)} resets")

    logs = compose("logs", "--no-color")
    dump = compose("exec", "-T", "postgres-db", "pg_dump", "-U", "modelbox", "-d", "modelbox_metadata", "--data-only")
    places = {"the command's output": reset.stdout + reset.stderr, "the logs": logs.stdout + logs.stderr,
              "the database": dump.stdout, "the audit export": export.text}
    # Preconditions: each place was read, and holds what this test did.
    for place, trace in (("the command's output", email), ("the logs", "/auth/token"), ("the database", email),
                         ("the audit export", user_id)):
        assert trace in places[place], f"fixture sanity: {place} holds no trace of this test"
    found = [place for place, held in places.items() if new in held or old in held]
    check(found == [], f"a password is in {found}")
