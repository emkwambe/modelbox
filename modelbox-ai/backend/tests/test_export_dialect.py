"""An export reads a model in the model's own dialect, as the linter does.

A model is synthesised for PostgreSQL with a ``BIGSERIAL`` key, a type Snowflake
does not have, so reading it as PostgreSQL and reading it as Snowflake give
different answers. It is linted and exported through the API by a member with a
real token. ``test_ddl_on_postgres`` applies the same exported file to a real
PostgreSQL.

Negative control: with the exporters reading every model as Snowflake, the model
still lints clean and each of those exports is refused.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import models as models_api
from app.models.metadata_store import DataModel, User
from app.schemas.data_model import (
    ColumnSchema,
    EntitySchema,
    SynthesizedModel,
    SynthesizeRequest,
)
from app.services.exporter_service import (
    _SQLGLOT_DIALECTS,
    ExporterService,
    export_dialect,
)
from app.services.sql_fragments import model_dialect
from app.services.synthesis_engine import SynthesisEngine
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

TARGETS = sorted(set(_SQLGLOT_DIALECTS.values()))
SERIALS = {"BIGSERIAL": "BIGINT", "SERIAL": "INT", "SMALLSERIAL": "SMALLINT"}


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for value in sqlite_session(monkeypatch):
        yield value


def _model(*columns: ColumnSchema, key: str = "BIGSERIAL") -> SynthesizedModel:
    return SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[EntitySchema(
            entity_name="orders", description="An order.",
            columns=[ColumnSchema(name="id", data_type=key, is_primary_key=True,
                                  is_nullable=False, description="Key."),
                     ColumnSchema(name="note", data_type="TEXT", description="A note."),
                     *columns],
        )],
        relationships=[],
    )


class _Gateway:
    def __init__(self, model: SynthesizedModel) -> None:
        self._model = model

    async def structured_completion(self, *_: Any, **__: Any) -> SynthesizedModel:
        return self._model


@dataclass
class Synthesized:
    """A synthesised model, and its owner's calls to the API."""

    client: AsyncClient
    user: User
    model_id: Any

    async def get(self, path: str = "", **params: Any) -> Response:
        return await self.client.get(f"/api/v1/model/{self.model_id}{path}", params=params,
                                     headers=bearer(self.user))

    async def seed(self, **body: Any) -> Response:
        return await self.client.post(f"/api/v1/model/{self.model_id}/export/synthetic-data",
                                      json={"row_count_per_entity": 2, **body}, headers=bearer(self.user))


async def synthesize(session: AsyncSession, client: AsyncClient, dialect: str,
                     model: SynthesizedModel | None = None) -> Synthesized:
    user = await make_user(session, "modeller@example.com")
    workspace = await make_workspace(session, "W", {user: "MEMBER"})
    engine = SynthesisEngine(session, _Gateway(model or _model()))  # type: ignore[arg-type]
    created = await engine.synthesize(SynthesizeRequest(
        content="orders", target_paradigm="3NF",  # type: ignore[arg-type]
        dialect=dialect, workspace_id=workspace.workspace_id))
    await session.commit()
    return Synthesized(client, user, created.model_id)


async def check_it_lints_clean(made: Synthesized) -> None:
    read = await made.get()
    assert read.status_code == 200, read.text
    issues = read.json()["validation"]["issues"]
    found = [i["message"] for i in issues if i["code"] in ("INVALID_DATA_TYPE", "INVALID_DEFAULT")]
    assert found == [], f"the linter raised {found}"


async def exported_ddl(made: Synthesized, **params: Any) -> dict[str, Any]:
    """The DDL export's response, for a caller that expects it to be accepted."""
    response = await made.get("/export", format="ddl", **params)
    assert response.status_code == 200, f"the export was refused: {response.text}"
    body: dict[str, Any] = response.json()
    return body


# --- A model that lints clean exports ----------------------------------------------


