"""Migrations 0015 → head against a populated database, and ORM-vs-migration drift.

Sprint 7 Step 3.3. Requires Docker; skips without it unless
MODELBOX_MIGRATION_STRICT=1, where it fails instead (CI runs it strict).

**Populated upgrade.** Data is written at the revision where its tables looked
the way they did, then the database is upgraded to head and read back with raw
SQL, never through the ORM (register standard 1):

* at 0015, real models (the gold graphs), written by the v1.11.1 release's
  own code from a worktree at its tag, and egress-ledger rows;
* at 0019, audit rows with and without a workspace (no ``scope`` column yet),
  a user, and an API key (no ``role_cap`` column yet);
* at 0024, a model in the shape keys had before 0025 (column flags and
  relationship column ids), covering every case 0025 converts or lists;
* at 0025, a model with every PII shape 0026 maps across (typed, untyped, a
  type without its flag, not PII), and every column's PII value, read by raw
  SQL, to compare with after;
* then head, confirmed by reading ``alembic_version`` back (`_upgrade_to`).

0026 is also taken down to 0025 and up again on a database of its own.

0032 (the decision ledger): a populated downgrade keeps all five tables and a
re-upgrade adopts them, rows unchanged; a table of another shape is refused
before anything is created; and every CHECK refuses its case and admits it
once dropped (each one's negative control).

0033 (the domain_owner_changed event): the kind is refused at 0032 and
accepted after the upgrade; a downgrade with a row of the new kind keeps it and
the wider CHECK, which still refuses an unknown kind; a re-upgrade leaves every
row as it was.

0034 (the providers on a synthesis job): its two columns are absent at 0033, and
nullable with no backfill after the upgrade; a downgrade drops them and nothing
else; upgrading again brings them back empty. In the populated upgrade, jobs
written at 0019 are at head as they were, naming no provider.

0035 and 0036 (the RECORDS_EXPORTED and PROMPT_REFUSED audit actions): each is
refused at the migration before its own and accepted after the upgrade; a
downgrade with such an event keeps it and the wider CHECK, which still refuses
an unknown action; a re-upgrade changes no audit row.

0037 (resetting a password): its audit action, PASSWORD_RESET, is held to the
same. Its column, ``users.session_version``, is absent at 0036 and 0 for every
account after the upgrade; a downgrade drops it and leaves the rest of each
account as it was; upgrading again brings it back at 0.

0038 (an account made on the server) and 0039 (one closed, and opened again): their
audit actions, USER_CREATED, USER_DEACTIVATED and USER_REACTIVATED, are held to the same.

After it: every model and ledger row is still there, ``scope`` was backfilled
from ``workspace_id``, the key was backfilled to ``VIEWER``, no existing user
became the appliance owner, and both ledgers refuse rewrites.

**0021's precondition.** A database holding a removed audit action refuses the
upgrade with a message, and leaves the row alone.

**Drift.** Alembic's autogenerate comparison between the ORM and the migrated
Postgres schema must be empty. It runs on Postgres, not SQLite, because the
SQLite tests build their schema from the ORM and cannot disagree with it.

Negative controls: with 0021's removed-action list replaced in-process by one
naming no real action, the precondition lets the row through; a table added to the database outside the
ORM makes the drift check fail.
"""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.metadata_store import Base
from tests._docker_postgres import (
    POSTGRES_IMAGE,
    assert_reachable_from_host,
    published_port,
    wait_for_queries,
)
from tests.test_migration_0013_populated import (
    BACKEND,
    DOCKER,
    _alembic,
    _need_docker,
    _run_helper,
    _upgrade_to,
    release_checkout,
)

MIGRATION_0021 = BACKEND / "alembic" / "versions" / "0021_audit_scope_and_owner.py"


