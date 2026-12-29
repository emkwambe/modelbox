"""What is read from a connected database, and what leaves in a prompt or an export.

Three lists, each pinned so that an addition fails here until someone reads it:

* every statement each connector sends, recorded by a driver double, and what
  each one reads: a catalog, never a table;
* every place that can open a client's database or ask a provider;
* every export, taken from a model whose file also held rows, and the drift
  report on a file that holds rows.

Text that a person gives to a draft, a transform or the tutor is checked for rows
before it is sent. ``test_row_guard.py`` drives that check, and its limit.
"""

from __future__ import annotations

import ast
import io
import re
import sys
import types
import zipfile
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import sqlglot
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp

from app.api.v1.route_policy import ROUTE_POLICY
from app.models.metadata_store import Base
from app.schemas.data_model import (
    GraphUpdateRequest,
    SocraticStepRequest,
    SynthesizeRequest,
    TransformParadigmRequest,
)
from app.services.ddl_import.importer import import_ddl
from app.services.introspection import IntrospectionService
from app.services.paradigm_translator import ParadigmTranslator
from app.services.synthesis_engine import SynthesisEngine
from app.services.trainer_service import TrainerService
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

APP = Path(__file__).resolve().parents[1] / "app"

#: In a row of the files below, and in nothing else.
ROW = "Quillfeather"
#: In a definition of the files below.
LITERAL = "Definitional"

DUMP = (
    f"CREATE TABLE member (member_no INT PRIMARY KEY, name VARCHAR(40) DEFAULT '{LITERAL}', joined DATE);\n"
    f"COMMENT ON TABLE member IS '{LITERAL} text';\n"
    f"INSERT INTO member VALUES (71190437, '{ROW}', '2020-01-01');\n"
    "CREATE TABLE loan (loan_no INT PRIMARY KEY, member_no INT REFERENCES member (member_no), amount NUMERIC(12,2));\n"
)
DEPLOYED = DUMP.replace("VARCHAR(40)", "VARCHAR(60)")


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


# ---------------------------------------------------------------------------
# A connected database: every statement, as the driver was given it
# ---------------------------------------------------------------------------
_COLUMN = {"table_name": "member", "column_name": "name", "data_type": "text", "column_type": "text",
           "ordinal_position": 1, "is_nullable": "YES", "column_default": None}