async def test_a_synthesized_postgresql_model_lints_clean_and_exports_as_postgresql(
    session: AsyncSession,
) -> None:
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres")
        await check_it_lints_clean(made)
        body = await exported_ddl(made)
        assert (body["dialect"], list(body["files"]), body["gaps"]) == ("postgres", ["model_postgres.sql"], [])
        assert "id BIGINT GENERATED BY DEFAULT AS IDENTITY" in body["files"]["model_postgres.sql"]

        dbt = await made.get("/export", format="dbt")
        assert dbt.status_code == 200, dbt.text
        assert dbt.json()["dialect"] == "postgres"
        assert "cast(id as BIGINT)" in dbt.json()["files"]["models/staging/stg_orders.sql"]

        for export_format, path, text in (("ddl", "model_postgres.sql", "GENERATED BY DEFAULT"),
                                          ("dbt", "models/staging/stg_orders.sql", "cast(id as BIGINT)")):
            zipped = await made.get("/export/zip", format=export_format)
            assert zipped.status_code == 200, zipped.text
            with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
                assert text in archive.read(path).decode()

        for seed_format in ("sql_insert", "csv"):
            seed = await made.seed(format=seed_format)
            assert seed.status_code == 200, seed.text
            assert (seed.json()["dialect"], seed.json()["rows_skipped"]) == ("postgres", {})


@pytest.mark.parametrize(("path", "export_format"), [
    ("/export", "ddl"), ("/export", "dbt"), ("/export/zip", "ddl"), ("/export/zip", "dbt")])
async def test_negative_control_reading_the_model_as_snowflake_refuses_the_export(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, path: str, export_format: str
) -> None:
    monkeypatch.setattr(models_api, "model_dialect", lambda model: "snowflake")
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres")
        await check_it_lints_clean(made)
        refused = await made.get(path, format=export_format)
        assert refused.status_code == 400, refused.text
        assert "'BIGSERIAL' is not a single snowflake type" in refused.json()["detail"]


# --- What an export is written in ----------------------------------------------------


async def test_a_dialect_chosen_at_export_overrides_the_models(session: AsyncSession) -> None:
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres")
        body = await exported_ddl(made, dialect="snowflake")
        assert (body["dialect"], list(body["files"])) == ("snowflake", ["model_snowflake.sql"])
        assert "id BIGINT NOT NULL" in body["files"]["model_snowflake.sql"]
        assert [g["kind"] for g in body["gaps"]] == ["identity"]
        dbt = await made.get("/export", format="dbt", dialect="duckdb")
        assert dbt.json()["dialect"] == "duckdb"
        assert (await made.seed(dialect="duckdb")).json()["dialect"] == "duckdb"


@pytest.mark.parametrize(
    ("made_for", "offered", "ddl", "seed"),
    [("snowflake", "snowflake", "snowflake", "snowflake"), ("duckdb", "duckdb", "duckdb", "duckdb"),
     # The name introspection gives a PostgreSQL model.
     ("postgresql", "postgres", "postgres", "postgres"),
     # Not an export target: the defaults are what they were.
     ("oracle", None, "snowflake", "postgres")],
)
async def test_an_export_that_names_no_dialect_is_written_in_the_models(
    session: AsyncSession, made_for: str, offered: str | None, ddl: str, seed: str
) -> None:
    async with real_client(session) as client:
        made = await synthesize(session, client, made_for, _model(key="INTEGER"))
        assert (await made.get()).json()["export_dialect"] == offered
        assert (await exported_ddl(made))["dialect"] == ddl
        assert (await made.get("/export", format="dbt")).json()["dialect"] == ddl
        assert (await made.seed()).json()["dialect"] == seed


# --- The dialect a model is read in --------------------------------------------------


@pytest.mark.parametrize(
    ("import_report", "target_dialect", "read_in"),
    [(None, "postgres", "postgres"), (None, "postgresql", "postgres"), (None, "mysql", "mysql"),
     (None, "no-such-database", "snowflake"), ({"dialect": "oracle"}, "oracle", "oracle"),
     ({"dialect": "tsql"}, "postgres", "tsql")],
)
def test_a_model_is_read_in_the_dialect_it_is_written_in(
    import_report: dict[str, str] | None, target_dialect: str, read_in: str
) -> None:
    model = SimpleNamespace(import_report=import_report, target_dialect=target_dialect)
    assert model_dialect(model) == read_in  # type: ignore[arg-type]
    assert ExporterService(source_dialect=read_in)._source_dialect == read_in


