"""The exported PostgreSQL DDL, applied to a real PostgreSQL, matches the catalog.

Sprint 8 Step 4a, item 1. Step 3's round trip checked the exported DDL by
importing it again, which proves ModelBox can read what it wrote, not that
PostgreSQL accepts it. Here each certified fixture (Oracle HR, Oracle CO,
Pagila, AdventureWorks) is imported, saved, reopened and exported as
PostgreSQL DDL, the DDL is **applied to the appliance's own PostgreSQL 16.15**,
and tables, columns, primary keys, foreign keys, CHECK constraints and table
and column descriptions are **counted from that database's catalog**
(`pg_class`, `pg_attribute`, `pg_constraint`, `pg_description`), then compared
with the original catalog manifest. As in Step 3, the expected shortfall is
computed from the named export gaps and must equal the actual shortfall
exactly. Partitions are excluded, as in Step 3.

Every statement is applied in its own transaction, so one failure cannot hide
another; any statement PostgreSQL refuses fails the test, with its error.

Runs where the suite has a PostgreSQL server (the CI job "Backend Pytest
(Postgres)", where ``MODELBOX_TEST_DATABASE_EXPECT=postgresql``). There it
cannot skip: a missing server fails. On the SQLite run it skips, saying why.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.models.metadata_store import Base
from app.schemas.data_model import ColumnSchema, EntitySchema, SynthesizedModel
from app.services import ddl_export
from app.services.ddl_import.importer import import_ddl
from app.services.dialect_types import KNOWN_TYPES, type_finding
from app.services.exporter_service import ExporterService
from tests._real_auth import real_client
from tests._test_db import DATABASE_ENV, make_test_engine
from tests.test_ddl_round_trip import (
    CERTIFIED,
    COMPARED,
    DDL,
    _differences,
    _expected_shortfall,
    _manifest_tables,
    _save_and_reopen,
)
from tests.test_export_dialect import check_it_lints_clean, exported_ddl, synthesize

ON_POSTGRES = os.environ.get("MODELBOX_TEST_DATABASE_EXPECT") == "postgresql"

pytestmark = pytest.mark.skipif(
    not ON_POSTGRES and not os.environ.get(DATABASE_ENV),
    reason="needs the PostgreSQL test server (the Backend Pytest (Postgres) job runs it)",
)


def test_the_postgres_job_has_its_server() -> None:
    """A skipped gate must be loud: where PostgreSQL is expected, it is present."""
    if ON_POSTGRES:
        assert os.environ.get(DATABASE_ENV, "").startswith("postgresql"), "no PostgreSQL test server"


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = make_test_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


@pytest_asyncio.fixture
async def target() -> AsyncIterator[AsyncEngine]:
    """An empty PostgreSQL database the exported DDL is applied to."""
    engine = make_test_engine()
    assert engine.dialect.name == "postgresql", "fixture sanity: this test applies DDL to PostgreSQL"
    yield engine
    await engine.dispose()


async def _apply(engine: AsyncEngine, statements: list[str]) -> list[str]:
    """Apply each statement in its own transaction; PostgreSQL's refusals, by statement."""
    refused: list[str] = []
    for statement in statements:
        try:
            async with engine.begin() as conn:
                await conn.exec_driver_sql(statement)
        except Exception as exc:  # noqa: BLE001 - every refusal is reported, whatever its class
            head = " ".join(statement.split())[:120]
            refused.append(f"{head}\n    -> {str(exc).splitlines()[0][:300]}")
    return refused


# Counted from PostgreSQL's own catalog, per ordinary table in the public schema.
_CATALOG_COUNTS = """
SELECT c.relname AS table_name,
  (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped)
    AS columns,
  (SELECT count(*) FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'p') AS primary_keys,
  (SELECT count(*) FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'f') AS foreign_keys,
  (SELECT count(*) FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'c') AS check_constraints,
  (SELECT count(*) FROM pg_description d WHERE d.objoid = c.oid AND d.classoid = 'pg_class'::regclass
     AND d.objsubid = 0 AND d.description <> '') AS table_descriptions,
  (SELECT count(*) FROM pg_description d WHERE d.objoid = c.oid AND d.classoid = 'pg_class'::regclass
     AND d.objsubid > 0 AND d.description <> '') AS column_descriptions
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r'
"""


async def _catalog(engine: AsyncEngine) -> dict[str, dict[str, int]]:
    async with engine.connect() as conn:
        rows = (await conn.exec_driver_sql(_CATALOG_COUNTS)).mappings().all()
    return {row["table_name"]: {kind: int(row[kind]) for kind in COMPARED} for row in rows}


async def _export(session: AsyncSession, dialect: str, stem: str) -> tuple[ddl_export.DdlExport, object]:
    imported = import_ddl((DDL / dialect / f"{stem}.sql").read_bytes(), dialect, f"{stem}.sql")
    assert imported.status == "reconciled" and imported.model is not None
    reopened = await _save_and_reopen(session, imported.model, dialect)
    return ExporterService(source_dialect=dialect).generate_ddl_export(reopened, "postgres"), reopened


@pytest.mark.parametrize(("dialect", "stem"), CERTIFIED, ids=[s for _, s in CERTIFIED])
async def test_postgresql_accepts_the_export_and_its_catalog_matches_the_manifest(
    session: AsyncSession, target: AsyncEngine, dialect: str, stem: str
) -> None:
    export, reopened = await _export(session, dialect, stem)
    refused = await _apply(target, export.statements)
    assert refused == [], f"PostgreSQL refused {len(refused)} statements:\n" + "\n".join(refused)
    catalog = _manifest_tables(dialect, stem)
    applied = await _catalog(target)
    assert _differences(catalog, applied) == _expected_shortfall(reopened, export.gaps)  # type: ignore[arg-type]


