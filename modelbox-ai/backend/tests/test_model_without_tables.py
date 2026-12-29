"""A model with no tables is refused plainly where its tables are needed.

Deleting every table on the canvas and saving leaves such a model. Comparing it,
on either side, and exporting it need tables, so each answers 409 with a
sentence that names the model and what to do. Nothing was taken out, so no
export is in the audit trail.

Negative control: with a table in the model, the same requests succeed.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import AuditEvent
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests.test_export_audit import EXPORTS

DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2));"
#: Every export made from a model's tables, in each of its formats.
FROM_TABLES = [name for name, ((_, path), _) in EXPORTS.items() if "/model/{model_id}/export" in path]


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


def _client(session: AsyncSession) -> AsyncClient:
    client = real_client(session)
    # The client sees the response the server sends, a server error included.
    client._transport.raise_app_exceptions = False  # type: ignore[attr-defined]
    return client


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    member = await make_user(session, "member@example.com")
    workspace = await make_workspace(session, "W", {member: "MEMBER"})
    await session.commit()
    made: dict[str, str] = {}
    async with _client(session) as c:
        for name in ("full", "emptied"):
            answer = await c.post("/api/v1/import/ddl", params={"workspace_id": str(workspace.workspace_id)},
                                  data={"dialect": "postgres"}, headers=bearer(member),
                                  files={"file": (f"{name}.sql", DDL, "application/sql")})
            assert answer.status_code == 201, answer.text
            made[name] = answer.json()["model_id"]
            await c.patch(f"/api/v1/model/{made[name]}", json={"title": f"The {name} model"}, headers=bearer(member))
        saved = await c.put(f"/api/v1/model/{made['emptied']}/graph", headers=bearer(member),
                            json={"entities": [], "relationships": []})
        assert saved.status_code == 200, saved.text
        read = await c.get(f"/api/v1/model/{made['emptied']}", headers=bearer(member))
        assert read.json()["entities"] == [], "precondition: the model has no tables"
    return {"member": member, **made}


async def _export(session: AsyncSession, w: dict[str, Any], name: str, model: str) -> Response:
    (method, path), given = EXPORTS[name]
    async with _client(session) as c:
        sent = {"params": given} if method == "GET" else {"json": given}
        return await c.request(method, path.format(model_id=w[model]), headers=bearer(w["member"]), **sent)


async def _compare(session: AsyncSession, w: dict[str, Any], source: str, target: str) -> Response:
    async with _client(session) as c:
        return await c.post("/api/v1/model/diff", headers=bearer(w["member"]),
                            json={"source_model_id": w[source], "target_model_id": w[target], "dialect": "postgres"})


async def _exports_recorded(session: AsyncSession) -> int:
    session.expire_all()
    return len((await session.execute(
        select(AuditEvent).where(AuditEvent.action == "ARTIFACT_GENERATED"))).scalars().all())


def _check_refused(response: Response) -> None:
    assert response.status_code == 409, f"{response.status_code}: {response.text}"
    assert response.json()["detail"] == (
        "“The emptied model” has no tables, so it cannot be compared or exported. Add a table to it and save it, "
        "or choose another model.")


@pytest.mark.parametrize(("source", "target"), [("emptied", "full"), ("full", "emptied"), ("emptied", "emptied")])
async def test_comparing_a_model_with_no_tables_says_so(session, world, source: str, target: str) -> None:
    _check_refused(await _compare(session, world, source, target))
    assert await _exports_recorded(session) == 0


@pytest.mark.parametrize("name", FROM_TABLES)
async def test_exporting_a_model_with_no_tables_says_so(session, world, name: str) -> None:
    _check_refused(await _export(session, world, name, "emptied"))
    assert await _exports_recorded(session) == 0


async def test_negative_control_a_model_with_a_table_is_compared_and_exported(session, world) -> None:
    assert (await _compare(session, world, "full", "full")).status_code == 200
    for name in FROM_TABLES:
        assert (await _export(session, world, name, "full")).status_code == 200, name
    assert await _exports_recorded(session) == len(FROM_TABLES) + 1
