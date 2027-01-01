"""Rollback to the previous release: downgrade, then run its published images.

The CI job starts this release's appliance (hardened) and runs this alone.
Three migrations came after it. 0037 adds a column on ``users``, which its downgrade
drops, and the audit action ``PASSWORD_RESET``; 0038 adds the action
``USER_CREATED``, and 0039 ``USER_DEACTIVATED`` and ``USER_REACTIVATED``. Every action stays
admitted with every event. The test gives the database what a person would have
made, and what a rollback must not touch:

* a blocking decision on an imported model, proposed, decided, cited evidence
  for, given a domain owner and signed off under a single-operator exception,
  so all five decision tables hold rows; it is then exported, which writes an
  audit event;
* a request to draft a model, refused because its text holds a row, which
  writes another;
* an account whose password an operator reset, one that an operator created, and
  one deactivated, reactivated and deactivated again, which each write events that
  the previous release does not write;
* a source-to-target mapping with every target column mapped, approved under
  the same exception;
* a finished synthesis job that names its provider and the other it contacted.
  No provider is reachable here, so its row is written by SQL.

It then stops the application, asks this release's own Alembic for the previous
release's migration head, and starts the previous release's images, pulled from
GHCR, against that same database.

What must hold: the previous release starts, serves /health naming its own
version, and reads the decision, the model, the mapping, the job with its
providers and the three audit events, and the password that was set signs in. That nothing is given up is asserted by SQL, so
the release notes state an observed fact: the decisions, their elements, events and evidence, the
recorded exceptions, the mapping with its approval, the mapping decisions
record, the synthesis jobs and the audit events are as they were. The ledgers
still refuse a change after the previous release has started on them, and an
approved mapping still returns to draft when it changes.

The version on /health shows it is the previous release: it is built into the
image, and this release's /health is first seen to give another one.

``test_rollback_control.py`` runs the same check on a downgrade that loses
history, and requires it to fail.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from conftest import (
    ROOT,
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
    wait_for_health,
)

pytestmark = pytest.mark.rollback

PREVIOUS = "1.15.0"
PREVIOUS_HEAD = "0036_prompt_refused_action"
PUBLISHED = str(ROOT / "tests" / "blackbox" / "compose" / "published.yml")
RELEASE = {"MODELBOX_RELEASE": PREVIOUS}

#: The append-only tables of the decision record.
_LEDGERS = ("decision_events", "decision_evidence", "separation_exceptions")
#: Every table whose rows the rollback must leave exactly as they were.
_KEPT_TABLES = ("decisions", "decision_elements", *_LEDGERS, "mapping_documents", "mapping_entries",
                "mapping_entry_sources", "mapping_decisions", "synthesis_jobs")
#: The audit actions that the test causes.
_AUDITED = ("DECISION_OPENED", "DECISION_PROPOSED", "DECISION_RECORDED", "DECISION_CHANGED", "DECISION_SIGNED_OFF",
            "SEPARATION_EXCEPTION_RECORDED", "RECORDS_EXPORTED", "PROMPT_REFUSED", "PASSWORD_RESET",
            "USER_CREATED", "USER_DEACTIVATED", "USER_REACTIVATED")
#: Two of them that the owner reads in the workspace's trail. PASSWORD_RESET,
#: which the previous release never writes, is in the appliance's.
_READ_IN_THE_WORKSPACE = ("RECORDS_EXPORTED", "PROMPT_REFUSED")

#: An account that the previous release has no command to make.
_CREATED = "created-on-the-server@blackbox.test"
_LEFT = "deactivated-on-the-server@blackbox.test"

_JOB = """
INSERT INTO synthesis_jobs (job_id, workspace_id, user_id, status, prompt, paradigm, result_model_id, provider,
                            also_contacted)
VALUES (:'job', :'ws', :'user', 'COMPLETED', 'track employees', '3NF', :'model', 'anthropic_cloud',
        '["openai_cloud"]');
"""


def _exists(table: str) -> bool:
    return sql_ok(f"SELECT to_regclass('public.{table}') IS NOT NULL;") == "t"


def _rows(table: str) -> str:
    """A table's row count and a digest of every row, whole."""
    return sql_ok(f"SELECT count(*) || ' ' || coalesce(md5(string_agg(t::text, '|' ORDER BY t::text)), '') "
                  f"FROM {table} t;")