class _Database:
    """A driver double for all four engines: it records each statement, and describes one table."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def answer(self, sql: str) -> list[dict[str, Any]]:
        self.sent.append(sql)
        lowered = sql.lower()
        if "join" in lowered:
            return []
        if re.search(r"information_schema\.tables\b", lowered):
            return [{"table_name": "member"}]
        return [_COLUMN] if re.search(r"information_schema\.columns\b", lowered) else []


class _AsyncConnection:
    """asyncpg's connection, and aiomysql's connection and cursor."""

    def __init__(self, database: _Database) -> None:
        self._database = database
        self._rows: list[dict[str, Any]] = []

    async def fetch(self, sql: str, *_: Any) -> list[dict[str, Any]]:
        return self._database.answer(sql)

    async def cursor(self, *_: Any) -> _AsyncConnection:
        return self

    async def execute(self, sql: str, *_: Any) -> None:
        self._rows = self._database.answer(sql)

    async def fetchall(self) -> list[dict[str, Any]]:
        return self._rows


class _PostgresConnection(_AsyncConnection):
    async def close(self) -> None:
        return None


class _MySQLConnection(_AsyncConnection):
    def close(self) -> None:
        return None


class _SyncConnection:
    """Snowflake's connection and cursor, and BigQuery's client and job."""

    def __init__(self, database: _Database) -> None:
        self._database = database
        self._rows: list[dict[str, Any]] = []

    def cursor(self, *_: Any) -> _SyncConnection:
        return self

    def execute(self, sql: str, *_: Any) -> None:
        self._rows = self._database.answer(sql)

    def query(self, sql: str) -> _SyncConnection:
        self.execute(sql)
        return self

    def result(self) -> list[dict[str, Any]]:
        return self._rows

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self._rows)

    def close(self) -> None:
        return None


def _module(monkeypatch: pytest.MonkeyPatch, name: str, **attributes: Any) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    return module


async def _sent_by(engine: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What introspecting one schema on ``engine`` sends to the database."""
    database = _Database()
    if engine == "postgres":
        async def connect(*_: Any, **__: Any) -> _PostgresConnection:
            return _PostgresConnection(database)

        monkeypatch.setattr("asyncpg.connect", connect)
        model = await IntrospectionService.introspect_postgresql("postgresql://db/core", "core")
    elif engine == "mysql":
        async def connect_mysql(**_: Any) -> _MySQLConnection:
            return _MySQLConnection(database)

        _module(monkeypatch, "aiomysql", connect=connect_mysql, DictCursor=object)
        model = await IntrospectionService.introspect_mysql("mysql://db/core", "core")
    elif engine == "snowflake":
        connector = _module(monkeypatch, "snowflake.connector", DictCursor=object,
                            connect=lambda **_: _SyncConnection(database))
        _module(monkeypatch, "snowflake", connector=connector)
        model = await IntrospectionService.introspect_snowflake("snowflake://account/CORE", "CORE")
    else:
        bigquery = _module(monkeypatch, "google.cloud.bigquery", Client=lambda **_: _SyncConnection(database))
        credentials = types.SimpleNamespace(from_service_account_info=lambda info: info)
        account = _module(monkeypatch, "google.oauth2.service_account", Credentials=credentials)
        cloud = _module(monkeypatch, "google.cloud", bigquery=bigquery)
        oauth2 = _module(monkeypatch, "google.oauth2", service_account=account)
        _module(monkeypatch, "google", cloud=cloud, oauth2=oauth2)
        model = await IntrospectionService.introspect_bigquery('{"project_id": "acme-models"}', "core")
    assert [e.entity_name for e in model.entities] == ["member"], "precondition: the double was read"
    return database.sent


def _not_a_catalog(engine: str, statements: list[str]) -> list[str]:
    """Whatever a statement reads that is not a catalog, by parsing it. Unparsed, it is reported whole."""
    found: list[str] = []
    for sql in statements:
        if re.fullmatch(r"SHOW (UNIQUE|PRIMARY|IMPORTED) KEYS IN SCHEMA \w+", sql):
            continue
        read = sqlglot.parse_one(sql.replace("%s", "'x'"), read=engine)
        tables = [".".join(part.name for part in t.parts).lower() for t in read.find_all(exp.Table)]
        if not isinstance(read, exp.Select) or not tables:
            found.append(sql)
        found += [t for t in tables if not re.fullmatch(r"(?:[\w-]+\.[\w-]+\.)?information_schema\.\w+", t)]
    return found