async def test_an_imported_model_lints_and_exports_alike_after_its_dialect_is_changed(
    session: AsyncSession,
) -> None:
    """Changing ``target_dialect`` does not rewrite the types the file declared,
    so both still read them as PostgreSQL, and only what is written changes."""
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres")
        row = await session.get(DataModel, made.model_id)
        assert row is not None
        row.import_report = {"dialect": "postgres"}
        await session.commit()
        patched = await client.patch(f"/api/v1/model/{made.model_id}", json={"target_dialect": "snowflake"},
                                     headers=bearer(made.user))
        assert patched.status_code == 200, patched.text
        await check_it_lints_clean(made)
        assert (await exported_ddl(made))["dialect"] == "snowflake"


# --- What reading a model in its own dialect must not lose ---------------------------


@pytest.mark.parametrize("target", TARGETS)
def test_a_serial_column_is_an_identity_or_a_named_gap_and_never_a_cast(target: str) -> None:
    columns = [ColumnSchema(name=f"n_{name.lower()}", data_type=name, is_nullable=False, description="")
               for name in SERIALS]
    exporter = ExporterService(source_dialect="postgres")
    ddl = exporter.generate_ddl_export(_model(*columns), target)
    statements = "\n".join(ddl.statements)
    assert "SERIAL" not in statements.upper().replace("N_BIGSERIAL", "").replace(
        "N_SMALLSERIAL", "").replace("N_SERIAL", ""), statements
    gaps = [g.detail.split()[0] for g in ddl.gaps if g.kind == "identity"]
    if target in ("postgres", "redshift"):
        assert statements.count("IDENTITY") == 4 and gaps == []
    else:
        assert gaps == ["id", *(c.name for c in columns)]
    staging = exporter.generate_dbt_project(_model(*columns), dialect=target)["models/staging/stg_orders.sql"]
    assert " as BIGSERIAL" not in staging and "SERIAL)" not in staging, staging


def test_a_nullable_clickhouse_column_stays_nullable() -> None:
    model = _model(
        ColumnSchema(name="placed", data_type="DateTime", is_nullable=False, description=""),
        ColumnSchema(name="tags", data_type="Array(String)", description=""),
        ColumnSchema(name="region", data_type="LowCardinality(String)", description=""),
        ColumnSchema(name="total", data_type="Nullable(Float64)", description=""),
        key="UInt64")
    exporter = ExporterService(source_dialect="clickhouse")
    ddl = exporter.generate_ddl(model, "clickhouse")
    for line in ("id UInt64 NOT NULL", "note Nullable(String)", "placed DateTime NOT NULL", "tags Array(String)",
                 "region LowCardinality(String)", "total Nullable(Float64)"):
        assert f"  {line},\n" in ddl, f"{line!r} is not in:\n{ddl}"
    staging = exporter.generate_dbt_project(model, dialect="clickhouse")["models/staging/stg_orders.sql"]
    assert "cast(note as Nullable(String))" in staging


# --- The exports that take no dialect --------------------------------------------------


async def test_the_exports_that_take_no_dialect_accept_the_model(session: AsyncSession) -> None:
    async with real_client(session) as client:
        made = await synthesize(session, client, "postgres")
        avro = await made.get("/export/contract", format="avro")
        assert avro.status_code == 200, avro.text
        (schema,) = avro.json()["files"].values()
        assert json.loads(schema)["fields"][0]["type"] == "long"
        for path, params in (("/export/contract", {"format": "opendatacontract"}),
                             ("/export/contract", {"format": "protobuf"}),
                             ("/export/semantic", {"engine": "cube"}), ("/export/semantic", {"engine": "lookml"}),
                             ("/export/semantic", {"engine": "metricflow"}), ("/export/dictionary", {}),
                             ("/export", {"format": "cube"})):
            response = await made.get(path, **params)
            assert response.status_code == 200, f"{path} {params}: {response.text}"


def test_every_export_target_is_its_own_export_dialect() -> None:
    assert {export_dialect(t) for t in TARGETS} == set(TARGETS)
    assert [export_dialect(d) for d in ("oracle", "tsql", "mysql", "")] == [None] * 4