def _audit_events() -> dict[str, str]:
    """For each audited action, its row count and a digest of every row, whole."""
    return {a: sql_ok("SELECT count(*) || ' ' || coalesce(md5(string_agg(t::text, '|' ORDER BY t::text)), '') "
                      "FROM audit_event t WHERE action = :'a';", variables={"a": a}) for a in _AUDITED}


def _ok(response: httpx.Response, what: str, *codes: int) -> dict:
    assert response.status_code in codes, f"setup: {what} got HTTP {response.status_code}: {response.text[:300]}"
    return response.json() if response.content else {}


def _signed_off_decision(client: httpx.Client, world: World, owner: dict[str, str], model: str) -> str:
    """A blocking decision taken to its sign-off by the workspace's only approver."""
    opened = _ok(client.post(f"/api/v1/workspaces/{world.workspace_a}/decisions", headers=owner,
                             json={"question": "What identifies an employee?", "blocking": True,
                                   "elements": [{"model_id": model, "entity_name": "EMPLOYEES"}]}),
                 "opening a decision", 201)
    path = f"/api/v1/decisions/{opened['decision_id']}"
    proposed = _ok(client.post(f"{path}/proposals", headers=owner, json={"hypothesis": "EMPLOYEE_ID"}),
                   "proposing an answer", 200, 201)
    _ok(client.post(f"{path}/evidence", headers=owner, json={"kind": "note", "ref_text": "The HR export's key"}),
        "citing evidence", 200, 201)
    _ok(client.put(f"{path}/domain-owner", headers=owner, json={"domain_owner": "Human Resources"}),
        "naming the domain owner", 200)
    accepts = next(e["event_id"] for e in proposed["events"] if e["kind"] == "proposed")
    _ok(client.post(f"{path}/decide", headers=owner, json={"accepts": accepts}), "deciding", 200, 201)
    settled = _ok(client.post(f"{path}/sign-off", headers=owner, json={"single_operator_exception": True}),
                  "signing off under the exception", 200, 201)
    assert settled["settled_by"] == "single_operator_exception", f"fixture sanity: {settled['settled_by']}"
    return path


def _mapped(client: httpx.Client, owner: dict[str, str], model: str, *, title: str = "HR to itself") -> str:
    """The model mapped to itself, every column, and not yet approved."""
    made = _ok(client.post(f"/api/v1/model/{model}/mappings", headers=owner,
                           json={"source_model_id": model, "title": title}), "creating a mapping", 201)
    path = f"/api/v1/mappings/{made['document']['document_id']}"
    entities = _ok(client.get(f"/api/v1/model/{model}", headers=owner), "reading the model", 200)["entities"]
    picks = [{"entity": e["entity_name"], "column": c["name"]} for e in entities for c in e["columns"]]
    assert len(picks) == 35, f"fixture sanity: HR has 35 columns, got {len(picks)}"
    for pick in picks:
        _ok(client.post(f"{path}/entries", headers=owner, json={"target": pick, "kind": "mapped", "sources": [pick]}),
            f"mapping {pick['entity']}.{pick['column']}", 201)
    return path


def _approved_mapping(client: httpx.Client, owner: dict[str, str], model: str) -> str:
    """The same mapping, approved under the exception."""
    path = _mapped(client, owner, model)
    approved = _ok(client.post(f"{path}/approve", headers=owner, json={"single_operator_exception": True}),
                   "approving the mapping", 200)
    assert approved["document"]["status"] == "approved", "fixture sanity: the mapping is approved"
    return path


def _status(response: httpx.Response, what: str) -> str:
    check(response.status_code == 200, f"v{PREVIOUS} {what}: HTTP {response.status_code}")
    return response.json()["document"]["status"]


def test_the_previous_release_runs_on_a_downgraded_database(client: httpx.Client, world: World) -> None:
    roll_back(client, world)