@pytest.mark.parametrize(("engine", "statements"), [("postgres", 6), ("snowflake", 5), ("bigquery", 3), ("mysql", 7)])
async def test_every_statement_a_connector_sends_reads_the_catalog(
    engine: str, statements: int, monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = await _sent_by(engine, monkeypatch)
    assert len(sent) == statements, "a statement was added or removed: read it, then change the count"
    assert _not_a_catalog(engine, sent) == []


def test_negative_control_a_statement_that_reads_a_table_is_found() -> None:
    assert _not_a_catalog("postgres", ["SELECT name FROM information_schema.tables, member"]) == ["member"]
    assert _not_a_catalog("mysql", ["SELECT * FROM core.member WHERE a = %s"]) == ["core.member"]
    assert _not_a_catalog("snowflake", ["SHOW PRIMARY KEYS IN SCHEMA CORE", "SELECT 1"]) == ["SELECT 1"]


def _where(wanted: set[str], *, imports: bool) -> dict[str, Counter[str]]:
    """The modules of the application that import, or that call by attribute, any of ``wanted``."""
    found: dict[str, Counter[str]] = {}
    for path in APP.rglob("*.py"):
        names: list[str] = []
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if imports and isinstance(node, ast.Import):
                names += [alias.name.split(".")[0] for alias in node.names]
            elif imports and isinstance(node, ast.ImportFrom):
                names += [(node.module or "").split(".")[0], *(alias.name for alias in node.names)]
            elif not imports and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                names.append(node.func.attr)
        if used := Counter(n for n in names if n in wanted):
            found[path.relative_to(APP).as_posix()] = used
    return found


def test_only_the_connector_route_reads_a_clients_database() -> None:
    """The drift report is not on the list: it is given a file."""
    drivers = {"asyncpg", "aiomysql", "snowflake", "google", "psycopg", "psycopg2", "pyodbc", "pymssql", "pymysql",
               "oracledb", "duckdb", "sqlite3", "create_engine", "create_async_engine"}
    # The other three connect to the appliance's own database.
    assert set(_where(drivers, imports=True)) == {
        "services/introspection.py", "db_bootstrap.py", "core/database.py", "worker.py"}
    readers = {n for n in vars(IntrospectionService) if n.startswith("introspect_")}
    assert len(readers) == 4, readers
    assert set(_where(readers, imports=False)) == {"api/v1/endpoints/connectors.py"}


# ---------------------------------------------------------------------------
# What a prompt holds
# ---------------------------------------------------------------------------
class _Gateway:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def structured_completion(self, *, prompt: str, **_: Any) -> None:
        self.prompts.append(prompt)


def test_a_provider_is_asked_from_four_places() -> None:
    assert _where({"structured_completion"}, imports=False) == {
        "services/synthesis_engine.py": Counter(structured_completion=2),  # A draft, and its one repair.
        "services/paradigm_translator.py": Counter(structured_completion=1),
        "services/trainer_service.py": Counter(structured_completion=1),
    }


async def test_a_prompt_about_a_model_holds_its_names_and_no_literal() -> None:
    model = import_ddl(DUMP.encode(), "postgres", "dump.sql").model
    assert model is not None and LITERAL in model.model_dump_json(), "precondition: the model holds a literal"
    transform = ParadigmTranslator._build_prompt(model, TransformParadigmRequest(target_paradigm="KIMBALL"))
    gateway: Any = _Gateway()
    no_session: Any = None
    await TrainerService(no_session, gateway).socratic_step(SocraticStepRequest(
        assignment_id="00000000-0000-0000-0000-000000000001",
        current_graph=GraphUpdateRequest(entities=model.entities, relationships=model.relationships)))
    for prompt in (transform, *gateway.prompts):
        assert "member" in prompt, "precondition: the model is in the prompt"
        assert LITERAL not in prompt and ROW not in prompt
    assert len(gateway.prompts) == 1


def test_text_a_person_gives_is_checked_for_rows_wherever_a_provider_is_asked() -> None:
    """A prompt holds a person's text as it was given, so each place that asks
    a provider has the text checked first, and a job is checked before it is
    stored (``test_row_guard.py`` drives them)."""
    draft = SynthesisEngine._build_prompt(SynthesizeRequest(source_type="raw_ddl", content=DUMP))
    assert DUMP in draft, "precondition: nothing is taken out of the text"
    assert _where({"refuse_rows"}, imports=False) == {
        "services/job_service.py": Counter(refuse_rows=1),
        "services/synthesis_engine.py": Counter(refuse_rows=1),
        "services/paradigm_translator.py": Counter(refuse_rows=1),
        "services/trainer_service.py": Counter(refuse_rows=1),
    }
    # What makes a draft's prompt is reached only past that check. Other classes
    # have a ``build_graph`` too, so this looks where the engine is named.
    engine_users = {p.relative_to(APP).as_posix() for p in APP.rglob("*.py")
                    if "SynthesisEngine" in p.read_text(encoding="utf-8")}
    assert "api/v1/endpoints/models.py" in engine_users, "precondition: a user of the engine is found"
    calls = _where({"build_graph"}, imports=False)
    assert {name: calls[name] for name in engine_users & set(calls)} == {
        "services/synthesis_engine.py": Counter(build_graph=1)}


# ---------------------------------------------------------------------------
# What an export holds
# ---------------------------------------------------------------------------
#: Files a person can take away that are not made from a model, or are only a status.
_NOT_FROM_A_MODEL = {
    "/api/v1/export/status",
    "/api/v1/decisions/{decision_id}/export",
    "/api/v1/workspaces/{workspace_id}/decisions/export",
    "/api/v1/audit/appliance-export",
}


def _text(response: Any) -> str:
    if response.headers["content-type"] != "application/zip":
        return str(response.text)
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return "\n".join(archive.read(name).decode("utf-8") for name in archive.namelist())


async def test_no_export_or_report_holds_a_value_of_a_row(session: AsyncSession) -> None:
    owner = await make_user(session, "owner@example.com")
    ws = await make_workspace(session, "W", {owner: "ADMIN"})
    await session.commit()
    taken: dict[str, str] = {}
    async with real_client(session) as c:
        async def ask(method: str, route: str, note: str = "", **kwargs: Any) -> Any:
            url = route.format(model_id=models[0] if models else "", document_id=document)
            answer = await c.request(method, url, headers=bearer(owner), **kwargs)
            assert answer.status_code in (200, 201), f"{route} {note}: {answer.text}"
            taken[f"{route} {note}"] = _text(answer)
            return answer

        def upload(ddl: str) -> dict[str, Any]:
            return {"file": ("dump.sql", ddl.encode(), "application/sql")}

        workspace = {"workspace_id": str(ws.workspace_id)}
        models: list[str] = []
        document = ""
        for ddl in (DUMP, DEPLOYED):
            made = await ask("POST", "/api/v1/import/ddl", params=workspace,
                             data={"dialect": "postgres"}, files=upload(ddl))
            models.append(made.json()["model_id"])

        model = "/api/v1/model/{model_id}"
        for route, name, values in (
            (f"{model}/export", "format", ("ddl", "dbt", "cube")),
            (f"{model}/export/zip", "format", ("ddl", "dbt", "cube")),
            (f"{model}/export/contract", "format", ("opendatacontract", "avro", "protobuf")),
            (f"{model}/export/semantic", "engine", ("cube", "lookml", "metricflow")),
            (f"{model}/export/dictionary", "format", ("markdown", "html", "json", "csv")),
            (f"{model}/import-report", "format", ("markdown", "json")),
        ):
            for value in values:
                await ask("GET", route, value, params={name: value})
        for value in ("sql_insert", "csv"):
            await ask("POST", f"{model}/export/synthetic-data", value, json={"format": value})
        for value in ("markdown", "html", "json"):
            await ask("POST", f"{model}/drift", value, data={"dialect": "postgres", "format": value},
                      files=upload(DEPLOYED))
        await ask("POST", "/api/v1/model/diff",
                  json={"source_model_id": models[0], "target_model_id": models[1]})
        mapping = await ask("POST", f"{model}/mappings", json={"source_model_id": models[1], "title": "T"})
        document = mapping.json()["document"]["document_id"]
        for value in ("csv", "markdown", "html", "json"):
            await ask("GET", "/api/v1/mappings/{document_id}/export", value, params={"format": value})
        await ask("GET", "/api/v1/audit/export", params=workspace)

    exports = {path for _, path in ROUTE_POLICY if re.search(r"export|report|/drift$|/diff$", path)}
    assert exports - _NOT_FROM_A_MODEL == {
        key.split(" ")[0] for key in taken} - {"/api/v1/import/ddl", f"{model}/mappings"}, "an export is not tested"
    assert LITERAL in taken["/api/v1/model/{model_id}/export ddl"], "precondition: a definition's literal is exported"
    assert "VARCHAR(60)" in taken["/api/v1/model/{model_id}/drift json"], "precondition: the deployed file was read"
    assert [key for key, body in taken.items() if ROW in body or "71190437" in body] == []

    stored = {t: str((await session.execute(text(f'SELECT * FROM "{t}"'))).all()) for t in Base.metadata.tables}
    assert LITERAL in "".join(stored.values()), "precondition: the rows of the database were read"
    assert [t for t, rows in stored.items() if ROW in rows or "71190437" in rows] == []
