"""Rollback to the previous release: downgrade, then run its published images.

The CI job starts this release's appliance (hardened) and runs this alone.
The test gives the database what this release adds (migrations 0032 to 0034):

* a blocking decision on an imported model, proposed, decided, cited evidence
  for, given a domain owner (0033's event) and signed off under a
  single-operator exception, so all five decision tables hold rows;
* a source-to-target mapping with every target column mapped, approved under
  the same exception;
* a finished synthesis job that names its provider and the other it contacted.
  No provider is reachable here, so its row is written by SQL.

It then stops the application, downgrades the schema with this release's own
Alembic to the previous release's migration head, and starts the previous
release's images, pulled from GHCR, against that same database.

What must hold: the previous release starts, serves /health naming its own
version, and reads the model, the mapping and the job. What the downgrade gives
up, and what it keeps, is asserted by SQL, so the release notes' lists are
lists of observed facts:

* lost: each synthesis job's ``provider`` and ``also_contacted``;
* kept: the decisions, their elements, events and evidence, the recorded
  exceptions, the mapping with its approval, the mapping decisions record, and
  the audit events of this release's actions. The decision ledgers still refuse
  a change after the previous release has started on them.

It also records one thing the previous release does differently with what is
kept: it has no mapping approval, so it shows the stored ``approved`` status
and does not return it to draft when the mapping changes.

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
    psql,
    sql_ok,
    token,
    wait_for_health,
)

pytestmark = pytest.mark.rollback

PREVIOUS = "1.13.0"
PREVIOUS_HEAD = "0031_suggestions"
PUBLISHED = str(ROOT / "tests" / "blackbox" / "compose" / "published.yml")
RELEASE = {"MODELBOX_RELEASE": PREVIOUS}

#: This release's columns that a downgrade drops, as (table, column).
_DROPPED_COLUMNS = (("synthesis_jobs", "provider"), ("synthesis_jobs", "also_contacted"))
#: The append-only tables this release adds.
_LEDGERS = ("decision_events", "decision_evidence", "separation_exceptions")
#: Every table whose rows the downgrade must leave exactly as they were.
_KEPT_TABLES = ("decisions", "decision_elements", *_LEDGERS, "mapping_documents", "mapping_entries",
                "mapping_entry_sources", "mapping_decisions")
#: This release's audit actions that the test causes.
_AUDITED = ("DECISION_OPENED", "DECISION_PROPOSED", "DECISION_RECORDED", "DECISION_CHANGED", "DECISION_SIGNED_OFF",
            "SEPARATION_EXCEPTION_RECORDED")

_JOB = """
INSERT INTO synthesis_jobs (job_id, workspace_id, user_id, status, prompt, paradigm, result_model_id, provider,
                            also_contacted)
VALUES (:'job', :'ws', :'user', 'COMPLETED', 'track employees', '3NF', :'model', 'anthropic_cloud',
        '["openai_cloud"]');
"""


def _exists(table: str) -> bool:
    return sql_ok(f"SELECT to_regclass('public.{table}') IS NOT NULL;") == "t"


def _has_column(table: str, column: str) -> bool:
    return sql_ok("SELECT count(*) FROM information_schema.columns WHERE table_name = :'t' AND column_name = :'c';",
                  variables={"t": table, "c": column}) == "1"


def _rows(table: str) -> str:
    """A table's row count and a digest of every row, whole."""
    return sql_ok(f"SELECT count(*) || ' ' || coalesce(md5(string_agg(t::text, '|' ORDER BY t::text)), '') "
                  f"FROM {table} t;")


def _audit_counts() -> dict[str, int]:
    return {a: int(sql_ok("SELECT count(*) FROM audit_event WHERE action = :'a';", variables={"a": a}))
            for a in _AUDITED}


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