@pytest.fixture(scope="module")
def release_worktree(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The models written at 0015 come from the code that shipped with that schema."""
    yield from release_checkout(tmp_path_factory)


def _load_0021() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0021", MIGRATION_0021)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    """A disposable Postgres; yields a DSN template with a `{db}` placeholder."""
    _need_docker()
    name = f"modelbox-head-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [DOCKER, "run", "-d", "--name", name,
         "-e", "POSTGRES_PASSWORD=verify", "-e", "POSTGRES_USER=verify",
         "-e", "POSTGRES_DB=verify", "-p", "0:5432", POSTGRES_IMAGE],
        check=True, capture_output=True, text=True,
    )
    try:
        port = published_port(name)
        for _ in range(60):
            ready = subprocess.run(
                [DOCKER, "exec", name, "pg_isready", "-U", "verify", "-d", "verify"],
                capture_output=True, text=True, check=False,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("postgres container never became ready")
        assert_reachable_from_host(port)
        wait_for_queries(port)
        yield f"postgresql+asyncpg://verify:verify@localhost:{port}/{{db}}"
    finally:
        subprocess.run([DOCKER, "rm", "-f", name], capture_output=True, check=False)


async def _fetch(dsn: str, query: str, **params: object) -> list[dict]:
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(sa.text(query), params)
            return [dict(row) for row in result.mappings().all()]
    finally:
        await engine.dispose()


async def _execute(dsn: str, query: str, **params: object) -> None:
    engine = create_async_engine(dsn)
    try:
        async with engine.begin() as conn:
            await conn.execute(sa.text(query), params)
    finally:
        await engine.dispose()


async def _create_database(admin_dsn: str, name: str) -> None:
    # CREATE DATABASE cannot run inside a transaction block.
    engine = create_async_engine(admin_dsn, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(sa.text(f"CREATE DATABASE {name}"))
    finally:
        await engine.dispose()


def _database(server: str, name: str) -> str:
    """A fresh database on the shared server. Synchronous: each call makes and
    disposes its own engine, so no event loop is shared across fixtures."""
    asyncio.run(_create_database(server.format(db="verify"), name))
    return server.format(db=name)


# --- The populated upgrade ----------------------------------------------------


@pytest.fixture(scope="module")
def upgraded(server: str, release_worktree: Path) -> dict:
    dsn = _database(server, "populated")
    seeded: dict = {"release_worktree": release_worktree}
    asyncio.run(_populate_and_upgrade(dsn, seeded))
    # The gold models, plus the one written in the pre-0025 shape at 0024 and
    # the PII shapes written at 0025.
    return {"dsn": dsn, "models": len(seeded["models"]) + 2, "legacy_model": seeded["legacy_model"],
            "pii_model": seeded["pii_model"], "pii_before": seeded["pii_before"],
            "jobs_before": seeded["jobs_before"]}


async def _populate_and_upgrade(dsn: str, seeded: dict) -> None:
    _upgrade_to(BACKEND, dsn, "0015_add_egress_audit")
    seeded.update(_run_helper(seeded["release_worktree"], dsn, "seed-and-export"))
    assert seeded["models"], "fixture sanity: nothing was seeded"
    for i in range(3):
        await _execute(
            dsn,
            "INSERT INTO egress_audit (egress_id, attempt_id, event, task, provider, "
            "egress_class, prompt_sha256, prompt_chars) VALUES "
            "(:e, :a, 'ATTEMPT', 'synthesis', 'anthropic', 'cloud', :sha, 10)",
            e=uuid.uuid4(), a=uuid.uuid4(), sha=f"{i:064d}",
        )

    _upgrade_to(BACKEND, dsn, "0019_scim_audit_actions")
    workspace_id = (await _fetch(dsn, "SELECT workspace_id FROM workspaces LIMIT 1"))[0]["workspace_id"]
    user_id = uuid.uuid4()
    await _execute(
        dsn,
        "INSERT INTO users (user_id, email, hashed_password) VALUES (:u, 'old@example.com', 'x')",
        u=user_id,
    )
    await _execute(
        dsn,
        "INSERT INTO api_keys (api_key_id, workspace_id, user_id, name, key_prefix, key_hash) "
        "VALUES (:k, :w, :u, 'ci', 'mb_old', :h)",
        k=uuid.uuid4(), w=workspace_id, u=user_id, h="f" * 64,
    )
    await _execute(
        dsn,
        "INSERT INTO audit_event (audit_id, action, outcome, workspace_id) VALUES "
        "(:a1, 'MODEL_UPDATED', 'SUCCESS', :w), (:a2, 'AUTH_LOGIN', 'SUCCESS', NULL)",
        a1=uuid.uuid4(), a2=uuid.uuid4(), w=workspace_id,
    )
    await _seed_synthesis_jobs(dsn, workspace_id, user_id)
    seeded["jobs_before"] = await _job_rows(dsn)

    _upgrade_to(BACKEND, dsn, "0024_column_source_type")
    seeded["legacy_model"] = await _seed_legacy_keys(dsn, workspace_id)

    _upgrade_to(BACKEND, dsn, "0025_keys_and_constraints")
    seeded["pii_model"] = await _seed_pii(dsn, workspace_id)
    # Every column's PII value as it stood before 0026, by raw SQL.
    seeded["pii_before"] = {
        str(r["column_id"]): (r["is_pii"], r["pii_type"])
        for r in await _fetch(dsn, "SELECT column_id, is_pii, pii_type FROM entity_columns")}

    _upgrade_to(BACKEND, dsn, "head")


async def _seed_synthesis_jobs(dsn: str, workspace_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """A completed job linked to a model, and a failed one, as they were before 0034."""
    model_id = uuid.uuid4()
    linked = (await _fetch(dsn, "SELECT model_id FROM data_models WHERE workspace_id = :w LIMIT 1", w=workspace_id))
    if linked:
        model_id = linked[0]["model_id"]
    else:
        await _execute(dsn, "INSERT INTO data_models (model_id, workspace_id, title) VALUES (:m, :w, 'T')",
                       m=model_id, w=workspace_id)
    for status, result, error in (("COMPLETED", model_id, None), ("FAILED", None, "It failed.")):
        await _execute(
            dsn,
            "INSERT INTO synthesis_jobs (job_id, workspace_id, user_id, status, prompt, paradigm, result_model_id, "
            "error_message) VALUES (:j, :w, :u, :s, 'track orders', '3NF', :m, :e)",
            j=uuid.uuid4(), w=workspace_id, u=user_id, s=status, m=result, e=error)


async def _job_rows(dsn: str) -> list[dict]:
    """Every synthesis job, whole, in a stable order."""
    return await _fetch(dsn, "SELECT * FROM synthesis_jobs ORDER BY job_id")


async def _seed_pii(dsn: str, workspace_id: uuid.UUID) -> uuid.UUID:
    """A model at 0025 with every PII shape 0026 maps: a typed PII column, an
    untyped one, a type left without its flag, and a column that is not PII."""
    model_id, entity_id = uuid.uuid4(), uuid.uuid4()
    await _execute(dsn, "INSERT INTO data_models (model_id, workspace_id, title, target_dialect) "
                        "VALUES (:m, :w, 'pii shapes', 'postgres')", m=model_id, w=workspace_id)
    await _execute(dsn, "INSERT INTO model_entities (entity_id, model_id, entity_name, entity_type) "
                        "VALUES (:e, :m, 'person', 'TABLE')", e=entity_id, m=model_id)
    for position, (name, is_pii, pii_type) in enumerate([
        ("email", True, "EMAIL"), ("nickname", True, None), ("phone", False, "PHONE"), ("age", False, None),
    ]):
        await _execute(dsn, "INSERT INTO entity_columns (column_id, entity_id, column_name, data_type, is_pii, "
                            "pii_type, ordinal_position, stable_id) VALUES (:c, :e, :n, 'TEXT', :p, :t, :o, :s)",
                       c=uuid.uuid4(), e=entity_id, n=name, p=is_pii, t=pii_type, o=position, s=position + 1)
    return model_id


async def _seed_legacy_keys(dsn: str, workspace_id: uuid.UUID) -> uuid.UUID:
    """A model in the shape keys had before 0025: column flags and column ids.

    Every case 0025 converts, and every case it can only list:
    customer  id PK; email UNIQUE with a CHECK             -> exact
    invoice   customer_id: a relationship with no columns   -> kept unresolved, listed
    note      customer_ref: reference_target, no relationship -> becomes a relationship, listed
              ghost_ref: reference_target to a missing entity -> listed
              loose_fk: is_foreign_key, no target at all      -> listed
    shipment  half_id: a relationship with only its from column -> kept with that column, listed
              wrong_ref: reference_target contradicting its relationship -> relationship kept, listed
    """
    model_id = uuid.uuid4()
    await _execute(dsn, "INSERT INTO data_models (model_id, workspace_id, title, target_dialect) "
                        "VALUES (:m, :w, 'legacy keys', 'postgres')", m=model_id, w=workspace_id)
    entities = {name: uuid.uuid4() for name in ("customer", "invoice", "note", "shipment")}
    for name, entity_id in entities.items():
        # shipment as a provider that omitted entity_type left it before this step.
        stored = "EntityType.TABLE" if name == "shipment" else "TABLE"
        await _execute(dsn, "INSERT INTO model_entities (entity_id, model_id, entity_name, entity_type) "
                            "VALUES (:e, :m, :n, :t)", e=entity_id, m=model_id, n=name, t=stored)
    columns: dict[tuple[str, str], uuid.UUID] = {}
    spec = [  # (entity, column, is_pk, is_fk, is_unique, check, reference)
        ("customer", "id", True, False, False, None, None),
        ("customer", "email", False, False, True, "email LIKE '%@%'", None),
        ("invoice", "id", True, False, False, None, None),
        ("invoice", "customer_id", False, True, False, None, None),
        ("note", "id", True, False, False, None, None),
        ("note", "customer_ref", False, True, False, None, "customer.id"),
        ("note", "ghost_ref", False, True, False, None, "ghost.id"),
        ("note", "loose_fk", False, True, False, None, None),
        ("shipment", "id", True, False, False, None, None),
        ("shipment", "half_id", False, True, False, None, None),
        ("shipment", "wrong_ref", False, True, False, None, "invoice.id"),
    ]
    for position, (entity, column, pk, fk, unique, check, reference) in enumerate(spec):
        column_id = columns[(entity, column)] = uuid.uuid4()
        await _execute(
            dsn,
            "INSERT INTO entity_columns (column_id, entity_id, column_name, data_type, is_primary_key, "
            "is_foreign_key, is_unique, check_expression, reference_target, is_nullable, ordinal_position, "
            "stable_id) VALUES (:c, :e, :n, 'INTEGER', :pk, :fk, :u, :ck, :ref, :nullable, :pos, :sid)",
            c=column_id, e=entities[entity], n=column, pk=pk, fk=fk, u=unique, ck=check, ref=reference,
            nullable=not pk, pos=position, sid=position + 1)
    relationships = [  # (from entity, from column, to entity, to column)
        ("invoice", None, "customer", None),
        ("shipment", "half_id", "invoice", None),
        ("shipment", "wrong_ref", "customer", "id"),
    ]
    for from_entity, from_column, to_entity, to_column in relationships:
        await _execute(
            dsn,
            "INSERT INTO entity_relationships (relationship_id, model_id, from_entity_id, from_column_id, "
            "to_entity_id, to_column_id, cardinality) VALUES (:r, :m, :fe, :fc, :te, :tc, 'N:1')",
            r=uuid.uuid4(), m=model_id, fe=entities[from_entity],
            fc=columns.get((from_entity, from_column or "")), te=entities[to_entity],
            tc=columns.get((to_entity, to_column or "")))
    return model_id


async def test_0025_converts_flags_into_constraints_exactly(upgraded) -> None:
    rows = await _fetch(
        upgraded["dsn"],
        "SELECT e.entity_name, k.kind, k.expression, "
        "  (SELECT string_agg(column_name, ',' ORDER BY position) FROM entity_constraint_columns "
        "   WHERE constraint_id = k.constraint_id) AS columns "
        "FROM entity_constraints k JOIN model_entities e ON e.entity_id = k.entity_id "
        "WHERE e.model_id = :m ORDER BY e.entity_name, k.position",
        m=upgraded["legacy_model"])
    assert [(r["entity_name"], r["kind"], r["expression"], r["columns"]) for r in rows] == [
        ("customer", "PRIMARY KEY", None, "id"),
        ("customer", "UNIQUE", None, "email"),
        ("customer", "CHECK", "email LIKE '%@%'", "email"),
        ("invoice", "PRIMARY KEY", None, "id"),
        ("note", "PRIMARY KEY", None, "id"),
        ("shipment", "PRIMARY KEY", None, "id"),
    ]


async def test_0025_keeps_every_relationship_and_lists_what_it_could_not_convert(upgraded) -> None:
    dsn, model = upgraded["dsn"], upgraded["legacy_model"]
    relationships = await _fetch(
        dsn,
        "SELECT f.entity_name AS from_entity, t.entity_name AS to_entity, "
        "  (SELECT string_agg(coalesce(from_column_name, '?') || '>' || coalesce(to_column_name, '?'), ',' "
        "   ORDER BY position) FROM relationship_columns WHERE relationship_id = r.relationship_id) AS pairs "
        "FROM entity_relationships r JOIN model_entities f ON f.entity_id = r.from_entity_id "
        "JOIN model_entities t ON t.entity_id = r.to_entity_id WHERE r.model_id = :m "
        "ORDER BY f.entity_name, t.entity_name", m=model)
    assert [(r["from_entity"], r["to_entity"], r["pairs"]) for r in relationships] == [
        ("invoice", "customer", None),              # kept, unresolved
        ("note", "customer", "customer_ref>id"),    # a reference that became a relationship
        ("shipment", "customer", "wrong_ref>id"),   # the relationship wins over its reference
        ("shipment", "invoice", "half_id>?"),       # kept with the one column it had
    ]
    findings = await _fetch(
        dsn, "SELECT kind, entity_name, revision FROM model_conversion_findings WHERE model_id = :m "
             "ORDER BY kind, entity_name", m=model)
    assert [(f["kind"], f["entity_name"]) for f in findings] == [
        ("enum_name_repaired", "shipment"),
        # invoice.customer_id was flagged, but its relationship names no column.
        ("foreign_key_without_target", "invoice"),
        ("foreign_key_without_target", "note"),
        ("partly_resolved_relationship", "shipment"),
        ("reference_became_relationship", "note"),
        ("reference_contradicts_relationship", "shipment"),
        ("reference_target_missing", "note"),
        ("unresolved_relationship", "invoice"),
    ]
    assert {f["revision"] for f in findings} == {"0025_keys_and_constraints"}
    types = await _fetch(dsn, "SELECT DISTINCT entity_type FROM model_entities WHERE model_id = :m", m=model)
    assert types == [{"entity_type": "TABLE"}]


async def test_0025_converts_the_seeded_gold_models_with_nothing_to_list(upgraded) -> None:
    """The models v1.11.1 wrote convert with nothing listed: no finding, and
    every relationship has a complete column pair. (Key order and whole-graph
    equality across a release boundary are test_migration_0013_populated's.)"""
    dsn = upgraded["dsn"]
    findings = await _fetch(dsn, "SELECT count(*) AS n FROM model_conversion_findings WHERE model_id <> :m",
                            m=upgraded["legacy_model"])
    assert findings[0]["n"] == 0
    unpaired = await _fetch(
        dsn, "SELECT count(*) AS n FROM entity_relationships r WHERE r.model_id <> :m AND NOT EXISTS "
             "(SELECT 1 FROM relationship_columns p WHERE p.relationship_id = r.relationship_id "
             " AND p.from_column_name IS NOT NULL AND p.to_column_name IS NOT NULL)",
        m=upgraded["legacy_model"])
    assert unpaired[0]["n"] == 0
    keys = await _fetch(
        dsn, "SELECT count(*) AS n FROM entity_constraints k JOIN model_entities e ON e.entity_id = k.entity_id "
             "WHERE k.kind = 'PRIMARY KEY' AND e.model_id <> :m", m=upgraded["legacy_model"])
    assert keys[0]["n"] > 0, "fixture sanity: the seeded models have primary keys"


async def test_the_database_reached_head(upgraded) -> None:
    rows = await _fetch(upgraded["dsn"], "SELECT version_num FROM alembic_version")
    assert rows == [{"version_num": "0039_user_deactivated_actions"}]


async def test_0034_keeps_every_earlier_job_and_names_no_provider(upgraded) -> None:
    """No backfill: a job that ran before 0034 is as it was, with both columns NULL."""
    before = upgraded["jobs_before"]
    assert {j["status"] for j in before} == {"COMPLETED", "FAILED"}, "fixture sanity: both kinds were seeded"
    assert not any(_NO_PROVIDERS.keys() & j.keys() for j in before), "fixture sanity: neither column existed yet"
    assert await _job_rows(upgraded["dsn"]) == [{**j, **_NO_PROVIDERS} for j in before]


async def test_0032_records_no_decision_by_itself(upgraded) -> None:
    """0032 creates the ledger and writes no row: a decision is a person's act."""
    for table in _DECISION_TABLES:
        assert await _fetch(upgraded["dsn"], f"SELECT count(*) AS n FROM {table}") == [{"n": 0}], table


# --- 0032: the decision ledger ----------------------------------------------------

_DECISION_TABLES = ("decisions", "decision_elements", "decision_events", "decision_evidence",
                    "separation_exceptions")
_DECISION_LEDGERS = ("decision_events", "decision_evidence", "separation_exceptions")


async def _seed_decisions(dsn: str) -> dict[str, uuid.UUID]:
    """One decided, signed-off decision with an element, evidence and a
    single-operator exception, written by raw SQL as the store would write it."""
    ids = {k: uuid.uuid4() for k in ("ws", "model", "user", "decision", "proposed", "decided", "signed",
                                     "evidence", "exception")}
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=ids["ws"])
    await _execute(dsn, "INSERT INTO users (user_id, email, hashed_password) VALUES (:u, 'm@example.com', 'x')",
                   u=ids["user"])
    await _execute(dsn, "INSERT INTO data_models (model_id, workspace_id, title) VALUES (:m, :w, 'T')",
                   m=ids["model"], w=ids["ws"])
    event = ("INSERT INTO decision_events (event_id, workspace_id, decision_id, kind, refers_to_event_id, actor_kind, "
             "actor_user_id, actor_email, recorder_user_id, recorder_email, credential, channel, attestation_status, "
             "payload) VALUES (:e, :w, :d, :k, :r, 'person', :u, 'm@example.com', :u, 'm@example.com', 'bearer', "
             "'portal', :a, CAST(:p AS JSON))")
    await _execute(dsn, event, e=ids["proposed"], w=ids["ws"], d=ids["decision"], k="proposed", r=None, u=ids["user"],
                   a=None, p='{"hypothesis": "one row per order line", "seq": 1}')
    await _execute(dsn, event, e=ids["decided"], w=ids["ws"], d=ids["decision"], k="decided", r=ids["proposed"],
                   u=ids["user"], a="attested", p='{"hypothesis": "one row per order line", "seq": 2}')
    await _execute(dsn, event, e=ids["signed"], w=ids["ws"], d=ids["decision"], k="signed_off", r=ids["decided"],
                   u=ids["user"], a=None, p='{"single_operator_exception": true, "seq": 3}')
    await _execute(dsn, "INSERT INTO decisions (decision_id, workspace_id, question, status, blocking, hypothesis, "
                        "decided_event_id, assignee_user_id, created_by_user_id, created_by_email) VALUES (:d, :w, "
                        "'What is the grain?', 'decided', TRUE, 'one row per order line', :e, :u, :u, "
                        "'m@example.com')", d=ids["decision"], w=ids["ws"], e=ids["decided"], u=ids["user"])
    await _execute(dsn, "INSERT INTO decision_elements (decision_id, model_id, entity_name) VALUES (:d, :m, "
                        "'fact_sales')", d=ids["decision"], m=ids["model"])
    await _execute(dsn, "INSERT INTO decision_evidence (evidence_id, workspace_id, decision_id, kind, ref_text, "
                        "added_by_user_id, added_by_email) VALUES (:v, :w, :d, 'note', 'Finance reports by line', "
                        ":u, 'm@example.com')", v=ids["evidence"], w=ids["ws"], d=ids["decision"], u=ids["user"])
    await _execute(dsn, "INSERT INTO separation_exceptions (exception_id, workspace_id, subject_kind, subject_id, "
                        "approval_ref, approver_user_id, approver_email, excluded, eligible_count, members_snapshot) "
                        "VALUES (:x, :w, 'decision', :d, :s, :u, 'm@example.com', CAST('{}' AS JSON), 0, "
                        "CAST('{}' AS JSON))", x=ids["exception"], w=ids["ws"], d=ids["decision"], s=ids["signed"],
                   u=ids["user"])
    return ids


async def _decision_rows(dsn: str) -> dict[str, list[dict]]:
    """Every row of the five tables, JSON as text, in a stable order."""
    rows = {}
    for table in _DECISION_TABLES:
        columns = [r["column_name"] for r in await _fetch(
            dsn, "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = :t "
                 "ORDER BY column_name", t=table)]
        select_list = ", ".join(f"CAST({c} AS TEXT) AS {c}" for c in columns)
        order = ", ".join(str(i) for i in range(1, len(columns) + 1))
        rows[table] = await _fetch(dsn, f"SELECT {select_list} FROM {table} ORDER BY {order}")
    return rows


def test_0032_downgrade_keeps_every_table_and_a_re_upgrade_adopts_them(server: str) -> None:
    """A downgrade below 0032 keeps all five tables, rows intact, so a rollback
    to the previous release loses no decision history (that release never
    reads them); the audit vocabulary stays wide; upgrading again adopts them
    unchanged, and the ledgers are still append-only.

    Rollback to a released version is what this proves, and what must work. A
    full downgrade to an empty schema does not work: the kept tables' foreign
    keys to ``workspaces``, ``users`` and ``data_models`` stop the earlier
    migrations from dropping those tables. That is a known limit, accepted."""
    asyncio.run(_check_0032_round_trip(_database(server, "downgrade_0032")))


async def _check_0032_round_trip(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    ids = await _seed_decisions(dsn)
    await _execute(dsn, "INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
                        "VALUES (:a, 'DECISION_SIGNED_OFF', 'SUCCESS', 'workspace', :w)", a=uuid.uuid4(), w=ids["ws"])
    before = await _decision_rows(dsn)
    assert all(before[t] for t in _DECISION_TABLES), "fixture sanity: every table holds a row"

    result = _alembic(BACKEND, dsn, "downgrade", "0031_suggestions")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [{"version_num": "0031_suggestions"}]
    assert set(_DECISION_TABLES) <= await _tables(dsn)
    assert await _decision_rows(dsn) == before, "a downgrade lost or changed a decision row"
    # The audit vocabulary stays wide: audit rows are never deleted.
    await _execute(dsn, "INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
                        "VALUES (:a, 'DECISION_OPENED', 'SUCCESS', 'workspace', :w)", a=uuid.uuid4(), w=ids["ws"])
    for ledger in _DECISION_LEDGERS:
        with pytest.raises(sa.exc.DBAPIError, match="append-only"):
            await _execute(dsn, f"DELETE FROM {ledger}")

    _upgrade_to(BACKEND, dsn, "head")
    assert await _decision_rows(dsn) == before, "a re-upgrade lost or changed a decision row"
    for ledger in _DECISION_LEDGERS:
        with pytest.raises(sa.exc.DBAPIError, match="append-only"):
            await _execute(dsn, f"UPDATE {ledger} SET workspace_id = workspace_id")
    # Still a working ledger after adoption: a new event is accepted.
    await _execute(dsn, "INSERT INTO decision_events (workspace_id, decision_id, kind, actor_kind, actor_user_id, "
                        "actor_email, recorder_user_id, recorder_email, credential, channel, payload) VALUES (:w, :d, "
                        "'commented', 'person', :u, 'm@example.com', :u, 'm@example.com', 'bearer', 'portal', "
                        "CAST('{}' AS JSON))", w=ids["ws"], d=ids["decision"], u=ids["user"])


def test_0032_refuses_to_adopt_a_table_it_does_not_define(server: str) -> None:
    """Negative control: a decision_events of another shape stops the upgrade
    before anything is created, rather than being taken for the ledger."""
    asyncio.run(_check_0032_refuses(_database(server, "refuse_0032")))


async def _check_0032_refuses(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "0031_suggestions")
    await _execute(dsn, "CREATE TABLE decision_events (event_id uuid PRIMARY KEY, note text)")
    result = _alembic(BACKEND, dsn, "upgrade", "head")
    assert result.returncode != 0
    assert "decision_events exists with columns" in result.stdout + result.stderr
    assert "refusing to adopt" in result.stdout + result.stderr
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [{"version_num": "0031_suggestions"}]
    assert not {"decisions", "decision_elements", "decision_evidence", "separation_exceptions"} & await _tables(dsn), \
        "a table was created before the mismatch was found"


# --- 0033: the domain_owner_changed event ---------------------------------------
_EVENT_OF_KIND = (
    "INSERT INTO decision_events (event_id, workspace_id, decision_id, kind, actor_kind, actor_user_id, actor_email, "
    "recorder_user_id, recorder_email, credential, channel, payload) VALUES (:e, :w, :d, :k, 'person', :u, "
    "'m@example.com', :u, 'm@example.com', 'bearer', 'portal', CAST(:p AS JSON))")


def test_0033_widens_the_kind_check_and_a_downgrade_keeps_it(server: str) -> None:
    """0033 is what admits ``domain_owner_changed``: refused at 0032, accepted
    after the upgrade. A downgrade to 0032 with such a row present keeps the
    row and the wider CHECK, which still refuses an unknown kind; upgrading
    again leaves every decision row as it was."""
    asyncio.run(_check_0033(_database(server, "round_0033")))


async def _check_0033(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "0032_decision_ledger")
    ids = await _seed_decisions(dsn)

    async def insert(kind: str) -> None:
        await _execute(dsn, _EVENT_OF_KIND, e=uuid.uuid4(), w=ids["ws"], d=ids["decision"], k=kind, u=ids["user"],
                       p='{"domain_owner": "Finance", "seq": 9}')

    # Control: before 0033 the kind is refused, so the upgrade is what admits it.
    with pytest.raises(sa.exc.IntegrityError, match="ck_decision_events_kind"):
        await insert("domain_owner_changed")
    _upgrade_to(BACKEND, dsn, "head")
    await insert("domain_owner_changed")
    with pytest.raises(sa.exc.IntegrityError, match="ck_decision_events_kind"):
        await insert("voted")
    before = await _decision_rows(dsn)

    result = _alembic(BACKEND, dsn, "downgrade", "0032_decision_ledger")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [{"version_num": "0032_decision_ledger"}]
    assert await _decision_rows(dsn) == before, "a downgrade lost or changed a decision row"
    # The wider CHECK is kept: the new kind is still admitted, an unknown one is not.
    await insert("domain_owner_changed")
    with pytest.raises(sa.exc.IntegrityError, match="ck_decision_events_kind"):
        await insert("voted")
    kept = await _decision_rows(dsn)

    _upgrade_to(BACKEND, dsn, "head")
    assert await _decision_rows(dsn) == kept, "a re-upgrade lost or changed a decision row"
    with pytest.raises(sa.exc.IntegrityError, match="ck_decision_events_kind"):
        await insert("voted")


# --- 0035 to 0039: an audit action each, and two for 0039 -----------------------------

_AUDITED = ("INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
            "VALUES (:a, :action, 'SUCCESS', 'workspace', :w)")


@pytest.mark.parametrize(("earlier", "action"), [
    ("0034_synthesis_job_provider", "RECORDS_EXPORTED"), ("0035_records_exported_action", "PROMPT_REFUSED"),
    ("0036_prompt_refused_action", "PASSWORD_RESET"), ("0037_password_reset", "USER_CREATED"),
    ("0038_user_created_action", "USER_DEACTIVATED"), ("0038_user_created_action", "USER_REACTIVATED")])
def test_a_migration_admits_its_audit_action_and_a_downgrade_keeps_it(server: str, earlier: str, action: str) -> None:
    """The action is refused at the migration before and accepted after the
    upgrade. A downgrade with such a row present keeps the row and the wider
    CHECK, which still refuses an unknown action; upgrading again changes no
    audit row."""
    asyncio.run(_check_action(_database(server, f"round_{action.lower()}"), earlier, action))


async def _check_action(dsn: str, previous: str, admitted: str) -> None:
    workspace = uuid.uuid4()

    async def insert(action: str) -> None:
        await _execute(dsn, _AUDITED, a=uuid.uuid4(), action=action, w=workspace)

    async def rows() -> list[dict]:
        return await _fetch(dsn, "SELECT audit_id, action, outcome, scope, workspace_id, occurred_at "
                                 "FROM audit_event ORDER BY audit_id")

    _upgrade_to(BACKEND, dsn, previous)
    await insert("ARTIFACT_GENERATED")
    # Control: before its migration the action is refused, so the upgrade is what admits it.
    with pytest.raises(sa.exc.IntegrityError, match="ck_audit_event_action"):
        await insert(admitted)
    earlier = await rows()
    _upgrade_to(BACKEND, dsn, "head")
    assert await rows() == earlier, "the upgrade changed an audit row"
    await insert(admitted)
    with pytest.raises(sa.exc.IntegrityError, match="ck_audit_event_action"):
        await insert("RECORDS_READ")
    before = await rows()

    result = _alembic(BACKEND, dsn, "downgrade", previous)
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [{"version_num": previous}]
    assert await rows() == before, "a downgrade lost or changed an audit row"
    await insert(admitted)
    with pytest.raises(sa.exc.IntegrityError, match="ck_audit_event_action"):
        await insert("RECORDS_READ")
    kept = await rows()

    _upgrade_to(BACKEND, dsn, "head")
    assert await rows() == kept, "a re-upgrade lost or changed an audit row"
    with pytest.raises(sa.exc.IntegrityError, match="ck_audit_event_action"):
        await insert("RECORDS_READ")


# --- 0037: the number a session must match ------------------------------------------


def test_0037_adds_its_column_and_a_downgrade_drops_only_it(server: str) -> None:
    """Every account starts at 0, which is what a session from before the upgrade
    counts as. A downgrade keeps the account and the password that was set."""
    asyncio.run(_check_0037(_database(server, "round_0037")))


async def _check_0037(dsn: str) -> None:
    async def users() -> list[dict]:
        return await _fetch(dsn, "SELECT * FROM users ORDER BY email")

    _upgrade_to(BACKEND, dsn, "0036_prompt_refused_action")
    for email in ("a@example.com", "b@example.com"):
        await _execute(dsn, "INSERT INTO users (user_id, email, hashed_password) VALUES (:u, :e, 'before')",
                       u=uuid.uuid4(), e=email)
    before = await users()
    assert len(before) == 2 and "session_version" not in before[0], "control: the upgrade is what adds the column"

    _upgrade_to(BACKEND, dsn, "head")
    assert await users() == [{**u, "session_version": 0} for u in before]
    # As a reset writes it, and as an insert that does not name the column does.
    await _execute(dsn, "UPDATE users SET hashed_password = 'after', session_version = 1 WHERE email = 'a@example.com'")
    await _execute(dsn, "INSERT INTO users (user_id, email) VALUES (:u, 'c@example.com')", u=uuid.uuid4())
    assert [u["session_version"] for u in await users()] == [1, 0, 0]
    changed = [{k: v for k, v in u.items() if k != "session_version"} for u in await users()]

    result = _alembic(BACKEND, dsn, "downgrade", "0036_prompt_refused_action")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0036_prompt_refused_action"}]
    assert await users() == changed, "a downgrade lost or changed more than its own column"
    assert changed[0]["hashed_password"] == "after"

    _upgrade_to(BACKEND, dsn, "head")
    assert await users() == [{**u, "session_version": 0} for u in changed]


# --- 0034: the provider on a synthesis job ----------------------------------------


_NO_PROVIDERS = {"provider": None, "also_contacted": None}


def test_0034_adds_its_columns_and_a_downgrade_drops_only_them(server: str) -> None:
    """The columns are absent at 0033; the upgrade adds them, nullable, with no
    backfill. A downgrade drops them and leaves the rest of each job as it was;
    upgrading again brings them back empty."""
    asyncio.run(_check_0034(_database(server, "round_0034")))


async def _provider_columns(dsn: str) -> list[dict]:
    return await _fetch(
        dsn, "SELECT column_name, data_type, character_maximum_length AS length, is_nullable, column_default "
             "FROM information_schema.columns WHERE table_name = 'synthesis_jobs' "
             "AND column_name IN ('provider', 'also_contacted') ORDER BY column_name")


async def _check_0034(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "0033_domain_owner_event")
    workspace_id, user_id = uuid.uuid4(), uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace_id)
    await _execute(dsn, "INSERT INTO users (user_id, email, hashed_password) VALUES (:u, 'j@example.com', 'x')",
                   u=user_id)
    await _seed_synthesis_jobs(dsn, workspace_id, user_id)
    before = await _job_rows(dsn)
    # Control: the upgrade is what adds the columns.
    assert await _provider_columns(dsn) == []

    _upgrade_to(BACKEND, dsn, "head")
    assert await _provider_columns(dsn) == [
        {"column_name": "also_contacted", "data_type": "json", "length": None, "is_nullable": "YES",
         "column_default": None},
        {"column_name": "provider", "data_type": "character varying", "length": 64, "is_nullable": "YES",
         "column_default": None}]
    assert await _job_rows(dsn) == [{**j, **_NO_PROVIDERS} for j in before]
    await _execute(dsn, "UPDATE synthesis_jobs SET provider = 'anthropic_cloud', "
                        "also_contacted = CAST(:others AS JSON)", others='["openai_cloud"]')

    result = _alembic(BACKEND, dsn, "downgrade", "0033_domain_owner_event")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [{"version_num": "0033_domain_owner_event"}]
    assert await _provider_columns(dsn) == []
    assert await _job_rows(dsn) == before, "a downgrade lost or changed more than its own columns"

    _upgrade_to(BACKEND, dsn, "head")
    assert await _job_rows(dsn) == [{**j, **_NO_PROVIDERS} for j in before]


# Each CHECK: (table, constraint, a valid row's columns, the change that breaks
# only this CHECK). The valid row is inserted first, as the control that the
# baseline is accepted; the broken row must be refused naming this CHECK, and
# accepted once the CHECK is dropped.
_EVENT_BASE = {"kind": "'commented'", "actor_kind": "'person'", "actor_user_id": ":u", "actor_email": "'m@example.com'",
               "actor_name": "NULL", "recorder_user_id": ":u", "recorder_email": "'m@example.com'",
               "credential": "'bearer'", "api_key_id": "NULL", "channel": "'portal'", "attestation_status": "NULL",
               "refers_to_event_id": "NULL", "workspace_id": ":w", "decision_id": ":d", "payload": "CAST('{}' AS JSON)"}
_DECISION_BASE = {"workspace_id": ":w", "question": "'Q'", "status": "'open'", "confidence": "NULL",
                  "origin": "'person'", "decided_event_id": "NULL", "superseded_by": "NULL",
                  "created_by_user_id": ":u", "created_by_email": "'m@example.com'"}
_ELEMENT_BASE = {"decision_id": ":d", "model_id": ":m", "entity_name": "NULL", "column_name": "NULL"}
_EVIDENCE_BASE = {"workspace_id": ":w", "decision_id": ":d", "kind": "'note'", "ref_id": "NULL", "ref_text": "'n'",
                  "snapshot": "NULL", "added_by_user_id": ":u", "added_by_email": "'m@example.com'"}
_EXCEPTION_BASE = {"workspace_id": ":w", "subject_kind": "'decision'", "subject_id": ":d", "approval_ref": ":d",
                   "approver_user_id": ":u", "approver_email": "'m@example.com'", "excluded": "CAST('{}' AS JSON)",
                   "eligible_count": "0", "members_snapshot": "CAST('{}' AS JSON)"}
_OTHER = "'00000000-0000-0000-0000-0000000000aa'"
CHECKS_0032: list[tuple[str, str, dict[str, str], dict[str, str]]] = [
    ("decisions", "ck_decisions_status", _DECISION_BASE, {"status": "'maybe'"}),
    ("decisions", "ck_decisions_confidence", _DECISION_BASE, {"confidence": "1.5"}),
    ("decisions", "ck_decisions_origin", _DECISION_BASE, {"origin": "'robot'"}),
    ("decisions", "ck_decisions_human_decides", _DECISION_BASE, {"status": "'decided'"}),
    ("decisions", "ck_decisions_superseded", _DECISION_BASE, {"status": "'superseded'"}),
    ("decision_elements", "ck_decision_elements_column", _ELEMENT_BASE, {"column_name": "'c'"}),
    ("decision_events", "ck_decision_events_kind", _EVENT_BASE, {"kind": "'voted'"}),
    ("decision_events", "ck_decision_events_channel", _EVENT_BASE, {"channel": "'fax'"}),
    ("decision_events", "ck_decision_events_credential", _EVENT_BASE, {"credential": "'token'"}),
    ("decision_events", "ck_decision_events_actor", _EVENT_BASE,
     {"actor_kind": "'named'", "actor_user_id": "NULL", "actor_email": "NULL", "channel": "'workshop'"}),
    ("decision_events", "ck_decision_events_ai_proposes", _EVENT_BASE,
     {"actor_kind": "'ai'", "actor_user_id": "NULL", "actor_email": "NULL", "kind": "'signed_off'"}),
    ("decision_events", "ck_decision_events_attestation", _EVENT_BASE, {"kind": "'decided'"}),
    ("decision_events", "ck_decision_events_api_key", _EVENT_BASE, {"credential": "'api_key'"}),
    ("decision_events", "ck_decision_events_portal_self", _EVENT_BASE, {"recorder_user_id": _OTHER}),
    ("decision_evidence", "ck_decision_evidence_kind", _EVIDENCE_BASE, {"kind": "'rumour'", "ref_id": ":d"}),
    ("decision_evidence", "ck_decision_evidence_ref", _EVIDENCE_BASE, {"ref_text": "NULL"}),
    ("decision_evidence", "ck_decision_evidence_snapshot", _EVIDENCE_BASE,
     {"kind": "'model_element'", "ref_id": ":m"}),
    ("separation_exceptions", "ck_separation_exceptions_subject", _EXCEPTION_BASE, {"subject_kind": "'model'"}),
    ("separation_exceptions", "ck_separation_exceptions_none_eligible", _EXCEPTION_BASE, {"eligible_count": "1"}),
]


def _insert(table: str, values: dict[str, str]) -> str:
    return f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join(values.values())})"