async def test_negative_control_an_invalid_export_makes_the_check_fail(
    session: AsyncSession, target: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the TINYINT substitution, AdventureWorks' DDL names a type
    PostgreSQL does not have, and applying it is refused (the tables referring
    to those are refused after them)."""
    monkeypatch.setitem(ddl_export._TYPE_GAPS, "postgres",
                        {k: v for k, v in ddl_export._TYPE_GAPS["postgres"].items() if k != "UTINYINT"})
    # Nor may the check of every type name catch it instead.
    monkeypatch.setattr(ddl_export, "unknown_type", lambda kind, dialect: None)
    export, _ = await _export(session, "tsql", "adventureworks")
    refused = await _apply(target, export.statements)
    assert refused, "the invalid export was accepted"
    assert any('type "utinyint" does not exist' in r.lower() for r in refused), refused[:3]


async def test_postgresql_accepts_a_synthesized_models_export_and_numbers_its_rows(
    session: AsyncSession, target: AsyncEngine
) -> None:
    """The file a synthesised PostgreSQL model exports, with no dialect named.

    Its ``BIGSERIAL`` key is a type Snowflake does not have, so reading the
    model as Snowflake refuses the export (the negative control in
    ``test_export_dialect``). The file is run whole, as a user would run it.
    """
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres")
        await check_it_lints_clean(made)
        body = await exported_ddl(made)
    await _run_file(target, body["files"]["model_postgres.sql"])
    async with target.begin() as conn:
        await conn.exec_driver_sql("INSERT INTO orders (note) VALUES ('a'), ('b')")
        rows = (await conn.exec_driver_sql("SELECT id, note FROM orders ORDER BY id")).all()
        column = (await conn.exec_driver_sql(
            "SELECT data_type, is_identity, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'orders' AND column_name = 'id'")).one()
    assert [tuple(row) for row in rows] == [(1, "a"), (2, "b")]
    assert tuple(column) == ("bigint", "YES", "NO")


# --- Types and defaults from another dialect -----------------------------------------


async def _run_file(engine: AsyncEngine, sql: str) -> None:
    """Run an exported file whole, as a user would."""
    async with engine.connect() as conn:
        raw = await conn.get_raw_connection()
        await raw.driver_connection.execute(sql)  # type: ignore[union-attr]


async def _check_snowflake_types_reach_postgresql(session: AsyncSession, target: AsyncEngine) -> None:
    """The check, shared by the test and its negative controls: a synthesised
    PostgreSQL model holding Snowflake's types exports a file PostgreSQL runs,
    and its columns have the types they were meant to."""
    model = SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[EntitySchema(entity_name="events", description="An event.", columns=[
            ColumnSchema(name="id", data_type="BIGSERIAL", is_primary_key=True, is_nullable=False,
                         description="Key."),
            ColumnSchema(name="happened", data_type="TIMESTAMP_TZ", default_value="SYSDATE()", description="When."),
            ColumnSchema(name="size", data_type="BYTEINT", description="How big."),
        ])],
        relationships=[],
    )
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres", model)
        body = await exported_ddl(made)
    await _run_file(target, body["files"]["model_postgres.sql"])
    async with target.connect() as conn:
        types = {row[0]: row[1] for row in await conn.exec_driver_sql(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'events'")}
    assert types == {"id": "bigint", "happened": "timestamp with time zone", "size": "integer"}, types
    assert body["gaps"] == []


async def test_postgresql_accepts_a_model_holding_snowflakes_types(
    session: AsyncSession, target: AsyncEngine
) -> None:
    await _check_snowflake_types_reach_postgresql(session, target)


async def test_negative_control_without_the_translation_the_types_are_lost(
    session: AsyncSession, target: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file still runs, because an unknown type is written as TEXT."""
    monkeypatch.setattr(ddl_export, "read_type", lambda data_type, dialect: data_type)
    with pytest.raises(AssertionError, match="'happened': 'text'"):
        await _check_snowflake_types_reach_postgresql(session, target)


async def test_negative_control_with_neither_rule_postgresql_refuses_the_file(
    session: AsyncSession, target: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ddl_export, "read_type", lambda data_type, dialect: data_type)
    monkeypatch.setattr(ddl_export, "unknown_type", lambda kind, dialect: None)
    with pytest.raises(Exception, match='type "timestamp_tz" does not exist'):
        await _check_snowflake_types_reach_postgresql(session, target)


async def test_the_postgresql_types_are_the_ones_postgresql_has(target: AsyncEngine) -> None:
    """`KNOWN_TYPES` against PostgreSQL's own catalog, in both directions."""
    known = sorted(name for name in KNOWN_TYPES["postgres"] if "SERIAL" not in name)  # shorthand, not types
    async with target.connect() as conn:
        for name in known:
            found = (await conn.exec_driver_sql(f"SELECT to_regtype('{name}') IS NOT NULL")).scalar_one()
            assert found, f"PostgreSQL has no type {name}"
        # Every base, range and multirange type but arrays and the server's internal pg_* ones.
        catalog = (await conn.exec_driver_sql(
            "SELECT quote_ident(typname) FROM pg_type WHERE typnamespace = 'pg_catalog'::regnamespace "
            "AND typtype IN ('b', 'r', 'm') AND typcategory <> 'A' "
            "AND (left(typname, 3) <> 'pg_' OR typname IN ('pg_lsn', 'pg_snapshot'))")).scalars().all()
    assert len(catalog) > 50
    flagged = {name: finding for name in catalog if (finding := type_finding(name, "postgres")) is not None}
    assert flagged == {}, f"PostgreSQL has these and the linter flags them: {flagged}"