def _approved_mapping(client: httpx.Client, owner: dict[str, str], model: str) -> str:
    """The model mapped to itself, every column, and approved under the exception."""
    made = _ok(client.post(f"/api/v1/model/{model}/mappings", headers=owner,
                           json={"source_model_id": model, "title": "HR to itself"}), "creating a mapping", 201)
    path = f"/api/v1/mappings/{made['document']['document_id']}"
    entities = _ok(client.get(f"/api/v1/model/{model}", headers=owner), "reading the model", 200)["entities"]
    picks = [{"entity": e["entity_name"], "column": c["name"]} for e in entities for c in e["columns"]]
    assert len(picks) == 35, f"fixture sanity: HR has 35 columns, got {len(picks)}"
    for pick in picks:
        _ok(client.post(f"{path}/entries", headers=owner, json={"target": pick, "kind": "mapped", "sources": [pick]}),
            f"mapping {pick['entity']}.{pick['column']}", 201)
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

    # --- What this release adds -------------------------------------------------
    hr = import_fixture(client, world, "oracle/hr.sql", "oracle")["model_id"]
    decision = _signed_off_decision(client, world, owner, hr)
    mapping = _approved_mapping(client, owner, hr)
    job = str(uuid.uuid4())
    sql_ok(_JOB, variables={"job": job, "ws": world.workspace_a, "user": world.owner.user_id, "model": hr})

    assert all(_has_column(t, c) for t, c in _DROPPED_COLUMNS), "fixture sanity: this release's columns exist"
    named = _ok(client.get(f"/api/v1/jobs/{job}", headers=owner), "reading the job", 200)
    assert (named["provider"], named["also_contacted"]) == ("anthropic_cloud", ["openai_cloud"]), \
        "fixture sanity: the job names its providers"
    before = {t: _rows(t) for t in _KEPT_TABLES}
    empty = [t for t, rows in before.items() if rows.startswith("0 ")]
    assert empty == [], f"fixture sanity: these tables hold no row: {empty}"
    audited = _audit_counts()
    assert all(audited.values()), f"fixture sanity: each action was audited: {audited}"

    # --- Downgrade with this release's Alembic, the application stopped ---------
    stopped = compose("stop", "modelbox-ui", "modelbox-backend", "modelbox-worker")
    assert stopped.returncode == 0, f"setup: stopping the application: {stopped.stderr[-400:]}"
    down = compose("run", "--rm", "--no-deps", *downgrade_options, "modelbox-migrate",
                   "python", "-m", "alembic", "downgrade", PREVIOUS_HEAD)
    check(down.returncode == 0, f"alembic downgrade {PREVIOUS_HEAD}: {down.stderr[-800:]}")
    at = sql_ok("SELECT version_num FROM alembic_version;")
    check(at == PREVIOUS_HEAD, f"after the downgrade the database is at {at!r}")

    # --- What the downgrade gives up, and keeps, read by SQL -------------------
    columns = [f"{t}.{c}" for t, c in _DROPPED_COLUMNS if _has_column(t, c)]
    check(columns == [], f"columns still present after the downgrade: {columns}")
    # Owner, H3 (0032): a rollback loses no decision history.
    gone = [t for t in _KEPT_TABLES if not _exists(t)]
    check(gone == [], f"tables the downgrade dropped, which it keeps: {gone}")
    changed = [t for t, rows in before.items() if _rows(t) != rows]
    check(changed == [], f"tables whose rows the downgrade changed: {changed}")
    check(_audit_counts() == audited, f"audit events of this release's actions: {audited} before, {_audit_counts()}")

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
    check("provider" not in read_job.json(), f"v{PREVIOUS} names a provider: this is not the previous release")
    # The previous release has no decisions: the rows are kept, and not served.
    check(client.get(decision, headers=owner).status_code == 404, f"v{PREVIOUS} serves decisions")

    # The ledgers hold on the previous release too. Its start-up grants the
    # application role every table it does not know as a ledger, so what
    # refuses here is the trigger, which the message shows.
    for ledger in _LEDGERS:
        refused = psql(f"DELETE FROM {ledger};", role="app")
        check(refused.returncode != 0 and "append-only" in refused.stderr,
              f"{ledger} accepted a DELETE on v{PREVIOUS}: {refused.stderr[-300:]}")
    changed = [t for t, rows in before.items() if _rows(t) != rows]
    check(changed == [], f"tables whose rows v{PREVIOUS} changed by starting: {changed}")

    # What the previous release does with a kept approval, as the notes say.
    read = client.get(mapping, headers=owner)
    check(_status(read, "reading the mapping") == "approved", f"v{PREVIOUS} shows the stored approval")
    key = next(r["entry"]["mapping_key"] for r in read.json()["rows"] if r["entry"])
    edited = client.delete(f"{mapping}/entries/{key}", headers=owner)
    check(_status(edited, "removing a mapping entry") == "approved",
          f"v{PREVIOUS} returned an edited mapping to draft: the notes say it does not")