def test_0032_every_check_refuses_its_case_and_accepts_it_once_dropped(server: str) -> None:
    asyncio.run(_check_0032_checks(_database(server, "checks_0032")))


async def _check_0032_checks(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    ids = await _seed_decisions(dsn)
    params = {"w": ids["ws"], "u": ids["user"], "d": ids["decision"], "m": ids["model"]}
    declared = {r["conname"] for r in await _fetch(
        dsn, "SELECT conname FROM pg_constraint WHERE contype = 'c' AND conrelid::regclass::text = ANY(:t)",
        t=list(_DECISION_TABLES))}
    assert declared == {name for _, name, _, _ in CHECKS_0032}, "every CHECK of 0032 has a case, and no other"
    failures = [f"{name}: {problem}" for table, name, base, change in CHECKS_0032
                if (problem := await _check_one_check(dsn, params, table, name, base, change))]
    assert not failures, "\n".join(failures)


async def _check_one_check(dsn: str, params: dict[str, object], table: str, name: str,
                           base: dict[str, str], change: dict[str, str]) -> str | None:
    """One case in its own transaction, rolled back, so every case meets all 19
    CHECKs: the drop removes only this one, and the broken row getting in then
    shows it breaks no other. Returns what went wrong, or None."""
    broken = sa.text(_insert(table, {**base, **change}))
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                await conn.execute(sa.text(_insert(table, base)), params)  # control: the valid row is accepted
                refused = await conn.begin_nested()
                try:
                    await conn.execute(broken, params)
                    return "the broken row was accepted with the CHECK in place"
                except sa.exc.IntegrityError as error:
                    await refused.rollback()
                    if name not in str(error.orig):
                        return f"refused by another constraint: {error.orig}"
                await conn.execute(sa.text(f"ALTER TABLE {table} DROP CONSTRAINT {name}"))
                admitted = await conn.begin_nested()
                try:
                    await conn.execute(broken, params)  # without the CHECK, the same row gets in
                except sa.exc.DBAPIError as error:
                    await admitted.rollback()
                    return f"still refused once dropped, so it breaks another CHECK too: {error.orig}"
                return None
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


def test_0032_portal_self_refuses_a_named_actor_the_literal_wording_would_admit(server: str) -> None:
    """'portal' means the actor entered it themself, so a named actor (no
    account) recorded through 'portal' is refused. Without the IS NOT NULL,
    the comparison of a NULL user id is NULL, which a CHECK lets through:
    shown here by putting that wording in place and seeing the same row
    accepted."""
    asyncio.run(_check_portal_self(_database(server, "portal_0032")))


async def _check_portal_self(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    ids = await _seed_decisions(dsn)
    params = {"w": ids["ws"], "u": ids["user"], "d": ids["decision"], "m": ids["model"]}
    named_portal = _insert("decision_events", {**_EVENT_BASE, "actor_kind": "'named'", "actor_user_id": "NULL",
                                               "actor_email": "NULL", "actor_name": "'J. Ortiz'"})
    with pytest.raises(sa.exc.IntegrityError, match="ck_decision_events_portal_self"):
        await _execute(dsn, named_portal, **params)
    await _execute(dsn, "ALTER TABLE decision_events DROP CONSTRAINT ck_decision_events_portal_self")
    await _execute(dsn, "ALTER TABLE decision_events ADD CONSTRAINT ck_decision_events_portal_self CHECK "
                        "(channel <> 'portal' OR actor_kind = 'ai' OR actor_user_id = recorder_user_id)")
    await _execute(dsn, named_portal, **params)


async def test_0031_suggests_nothing_by_itself(upgraded) -> None:
    """0031 creates the table and writes no row: suggestions come from a person
    running the rules, never from an upgrade."""
    rows = await _fetch(upgraded["dsn"], "SELECT count(*) AS n FROM model_suggestions")
    assert rows == [{"n": 0}]


def test_0031_downgrade_clears_only_the_newer_pii_types_and_lists_each(server: str) -> None:
    """Owner, H3: the release before reads seven PII types. A column holding a
    newer one keeps is_pii, loses the type, returns a verified pii field to
    pending, and is listed; an older type is untouched. The suggestions go, and
    the audit vocabulary stays wide. Up again: an empty table, whose CHECKs
    refuse a verified or non-heuristic suggestion (the controls)."""
    asyncio.run(_check_0031_downgrade(_database(server, "downgrade_0031")))


async def _check_0031_downgrade(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    workspace = uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace)
    model = await _seed_pii(dsn, workspace)
    await _execute(dsn, "UPDATE entity_columns SET is_pii = TRUE, pii_type = 'DATE_OF_BIRTH' "
                        "WHERE column_name = 'nickname'")
    nickname = (await _fetch(dsn, "SELECT column_id, entity_id FROM entity_columns WHERE column_name = 'nickname'"))[0]
    email = (await _fetch(dsn, "SELECT column_id, entity_id FROM entity_columns WHERE column_name = 'email'"))[0]
    # A verified pii field on each: the newer type's must lapse, the older type's
    # must not (the control that the reset reaches only the columns it clears).
    for column in (nickname, email):
        await _execute(dsn, "INSERT INTO field_attestations (model_id, entity_id, column_id, field_key, status, "
                            "provenance, provenance_by, provenance_at, verified_by, verified_at) VALUES (:m, :e, :c, "
                            "'pii', 'verified', 'person', 'p@example.com', now(), 'a@example.com', now())",
                       m=model, e=column["entity_id"], c=column["column_id"])
    changed_before = await _fetch(dsn, "SELECT count(*) AS n FROM audit_event WHERE action = 'FIELD_STATUS_CHANGED'")
    await _execute(dsn, "INSERT INTO model_suggestions (model_id, kind, entity_name, column_name, suggested, "
                        "category, anchor, rule_name, rule_source, ruleset_digest, signals) VALUES (:m, 'pii', "
                        "'person', 'email', '{}', 'EMAIL', 'a', 'pii.email.name', 'builtin', 'd', '{}')", m=model)

    result = _alembic(BACKEND, dsn, "downgrade", "0030_source_to_target_mapping")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0030_source_to_target_mapping"}]
    columns = await _fetch(dsn, "SELECT column_name, is_pii, pii_type FROM entity_columns ORDER BY column_name")
    assert columns == [
        {"column_name": "age", "is_pii": False, "pii_type": None},
        {"column_name": "email", "is_pii": True, "pii_type": "EMAIL"},        # an older type: untouched
        {"column_name": "nickname", "is_pii": True, "pii_type": None},        # cleared, still PII
        {"column_name": "phone", "is_pii": False, "pii_type": "PHONE"},
    ]
    field = await _fetch(dsn, "SELECT status, verified_by, verified_at FROM field_attestations "
                              "WHERE column_id = :c AND field_key = 'pii'", c=nickname["column_id"])
    assert field == [{"status": "pending", "verified_by": None, "verified_at": None}]
    kept = await _fetch(dsn, "SELECT status, verified_by FROM field_attestations "
                             "WHERE column_id = :c AND field_key = 'pii'", c=email["column_id"])
    assert kept == [{"status": "verified", "verified_by": "a@example.com"}]
    events = await _fetch(dsn, "SELECT CAST(detail AS TEXT) AS detail FROM audit_event "
                               "WHERE action = 'FIELD_STATUS_CHANGED'")
    assert len(events) == changed_before[0]["n"] + 1, "one status change, one audit event"
    assert any('"column": "nickname"' in e["detail"] and '"to": "pending"' in e["detail"] for e in events)
    findings = await _fetch(dsn, "SELECT revision, kind, entity_name, detail FROM model_conversion_findings "
                                 "WHERE model_id = :m", m=model)
    assert len(findings) == 1
    assert (findings[0]["revision"], findings[0]["kind"], findings[0]["entity_name"]) == (
        "0031_suggestions", "pii_type_cleared", "person")
    assert "nickname" in findings[0]["detail"] and "DATE_OF_BIRTH" in findings[0]["detail"]
    assert "model_suggestions" not in await _tables(dsn)
    # The audit vocabulary stays wide: audit rows are never deleted.
    await _execute(dsn, "INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
                        "VALUES (:a, 'SUGGESTION_DECIDED', 'SUCCESS', 'workspace', :w)", a=uuid.uuid4(), w=workspace)

    _upgrade_to(BACKEND, dsn, "head")
    assert await _fetch(dsn, "SELECT count(*) AS n FROM model_suggestions") == [{"n": 0}]
    insert = ("INSERT INTO model_suggestions (model_id, kind, entity_name, column_name, suggested, category, anchor, "
              "rule_name, rule_source, ruleset_digest, signals, provenance, status) VALUES (:m, 'pii', 'person', "
              "'email', '{}', 'EMAIL', 'a', 'r', 'builtin', 'd', '{}', :p, :s)")
    with pytest.raises(sa.exc.IntegrityError, match="ck_model_suggestions_status"):
        await _execute(dsn, insert, m=model, p="heuristic", s="verified")
    with pytest.raises(sa.exc.IntegrityError, match="ck_model_suggestions_provenance"):
        await _execute(dsn, insert, m=model, p="person", s="pending")
    await _execute(dsn, insert, m=model, p="heuristic", s="pending")  # control: the valid row is accepted


_MAPPING_TABLES = ("mapping_documents", "mapping_entries", "mapping_entry_sources", "mapping_proposals")


async def _tables(dsn: str) -> set[str]:
    rows = await _fetch(dsn, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    return {r["tablename"] for r in rows}


def test_0030_downgrade_keeps_the_decisions_and_a_re_upgrade_adopts_them(server: str) -> None:
    """A downgrade below 0030 loses every mapping but keeps mapping_decisions,
    so the record of who decided what survives a rollback (the previous release
    never reads it); upgrading again adopts that table, rows intact and still
    append-only."""
    asyncio.run(_check_0030_round_trip(_database(server, "downgrade_0030")))


async def _check_0030_round_trip(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    workspace, model, document, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace)
    await _execute(dsn, "INSERT INTO data_models (model_id, workspace_id, title) VALUES (:m, :w, 'T')",
                   m=model, w=workspace)
    await _execute(dsn, "INSERT INTO mapping_documents (document_id, workspace_id, target_model_id, "
                        "source_model_title, title) VALUES (:d, :w, :m, 'S', 'Doc')", d=document, w=workspace, m=model)
    await _execute(dsn, "INSERT INTO mapping_entries (document_id, mapping_key, target_entity, target_column, kind, "
                        "provenance, provenance_by, provenance_at, value_digest) VALUES (:d, 'M-0001', 't', 'c', "
                        "'constant', 'person', 'p@example.com', now(), 'x')", d=document)
    await _execute(dsn, "INSERT INTO mapping_decisions (workspace_id, document_id, mapping_key, decision, "
                        "decided_by_user_id, decided_by_email, evidence) VALUES (:w, :d, 'M-0001', 'authored', :u, "
                        "'p@example.com', '{\"shown\": 1}')", w=workspace, d=document, u=user)
    before = await _fetch(dsn, "SELECT decision_id, decision, decided_by_user_id, CAST(evidence AS TEXT) AS evidence "
                               "FROM mapping_decisions")
    assert len(before) == 1, "fixture sanity: one decision recorded"

    result = _alembic(BACKEND, dsn, "downgrade", "0029_computed_columns")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0029_computed_columns"}]
    tables = await _tables(dsn)
    assert not tables & set(_MAPPING_TABLES), "the mappings are lost"
    assert "mapping_decisions" in tables
    assert await _fetch(dsn, "SELECT decision_id, decision, decided_by_user_id, CAST(evidence AS TEXT) AS evidence "
                             "FROM mapping_decisions") == before

    _upgrade_to(BACKEND, dsn, "head")
    assert set(_MAPPING_TABLES) <= await _tables(dsn)
    assert await _fetch(dsn, "SELECT count(*) AS n FROM mapping_entries") == [{"n": 0}]
    assert await _fetch(dsn, "SELECT decision_id, decision, decided_by_user_id, CAST(evidence AS TEXT) AS evidence "
                             "FROM mapping_decisions") == before
    # Still append-only after adoption.
    with pytest.raises(Exception, match="append-only"):
        await _execute(dsn, "DELETE FROM mapping_decisions")


def test_0030_refuses_to_adopt_a_table_it_does_not_define(server: str) -> None:
    """Negative control: a mapping_decisions of another shape stops the upgrade
    rather than being taken for the ledger."""
    asyncio.run(_check_0030_refuses(_database(server, "refuse_0030")))


async def _check_0030_refuses(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "0029_computed_columns")
    await _execute(dsn, "CREATE TABLE mapping_decisions (decision_id uuid PRIMARY KEY, note text)")
    result = _alembic(BACKEND, dsn, "upgrade", "head")
    assert result.returncode != 0
    assert "refusing to adopt" in result.stdout + result.stderr
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0029_computed_columns"}]


async def test_0029_new_columns_are_empty_on_existing_models(upgraded) -> None:
    """0029 adds no backfill: no existing column holds a computed expression."""
    rows = await _fetch(upgraded["dsn"], "SELECT count(*) AS n, count(computed_expression) AS e, "
                                         "count(computed_persisted) AS p FROM entity_columns")
    assert rows[0]["n"] > 0, "fixture sanity: the seed created columns"
    assert (rows[0]["e"], rows[0]["p"]) == (0, 0)


def test_0029_downgrades_and_upgrades_again(server: str) -> None:
    """Down to 0028 drops both columns and keeps every column row; up again adds
    them back, empty."""
    asyncio.run(_check_0029_downgrade(_database(server, "downgrade_0029")))


async def _check_0029_downgrade(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    workspace = uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace)
    await _seed_pii(dsn, workspace)
    await _execute(dsn, "UPDATE entity_columns SET computed_expression = '([a]+[b])', computed_persisted = TRUE "
                        "WHERE column_name = 'email'")
    held = await _fetch(dsn, "SELECT count(computed_expression) AS e FROM entity_columns")
    assert held[0]["e"] == 1, "fixture sanity: the expression was stored"
    before = await _fetch(dsn, "SELECT column_id, column_name FROM entity_columns ORDER BY column_id")

    result = _alembic(BACKEND, dsn, "downgrade", "0028_identity_and_sequences")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0028_identity_and_sequences"}]
    added = await _fetch(dsn, "SELECT column_name FROM information_schema.columns WHERE table_name = "
                              "'entity_columns' AND column_name IN ('computed_expression', 'computed_persisted')")
    assert added == []
    assert await _fetch(dsn, "SELECT column_id, column_name FROM entity_columns ORDER BY column_id") == before

    _upgrade_to(BACKEND, dsn, "head")
    back = await _fetch(dsn, "SELECT count(computed_expression) AS e FROM entity_columns")
    assert back[0]["e"] == 0, "a downgrade loses what 0029 held; the upgrade does not invent it"


async def test_0028_new_columns_are_empty_on_existing_models(upgraded) -> None:
    """0028 adds no backfill: no existing column is an identity, and no existing
    model created a sequence, until an import says so."""
    columns = await _fetch(upgraded["dsn"], "SELECT count(*) AS n, count(identity) AS i FROM entity_columns")
    models = await _fetch(upgraded["dsn"], "SELECT count(*) AS n, count(sequences) AS s FROM data_models")
    assert columns[0]["n"] > 0 and models[0]["n"] > 0, "fixture sanity: the seed created models and columns"
    assert (columns[0]["i"], models[0]["s"]) == (0, 0)


def test_0028_downgrades_and_upgrades_again(server: str) -> None:
    """Down to 0027 drops both columns and keeps every model and column row; up
    again adds them back, empty. On a database of its own, synchronous as the
    0026 check is."""
    asyncio.run(_check_0028_downgrade(_database(server, "downgrade_0028")))


async def _check_0028_downgrade(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    workspace = uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace)
    model = await _seed_pii(dsn, workspace)
    # What 0028 holds, written as an import would.
    await _execute(dsn, "UPDATE entity_columns SET identity = CAST(:i AS json) WHERE column_name = 'email'",
                   i='{"kind": "identity", "generation": "BY DEFAULT", "on_null": false, "start": 5, '
                     '"increment": 1, "sequence": null, "trigger": null}')
    await _execute(dsn, "UPDATE data_models SET sequences = CAST(:s AS json) WHERE model_id = :m",
                   s='[{"name": "public.s", "start": 1, "increment": 1, "min_value": null, "max_value": null, '
                     '"cache": 1, "cycle": false}]', m=model)
    held = await _fetch(dsn, "SELECT count(identity) AS i FROM entity_columns")
    assert held[0]["i"] == 1, "fixture sanity: the identity was stored"
    before = await _fetch(dsn, "SELECT column_id, column_name FROM entity_columns ORDER BY column_id")

    result = _alembic(BACKEND, dsn, "downgrade", "0027_member_audit_actions")  # through 0029 and 0028
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0027_member_audit_actions"}]
    added = await _fetch(dsn, "SELECT table_name, column_name FROM information_schema.columns WHERE "
                              "(table_name = 'entity_columns' AND column_name = 'identity') OR "
                              "(table_name = 'data_models' AND column_name = 'sequences')")
    assert added == []
    assert await _fetch(dsn, "SELECT column_id, column_name FROM entity_columns ORDER BY column_id") == before
    assert (await _fetch(dsn, "SELECT count(*) AS n FROM data_models WHERE model_id = :m", m=model))[0]["n"] == 1

    _upgrade_to(BACKEND, dsn, "head")
    back = await _fetch(dsn, "SELECT count(identity) AS i FROM entity_columns")
    assert back[0]["i"] == 0, "a downgrade loses what 0028 held; the upgrade does not invent it"


def test_0027_accepts_the_member_actions_it_restores(server: str) -> None:
    """MEMBER_ROLE_CHANGED and MEMBER_REMOVED are writable again; one not in
    the vocabulary is still refused (the negative control). On a database of
    its own: the populated one's audit rows are counted by another test."""
    asyncio.run(_check_0027(_database(server, "member_actions")))


async def _check_0027(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "head")
    workspace = uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace)
    for action in ("MEMBER_ROLE_CHANGED", "MEMBER_REMOVED"):
        await _execute(dsn, "INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
                            "VALUES (:a, :action, 'SUCCESS', 'workspace', :w)",
                       a=uuid.uuid4(), action=action, w=workspace)
    with pytest.raises(sa.exc.IntegrityError, match="ck_audit_event_action"):
        await _execute(dsn, "INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
                            "VALUES (:a, 'AUTH_LOGOUT', 'SUCCESS', 'workspace', :w)", a=uuid.uuid4(), w=workspace)


# --- 0026: dictionary fields, the scale, PII mapped across ------------------------


async def test_0026_maps_every_pii_value_across_as_recorded_field_by_field(upgraded) -> None:
    """Every column that was PII (flag or type) has exactly one attestation, for
    its `pii` field, recorded, with no provenance and no reviewer; no other
    column has one; and every column's PII value is what it was."""
    dsn = upgraded["dsn"]
    attested = await _fetch(dsn, "SELECT column_id, entity_id, model_id, field_key, status, provenance, "
                                 "provenance_by, provenance_at, value_digest, verified_by, verified_at "
                                 "FROM field_attestations")
    expected = {cid for cid, (is_pii, pii_type) in upgraded["pii_before"].items() if is_pii or pii_type}
    assert len(expected) >= 3, "fixture sanity: the seed has PII columns"
    assert sorted(str(a["column_id"]) for a in attested) == sorted(expected)
    for row in attested:
        assert (row["field_key"], row["status"], row["provenance"], row["provenance_by"], row["provenance_at"],
                row["value_digest"], row["verified_by"], row["verified_at"]) == (
            "pii", "recorded", None, None, None, None, None, None), row
    after = {str(r["column_id"]): (r["is_pii"], r["pii_type"])
             for r in await _fetch(dsn, "SELECT column_id, is_pii, pii_type FROM entity_columns")}
    assert after == upgraded["pii_before"], "a PII value changed across 0026"
    # The attestation belongs to its own model and entity.
    owners = await _fetch(dsn, "SELECT count(*) AS n FROM field_attestations a JOIN entity_columns c "
                               "ON c.column_id = a.column_id JOIN model_entities e ON e.entity_id = c.entity_id "
                               "WHERE e.entity_id = a.entity_id AND e.model_id = a.model_id")
    assert owners[0]["n"] == len(attested)
    shapes = await _fetch(dsn, "SELECT c.column_name FROM field_attestations a JOIN entity_columns c "
                               "ON c.column_id = a.column_id JOIN model_entities e ON e.entity_id = c.entity_id "
                               "WHERE e.model_id = :m ORDER BY c.ordinal_position", m=upgraded["pii_model"])
    assert [r["column_name"] for r in shapes] == ["email", "nickname", "phone"]


async def test_0026_gives_every_workspace_the_default_scale(upgraded) -> None:
    dsn = upgraded["dsn"]
    workspaces = await _fetch(dsn, "SELECT count(*) AS n FROM workspaces")
    levels = await _fetch(dsn, "SELECT s.workspace_id, string_agg(l.name, ',' ORDER BY l.rank) AS levels "
                               "FROM classification_scales s JOIN classification_levels l ON l.scale_id = s.scale_id "
                               "GROUP BY s.workspace_id")
    assert len(levels) == workspaces[0]["n"] > 0
    assert {r["levels"] for r in levels} == {"Public,Internal,Confidential,Restricted"}


async def test_0026_new_fields_are_empty_on_existing_models(upgraded) -> None:
    columns = await _fetch(upgraded["dsn"], "SELECT count(*) AS n, count(business_name) AS b, "
                                            "count(permissible_values) AS p, count(unit) AS u, "
                                            "count(critical_data_element) AS c, count(authoritative_source) AS a, "
                                            "count(classification_level_id) AS l FROM entity_columns")
    entities = await _fetch(upgraded["dsn"], "SELECT count(business_name) + count(business_owner) + "
                                             "count(it_steward) + count(authoritative_source) AS n FROM model_entities")
    assert columns[0]["n"] > 0
    assert {k: v for k, v in columns[0].items() if k != "n"} == dict.fromkeys("bpucal", 0)
    assert entities[0]["n"] == 0


async def test_0026_a_level_in_use_cannot_be_deleted_by_any_path(upgraded) -> None:
    """The foreign key refuses it, below the API's own check."""
    dsn = upgraded["dsn"]
    level = (await _fetch(dsn, "SELECT l.level_id FROM classification_levels l JOIN classification_scales s "
                               "ON s.scale_id = l.scale_id JOIN data_models m ON m.workspace_id = s.workspace_id "
                               "WHERE m.model_id = :m AND l.name = 'Confidential'", m=upgraded["pii_model"]))[0]
    await _execute(dsn, "UPDATE entity_columns SET classification_level_id = :l WHERE column_name = 'email' "
                        "AND entity_id IN (SELECT entity_id FROM model_entities WHERE model_id = :m)",
                   l=level["level_id"], m=upgraded["pii_model"])
    try:
        with pytest.raises(sa.exc.IntegrityError, match="classification_level"):
            await _execute(dsn, "DELETE FROM classification_levels WHERE level_id = :l", l=level["level_id"])
    finally:
        await _execute(dsn, "UPDATE entity_columns SET classification_level_id = NULL")


async def test_0026_refuses_a_verified_row_without_provenance(upgraded) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="ck_field_attestations_verified"):
        await _execute(upgraded["dsn"], "UPDATE field_attestations SET status = 'verified', "
                                        "verified_by = 'x@example.com', verified_at = now()")


async def test_models_from_before_0023_are_not_marked_imported(upgraded) -> None:
    """0023 adds no backfill: an existing model was not imported, and NULL says so."""
    rows = await _fetch(
        upgraded["dsn"],
        "SELECT count(*) AS n FROM data_models "
        "WHERE reconciliation_status IS NULL AND import_report IS NULL",
    )
    assert rows[0]["n"] == upgraded["models"]


async def test_columns_from_before_0024_have_no_source_type(upgraded) -> None:
    """0024 adds no backfill: a column that was not imported declared no type text."""
    rows = await _fetch(
        upgraded["dsn"],
        "SELECT count(*) AS n, count(source_data_type) AS typed FROM entity_columns",
    )
    assert rows[0]["n"] > 0, "fixture sanity: the seed created no columns"
    assert rows[0]["typed"] == 0


async def test_0023_refuses_an_unknown_reconciliation_status(upgraded) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="ck_data_models_reconciliation_status"):
        await _execute(upgraded["dsn"], "UPDATE data_models SET reconciliation_status = 'partly'")


