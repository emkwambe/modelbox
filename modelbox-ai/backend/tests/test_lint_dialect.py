"""The linter checks types and defaults against the model's own dialect.

BIGSERIAL is a PostgreSQL type and not a Snowflake one, so a PostgreSQL model
using it is the case where reading the model's dialect and reading the default
give different answers. It is saved and read back through the API, by a member
with a real token, and synthesised and transformed through their services.

Negative controls: the same model linted as Snowflake raises the finding, and so
does the API when the linter ignores the dialect it is given.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import DataModel
from app.schemas.data_model import (
    ColumnSchema,
    EntitySchema,
    SynthesizedModel,
    SynthesizeRequest,
    TransformParadigmRequest,
    ValidationReport,
)
from app.services import graph_engine
from app.services.graph_engine import GraphEngine
from app.services.paradigm_translator import ParadigmTranslator, TransformLintError
from app.services.sql_fragments import (
    DEFAULT_DIALECT,
    data_type_problem,
    default_problem,
    lint_dialect,
)
from app.services.synthesis_engine import SynthesisEngine
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

_DIALECT_CODES = {"INVALID_DATA_TYPE", "INVALID_DEFAULT"}


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for value in sqlite_session(monkeypatch):
        yield value


def _model() -> SynthesizedModel:
    return SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[EntitySchema(
            entity_name="orders", description="An order.",
            columns=[ColumnSchema(name="id", data_type="BIGSERIAL", is_primary_key=True,
                                  is_nullable=False, description="Key.")],
        )],
        relationships=[],
    )


def _check_no_dialect_finding(report: ValidationReport | dict[str, Any]) -> None:
    """The check, shared by the tests and the negative controls."""
    issues = ValidationReport.model_validate(report).issues
    found = [i.message for i in issues if i.code in _DIALECT_CODES]
    assert found == [], f"the linter raised {found}"


class _Gateway:
    async def structured_completion(self, *_: Any, **__: Any) -> SynthesizedModel:
        return _model()


# --- The linter itself ---------------------------------------------------------


@pytest.mark.parametrize("dialect", ["postgres", "postgresql", "PostgreSQL"])
def test_a_postgresql_model_with_bigserial_raises_no_dialect_finding(dialect: str) -> None:
    model = _model()
    _check_no_dialect_finding(GraphEngine().validate(model.entities, model.relationships, dialect=dialect))


def test_negative_control_the_snowflake_default_raises_it() -> None:
    model = _model()
    with pytest.raises(AssertionError, match="'BIGSERIAL' is not a single snowflake type"):
        _check_no_dialect_finding(GraphEngine().validate(model.entities, model.relationships))


@pytest.mark.parametrize(
    ("name", "expected"),
    [("snowflake", "snowflake"), ("postgresql", "postgres"), ("sqlserver", "tsql"), ("mysql", "mysql"),
     ("Databricks", "databricks"), ("no-such-database", DEFAULT_DIALECT), ("", DEFAULT_DIALECT)],
)
def test_a_models_dialect_name_is_read_and_an_unknown_one_is_the_default(name: str, expected: str) -> None:
    assert lint_dialect(name) == expected


@pytest.mark.parametrize(
    "dialect", ["snowflake", "postgres", "mysql", "bigquery", "databricks", "redshift", "duckdb", "clickhouse",
                "oracle", "tsql"])
def test_every_dialect_still_refuses_a_fragment_that_is_more_than_one(dialect: str) -> None:
    """Choosing the grammar must not loosen what the check is for."""
    for data_type in ("INT); DROP TABLE x; --", "INT -- note", "INT DEFAULT 1", "INT) FROM t"):
        assert data_type_problem(data_type, dialect), f"{dialect} accepted the type {data_type!r}"
    for default in ("0; DROP TABLE x", "(SELECT 1)", "1 AS a", "1, 2"):
        assert default_problem(default, dialect), f"{dialect} accepted the default {default!r}"


# --- Every path that lints a model -------------------------------------------------


async def _saved_and_read(session: AsyncSession) -> list[dict[str, Any]]:
    """The reports from saving a PostgreSQL model's graph and from reading it back."""
    user = await make_user(session, "modeller@example.com")
    workspace = await make_workspace(session, "W", {user: "MEMBER"})
    model = DataModel(workspace_id=workspace.workspace_id, title="Orders", target_dialect="postgres")
    session.add(model)
    await session.commit()
    graph = _model().model_dump(mode="json", by_alias=True, include={"entities", "relationships"})
    async with real_client(session) as client:
        saved = await client.put(f"/api/v1/model/{model.model_id}/graph", json=graph, headers=bearer(user))
        assert saved.status_code == 200, saved.text
        read = await client.get(f"/api/v1/model/{model.model_id}", headers=bearer(user))
        assert read.status_code == 200, read.text
    return [saved.json(), read.json()["validation"]]


async def test_saving_and_reading_a_postgresql_model_raise_no_dialect_finding(session: AsyncSession) -> None:
    for report in await _saved_and_read(session):
        _check_no_dialect_finding(report)


async def test_negative_control_a_linter_that_ignores_the_dialect_raises_it(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graph_engine, "lint_dialect", lambda name: DEFAULT_DIALECT)
    for report in await _saved_and_read(session):
        with pytest.raises(AssertionError, match="not a single snowflake type"):
            _check_no_dialect_finding(report)


async def test_synthesis_and_transformation_lint_in_the_models_dialect(session: AsyncSession) -> None:
    user = await make_user(session, "modeller@example.com")
    workspace = await make_workspace(session, "W", {user: "MEMBER"})
    request = {"content": "orders", "target_paradigm": "3NF", "workspace_id": workspace.workspace_id}
    engine = SynthesisEngine(session, _Gateway())  # type: ignore[arg-type]
    created = await engine.synthesize(SynthesizeRequest(**request, dialect="postgres"))
    _check_no_dialect_finding(created.validation)

    transform = TransformParadigmRequest(target_paradigm="KIMBALL")  # type: ignore[arg-type]
    translator = ParadigmTranslator(session, _Gateway())  # type: ignore[arg-type]
    assert await translator.transform(created.model_id, transform) is not None

    # Control: the same graph in a Snowflake model is refused.
    snowflake = await engine.synthesize(SynthesizeRequest(**request, dialect="snowflake"))
    with pytest.raises(TransformLintError):
        await translator.transform(snowflake.model_id, transform)