def roll_back(client: httpx.Client, world: World, *, downgrade_options: tuple[str, ...] = ()) -> None:
    """The whole check. ``downgrade_options`` go to the `docker compose run` that
    downgrades, and only the negative control passes any."""
    owner = bearer(token(client, world.owner.email, world.owner.password))

    # --- What a person made on this release -------------------------------------
    this_version = wait_for_health().get("version")
    assert this_version and this_version != PREVIOUS, f"fixture sanity: the appliance starts on {this_version}"
    hr = import_fixture(client, world, "oracle/hr.sql", "oracle")["model_id"]
    decision = _signed_off_decision(client, world, owner, hr)
    exported = client.get(f"{decision}/export", headers=owner)
    assert exported.status_code == 200, f"setup: exporting the decision got HTTP {exported.status_code}"
    refused = client.post("/api/v1/jobs/synthesize", headers=owner,
                          json={"workspace_id": world.workspace_a, "content": "INSERT INTO t VALUES (1, 'x');"})
    assert refused.status_code == 422 and "an INSERT statement (line 1)" in refused.text, \
        f"setup: text that holds a row got HTTP {refused.status_code}: {refused.text[:300]}"
    new_password = remember_secret("bb-" + uuid.uuid4().hex)
    reset = compose("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", "reset-password",
                    "--email", world.viewer.email, input_text=new_password + "\n")
    assert reset.returncode == 0, f"setup: reset-password: {reset.stderr[-400:]}"
    mapping = _approved_mapping(client, owner, hr)
    for email in (_CREATED, _LEFT):
        created = compose("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", "create-user", "--email",
                          email, "--role", "MEMBER", "--created-by", "The rollback test", "--workspace",
                          world.workspace_a, input_text=new_password + "\n")
        assert created.returncode == 0, f"setup: create-user: {created.stderr[-400:]}"
    for done in ("deactivated", "reactivated", "deactivated"):
        command = f"{done.removesuffix('d')}-user"
        changed = compose("exec", "-T", "modelbox-backend", "python", "-m", "app.cli", command, "--email", _LEFT,
                          f"--{done}-by", "The rollback test")
        assert changed.returncode == 0, f"setup: {command}: {changed.stderr[-400:]}"
    job = str(uuid.uuid4())
    sql_ok(_JOB, variables={"job": job, "ws": world.workspace_a, "user": world.owner.user_id, "model": hr})

    named = _ok(client.get(f"/api/v1/jobs/{job}", headers=owner), "reading the job", 200)
    assert (named["provider"], named["also_contacted"]) == ("anthropic_cloud", ["openai_cloud"]), \
        "fixture sanity: the job names its providers"
    before = {t: _rows(t) for t in _KEPT_TABLES}
    empty = [t for t, rows in before.items() if rows.startswith("0 ")]
    assert empty == [], f"fixture sanity: these tables hold no row: {empty}"
    audited = _audit_events()
    silent = [a for a, rows in audited.items() if rows.startswith("0 ")]
    assert silent == [], f"fixture sanity: these actions wrote no audit event: {silent}"

    # --- Downgrade with this release's Alembic, the application stopped ---------
    stopped = compose("stop", "modelbox-ui", "modelbox-backend", "modelbox-worker")
    assert stopped.returncode == 0, f"setup: stopping the application: {stopped.stderr[-400:]}"
    down = compose("run", "--rm", "--no-deps", *downgrade_options, "modelbox-migrate",
                   "python", "-m", "alembic", "downgrade", PREVIOUS_HEAD)
    check(down.returncode == 0, f"alembic downgrade {PREVIOUS_HEAD}: {down.stderr[-800:]}")
    at = sql_ok("SELECT version_num FROM alembic_version;")
    check(at == PREVIOUS_HEAD, f"after the downgrade the database is at {at!r}")

    # --- That nothing is given up, read by SQL ---------------------------------
    # Owner, H3 (0032): a rollback loses no decision history.
    gone = [t for t in _KEPT_TABLES if not _exists(t)]
    check(gone == [], f"tables the downgrade dropped, which it keeps: {gone}")
    changed = [t for t, rows in before.items() if _rows(t) != rows]
    check(changed == [], f"tables whose rows the downgrade changed: {changed}")
    now = _audit_events()
    changed = [a for a, rows in audited.items() if now[a] != rows]
    check(changed == [], f"audit actions whose events the downgrade changed: {changed}")

    # --- The previous release's published images, on the same database ---------
    pulled = compose("-f", PUBLISHED, "pull", "modelbox-ui", "modelbox-backend", "modelbox-worker",
                     "modelbox-migrate", extra_env=RELEASE)
    assert pulled.returncode == 0, f"setup: pulling v{PREVIOUS}: {pulled.stderr[-600:]}"
    started = compose("-f", PUBLISHED, "up", "-d", "--no-build", extra_env=RELEASE)
    check(started.returncode == 0, f"v{PREVIOUS} did not start: {started.stderr[-800:]}")
    health = wait_for_health()
    check(health.get("status") == "ok" and health.get("version") == PREVIOUS, f"/health from v{PREVIOUS}: {health}")
    at = sql_ok("SELECT version_num FROM alembic_version;")
    check(at == PREVIOUS_HEAD, f"v{PREVIOUS}'s migrate service left the database at {at!r}")

    owner = bearer(token(client, world.owner.email, world.owner.password))
    read_hr = client.get(f"/api/v1/model/{hr}", headers=owner)
    check(read_hr.status_code == 200, f"v{PREVIOUS} reading the HR model: HTTP {read_hr.status_code}")
    check(len(read_hr.json()["entities"]) == 7, f"v{PREVIOUS} read {len(read_hr.json()['entities'])} HR tables")
    read_job = client.get(f"/api/v1/jobs/{job}", headers=owner)
    check(read_job.status_code == 200, f"v{PREVIOUS} reading the synthesis job: HTTP {read_job.status_code}")
    kept_job = (read_job.json().get("provider"), read_job.json().get("also_contacted"))
    check(kept_job == ("anthropic_cloud", ["openai_cloud"]), f"v{PREVIOUS} reads the job's providers as {kept_job}")
    read_decision = client.get(decision, headers=owner)
    check(read_decision.status_code == 200, f"v{PREVIOUS} reading the decision: HTTP {read_decision.status_code}")
    settled_by = read_decision.json().get("settled_by")
    check(settled_by == "single_operator_exception", f"v{PREVIOUS} reads the decision as settled by {settled_by}")
    signed_in = {name: login(client, world.viewer.email, password).status_code
                 for name, password in (("before", world.viewer.password), ("after", new_password))}
    check(signed_in == {"before": 401, "after": 200}, f"v{PREVIOUS}, signing in with the passwords from before and "
                                                      f"after the reset: {signed_in}")
    # The previous release never writes this action. It must still read it.
    resets = client.get("/api/v1/audit/appliance-events", headers=owner, params={"action": "PASSWORD_RESET"})
    check(resets.status_code == 200, f"v{PREVIOUS} reading the appliance's audit trail: HTTP {resets.status_code}")
    read = [e["resource_id"] for e in resets.json()["events"]]
    check(read == [world.viewer.user_id], f"v{PREVIOUS} reads the PASSWORD_RESET events as {read}")
    check(login(client, _CREATED, new_password).status_code == 200,
          f"v{PREVIOUS} does not sign in the account that was created on the server")
    # That release gives a deactivated account a token, and then refuses every use of it.
    left = login(client, _LEFT, new_password)
    used = client.get("/api/v1/auth/me", headers=bearer(left.json().get("access_token", ""))).status_code
    check(used == 401, f"v{PREVIOUS} lets a deactivated account in: HTTP {used}")
    creations = client.get("/api/v1/audit/events", headers=owner,
                           params={"workspace_id": world.workspace_a, "action": "USER_CREATED"})
    check(creations.status_code == 200, f"v{PREVIOUS} reading the audit trail: HTTP {creations.status_code}")
    read = [e["detail"]["account"] for e in creations.json()["events"]]
    check(sorted(read) == [_CREATED, _LEFT], f"v{PREVIOUS} reads the USER_CREATED events as {read}")
    for action in _READ_IN_THE_WORKSPACE:
        read_audit = client.get("/api/v1/audit/events", headers=owner,
                                params={"workspace_id": world.workspace_a, "action": action})
        check(read_audit.status_code == 200, f"v{PREVIOUS} reading the audit trail: HTTP {read_audit.status_code}")
        read = [(e["action"], e["actor_email"]) for e in read_audit.json()["events"]]
        check(read == [(action, world.owner.email)], f"v{PREVIOUS} reads the {action} events as {read}")

    # The ledgers hold on the previous release too. It knows them as ledgers,
    # so its start-up withholds the privilege from the application role.
    for ledger in _LEDGERS:
        refused = psql(f"DELETE FROM {ledger};", role="app")
        check(refused.returncode != 0 and "permission denied" in refused.stderr,
              f"{ledger} accepted a DELETE on v{PREVIOUS}: {refused.stderr[-300:]}")
    changed = [t for t, rows in before.items() if _rows(t) != rows]
    check(changed == [], f"tables whose rows v{PREVIOUS} changed by starting: {changed}")

    # What the previous release does with a kept approval, as the notes say.
    read = client.get(mapping, headers=owner)
    check(_status(read, "reading the mapping") == "approved", f"v{PREVIOUS} shows the stored approval")
    key = next(r["entry"]["mapping_key"] for r in read.json()["rows"] if r["entry"])
    edited = client.delete(f"{mapping}/entries/{key}", headers=owner)
    check(_status(edited, "removing a mapping entry") == "draft",
          f"v{PREVIOUS} kept an edited mapping approved: the notes say it returns to draft")