async def test_models_and_ledger_rows_survive(upgraded) -> None:
    models = await _fetch(upgraded["dsn"], "SELECT count(*) AS n FROM data_models")
    egress = await _fetch(upgraded["dsn"], "SELECT count(*) AS n FROM egress_audit")
    audit = await _fetch(upgraded["dsn"], "SELECT count(*) AS n FROM audit_event")
    assert models[0]["n"] == upgraded["models"]
    assert egress[0]["n"] == 3
    assert audit[0]["n"] == 2


async def test_scope_was_backfilled_from_workspace(upgraded) -> None:
    rows = await _fetch(upgraded["dsn"], "SELECT action, scope, workspace_id FROM audit_event")
    by_action = {r["action"]: r for r in rows}
    assert by_action["MODEL_UPDATED"]["scope"] == "workspace"
    assert by_action["AUTH_LOGIN"]["scope"] == "appliance"
    assert by_action["AUTH_LOGIN"]["workspace_id"] is None


async def test_existing_keys_became_viewer_and_no_one_became_appliance_owner(upgraded) -> None:
    keys = await _fetch(upgraded["dsn"], "SELECT role_cap FROM api_keys")
    owners = await _fetch(upgraded["dsn"], "SELECT count(*) AS n FROM users WHERE is_appliance_owner")
    assert keys == [{"role_cap": "VIEWER"}]
    assert owners[0]["n"] == 0


async def test_the_ledgers_refuse_rewrites_after_the_upgrade(upgraded) -> None:
    for sql in ("UPDATE audit_event SET outcome = 'DENIED'", "DELETE FROM egress_audit"):
        with pytest.raises(sa.exc.DBAPIError, match="append-only"):
            await _execute(upgraded["dsn"], sql)


# --- 0026's downgrade ----------------------------------------------------------


def test_0026_downgrades_and_upgrades_again(server: str) -> None:
    """Down to 0025 drops what 0026 added and keeps every PII value and audit
    row; up again maps the PII values across afresh. Synchronous: the database
    is made with its own event loop, as the fixtures here do."""
    asyncio.run(_check_0026_downgrade(_database(server, "downgrade_0026")))


async def _check_0026_downgrade(dsn: str) -> None:
    _upgrade_to(BACKEND, dsn, "0025_keys_and_constraints")
    workspace = uuid.uuid4()
    await _execute(dsn, "INSERT INTO workspaces (workspace_id, name) VALUES (:w, 'W')", w=workspace)
    await _seed_pii(dsn, workspace)
    _upgrade_to(BACKEND, dsn, "head")
    # Use what 0026 added: a status change in the audit log, a classified column.
    await _execute(dsn, "INSERT INTO audit_event (audit_id, action, outcome, scope, workspace_id) "
                        "VALUES (:a, 'FIELD_STATUS_CHANGED', 'SUCCESS', 'workspace', :w)", a=uuid.uuid4(), w=workspace)
    before = await _fetch(dsn, "SELECT column_id, is_pii, pii_type FROM entity_columns ORDER BY column_id")

    result = _alembic(BACKEND, dsn, "downgrade", "0025_keys_and_constraints")
    assert result.returncode == 0, result.stderr[-3000:]
    assert await _fetch(dsn, "SELECT version_num FROM alembic_version") == [
        {"version_num": "0025_keys_and_constraints"}]
    tables = await _fetch(dsn, "SELECT table_name FROM information_schema.tables WHERE table_name IN "
                               "('field_attestations', 'classification_scales', 'classification_levels')")
    assert tables == []
    added = await _fetch(dsn, "SELECT column_name FROM information_schema.columns WHERE table_name IN "
                              "('entity_columns', 'model_entities') AND column_name IN ('business_name', "
                              "'permissible_values', 'unit', 'critical_data_element', 'authoritative_source', "
                              "'classification_level_id', 'business_owner', 'it_steward')")
    assert added == []
    assert await _fetch(dsn, "SELECT column_id, is_pii, pii_type FROM entity_columns ORDER BY column_id") == before
    audit = await _fetch(dsn, "SELECT action FROM audit_event")
    assert audit == [{"action": "FIELD_STATUS_CHANGED"}], "an audit row is never removed"

    _upgrade_to(BACKEND, dsn, "head")
    mapped = await _fetch(dsn, "SELECT count(*) AS n FROM field_attestations WHERE status = 'recorded'")
    assert mapped[0]["n"] == 3


# --- 0021's precondition ------------------------------------------------------


@pytest.fixture(scope="module")
def with_removed_action(server: str) -> str:
    dsn = _database(server, "removed_action")
    _upgrade_to(BACKEND, dsn, "0020_api_key_role_cap")
    asyncio.run(
        _execute(
            dsn,
            "INSERT INTO audit_event (audit_id, action, outcome) "
            "VALUES (:a, 'AUTH_LOGOUT', 'SUCCESS')",
            a=uuid.uuid4(),
        )
    )
    return dsn


async def _check_precondition_refuses(dsn: str, module: ModuleType) -> None:
    """The check, shared by the test and its negative control."""
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            with pytest.raises(RuntimeError, match="use an action this migration removes"):
                await conn.run_sync(module.assert_no_removed_actions)
    finally:
        await engine.dispose()


async def test_the_upgrade_refuses_a_removed_action_and_keeps_the_row(with_removed_action) -> None:
    await _check_precondition_refuses(with_removed_action, _load_0021())
    result = _alembic(BACKEND, with_removed_action, "upgrade", "head")
    assert result.returncode != 0
    assert "use an action this migration removes" in result.stdout + result.stderr
    rows = await _fetch(with_removed_action, "SELECT action FROM audit_event")
    assert rows == [{"action": "AUTH_LOGOUT"}], "the row was not left alone"
    version = await _fetch(with_removed_action, "SELECT version_num FROM alembic_version")
    assert version == [{"version_num": "0020_api_key_role_cap"}]


# --- ORM vs migrations ----------------------------------------------------------


def _drift(connection: sa.engine.Connection) -> list:
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    return [
        diff for diff in compare_metadata(context, Base.metadata)
        if not (isinstance(diff, tuple) and diff[0] == "remove_table"
                and getattr(diff[1], "name", None) == "alembic_version")
    ]


async def _check_no_drift(dsn: str) -> None:
    """The check, shared by the test and its negative control."""
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            differences = await conn.run_sync(_drift)
    finally:
        await engine.dispose()
    assert not differences, f"ORM and migrations disagree: {differences}"


def test_the_orm_matches_the_migrated_schema(server: str) -> None:
    dsn = _database(server, "drift")
    _upgrade_to(BACKEND, dsn, "head")
    asyncio.run(_check_no_drift(dsn))


# --- Negative controls ----------------------------------------------------------


async def test_negative_control_without_the_removed_actions_the_row_gets_through(
    with_removed_action, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_0021()
    # Not empty: an empty list renders `IN ()`, a syntax error, and the control
    # would fail for that reason instead of the one it is for.
    monkeypatch.setattr(module, "REMOVED", ("NOT_AN_ACTION",))
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        await _check_precondition_refuses(with_removed_action, module)


def test_negative_control_a_table_outside_the_orm_fails_the_drift_check(server: str) -> None:
    dsn = _database(server, "drift_control")
    _upgrade_to(BACKEND, dsn, "head")
    asyncio.run(_execute(dsn, "CREATE TABLE not_in_the_orm (id int)"))
    with pytest.raises(AssertionError, match="not_in_the_orm"):
        asyncio.run(_check_no_drift(dsn))
