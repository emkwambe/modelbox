"""Who exported what: every export route writes one audit event, over HTTP with real credentials.

The routes are read from ``route_policy.py``, which ``test_route_policy.py``
holds to the application's own, so a new export route fails here until it is
driven and audited.

A decision export and an audit trail export are recorded in the request's own
session, which commits before the response is sent: a file that could not be
recorded is not delivered.

Negative controls: with ``add_export`` doing nothing, the check names the four
routes that rely on it; and with the event kept out of the request's session, a
refused event no longer stops the file.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.api.v1.route_policy import ROUTE_POLICY
from app.models.metadata_store import AuditEvent, WorkspaceMember
from app.services import audit_log
from tests._real_auth import bearer, make_user, real_client, sqlite_session

_V1 = "/api/v1"
DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2));"

#: How each export route is called: the query, or the body of a POST.
CALLS: dict[tuple[str, str], dict[str, Any]] = {
    ("GET", f"{_V1}/model/{{model_id}}/export"): {"format": "ddl"},
    ("GET", f"{_V1}/model/{{model_id}}/export/zip"): {"format": "dbt"},
    ("GET", f"{_V1}/model/{{model_id}}/export/contract"): {"format": "avro"},
    ("GET", f"{_V1}/model/{{model_id}}/export/semantic"): {"engine": "cube"},
    ("GET", f"{_V1}/model/{{model_id}}/export/dictionary"): {"format": "csv"},
    ("POST", f"{_V1}/model/{{model_id}}/export/synthetic-data"): {"format": "csv", "row_count_per_entity": 1},
    ("GET", f"{_V1}/mappings/{{document_id}}/export"): {"format": "csv"},
    ("GET", f"{_V1}/workspaces/{{workspace_id}}/decisions/export"): {"scope": "open", "format": "json"},
    ("GET", f"{_V1}/decisions/{{decision_id}}/export"): {},
    ("GET", f"{_V1}/audit/export"): {"workspace_id": "{workspace_id}"},
    ("GET", f"{_V1}/audit/appliance-export"): {},
}
#: The routes whose event is written by ``audit_log.add_export``.
RECORDS = [key for key in CALLS if "/audit/" in key[1] or "decision" in key[1]]


def _export_routes() -> set[tuple[str, str]]:
    """Every route that hands over a file. ``/export/status`` describes the build and exports nothing."""
    return {key for key in ROUTE_POLICY
            if any(part in ("export", "appliance-export") for part in key[1].split("/"))
            and key[1] != f"{_V1}/export/status"}


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    """The appliance owner, and a workspace of theirs with a model, a mapping and a decision."""
    owner = await cli.create_owner(session, "owner@example.com", "a-long-enough-password", "Org")
    viewer = await make_user(session, "viewer@example.com")
    workspace = (await session.execute(select(WorkspaceMember.workspace_id))).scalar_one()
    session.add(WorkspaceMember(workspace_id=workspace, user_id=viewer.user_id, role="VIEWER"))
    await session.commit()
    async with real_client(session) as c:
        async def post(path: str, **kwargs: Any) -> Any:
            response = await c.post(f"{_V1}{path}", headers=bearer(owner), **kwargs)
            assert response.status_code == 201, response.text
            return response.json()

        model = (await post("/import/ddl", params={"workspace_id": str(workspace)}, data={"dialect": "postgres"},
                            files={"file": ("m.sql", DDL, "application/sql")}))["model_id"]
        mapping = (await post(f"/model/{model}/mappings", json={"source_model_id": model, "title": "M"}))["document"]
        decision = await post(f"/workspaces/{workspace}/decisions", json={"question": "What is an order?"})
    await session.commit()
    return {"owner": owner, "viewer": viewer, "ids": {
        "workspace_id": str(workspace), "model_id": model, "document_id": mapping["document_id"],
        "decision_id": decision["decision_id"]}}


async def _call(c: AsyncClient, w: dict[str, Any], key: tuple[str, str], headers: dict[str, str]) -> Any:
    method, path = key
    args = {k: v.format(**w["ids"]) if isinstance(v, str) else v for k, v in CALLS[key].items()}
    return await c.request(method, path.format(**w["ids"]), headers=headers,
                           **({"params": args} if method == "GET" else {"json": args}))


async def _events(session: AsyncSession) -> list[AuditEvent]:
    return list((await session.execute(select(AuditEvent).where(
        AuditEvent.action.in_(("ARTIFACT_GENERATED", "RECORDS_EXPORTED"))))).scalars())


async def _unrecorded(session: AsyncSession, w: dict[str, Any]) -> list[tuple[str, str]]:
    """Each export route that does not write exactly one event naming its caller."""
    problems = []
    async with real_client(session) as c:
        for key in CALLS:
            before = {e.audit_id for e in await _events(session)}
            response = await _call(c, w, key, bearer(w["owner"]))
            assert response.status_code == 200, f"{key}: {response.status_code} {response.text[:300]}"
            await session.commit()
            new = [e for e in await _events(session) if e.audit_id not in before]
            if [e.actor_email for e in new] != ["owner@example.com"]:
                problems.append(key)
    return problems


def test_every_export_route_is_driven_here() -> None:
    assert _export_routes() == set(CALLS)


async def test_every_export_writes_one_event_naming_who(session, world) -> None:
    assert await _unrecorded(session, world) == []


async def test_negative_control_without_the_event_the_check_names_each_route(session, world, monkeypatch) -> None:
    monkeypatch.setattr(audit_log, "add_export", lambda *args, **kwargs: None)
    assert await _unrecorded(session, world) == RECORDS
    assert len(RECORDS) == 4


async def test_the_event_says_what_was_taken_and_not_what_it_holds(session, world) -> None:
    ids = world["ids"]
    async with real_client(session) as c:
        for key in RECORDS:
            assert (await _call(c, world, key, bearer(world["owner"]))).status_code == 200
        minted = await c.post(f"{_V1}/auth/api-keys", headers=bearer(world["owner"]), json={
            "name": "k", "workspace_id": ids["workspace_id"], "role_cap": "VIEWER"})
        one = ("GET", f"{_V1}/decisions/{{decision_id}}/export")
        assert (await _call(c, world, one, {"X-API-Key": minted.json()["api_key"]})).status_code == 200
        assert (await _call(c, world, one, bearer(world["viewer"]))).status_code == 200
    events = [e for e in await _events(session) if e.action == "RECORDS_EXPORTED"]
    agenda = {"records": "decisions", "scope": "open", "format": "json", "count": 1}
    decision = {"records": "decisions", "scope": "decision", "format": "markdown", "count": 1}
    trail = {"records": "audit_trail", "format": "jsonl"}
    signed_in, by_key = {"credential": "bearer"}, {"credential": "api_key"}
    expected = [
        ("workspace", "workspace", ids["workspace_id"], "owner@example.com", {**agenda, **signed_in}),
        ("workspace", "decision", ids["decision_id"], "owner@example.com", {**decision, **signed_in}),
        ("workspace", "audit_trail", ids["workspace_id"], "owner@example.com", {**trail, **signed_in}),
        ("appliance", "audit_trail", None, "owner@example.com", {**trail, **signed_in}),
        ("workspace", "decision", ids["decision_id"], "owner@example.com", {**decision, **by_key}),
        ("workspace", "decision", ids["decision_id"], "viewer@example.com", {**decision, **signed_in}),
    ]

    def order(row: tuple[Any, ...]) -> str:
        return json.dumps(row, sort_keys=True)

    found = [(e.scope, e.resource_type, e.resource_id, e.actor_email, e.detail) for e in events]
    assert sorted(found, key=order) == sorted(expected, key=order)


async def test_a_refused_export_is_not_recorded_as_one(session, world) -> None:
    outsider = await make_user(session, "outsider@example.com")
    await session.commit()
    async with real_client(session) as c:
        for key in RECORDS:
            assert (await _call(c, world, key, bearer(outsider))).status_code == 403, key
    assert [e for e in await _events(session) if e.action == "RECORDS_EXPORTED"] == []


# ---------------------------------------------------------------------------
# No record, no file
# ---------------------------------------------------------------------------
async def _statuses_when_the_event_is_refused(session: AsyncSession, w: dict[str, Any]) -> list[int]:
    """Call each records export with sessions as the application makes them, and
    a database that refuses the event."""
    from app.main import create_app

    maker = session.info["maker"]
    statuses = []
    # raise_app_exceptions=False: the client sees the 500 the server sends.
    transport = ASGITransport(app=create_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        for key in RECORDS:
            response = await _call(c, w, key, bearer(w["owner"]))
            statuses.append(response.status_code)
    async with maker() as fresh:
        assert [e for e in await _events(fresh) if e.action == "RECORDS_EXPORTED"] == []
    return statuses


def _refuse_the_event(monkeypatch: pytest.MonkeyPatch) -> None:
    real = audit_log.add_export

    def refused(*args: Any, **kwargs: Any) -> None:
        real(*args, **{**kwargs, "resource_type": None})
        next(iter(args[0].new)).action = "NOT_AN_ACTION"  # ck_audit_event_action refuses it at the commit

    monkeypatch.setattr(audit_log, "add_export", refused)


async def test_an_export_that_cannot_be_recorded_is_not_delivered(session, world, monkeypatch) -> None:
    _refuse_the_event(monkeypatch)
    assert await _statuses_when_the_event_is_refused(session, world) == [500] * 4


async def test_negative_control_outside_the_request_a_refused_event_stops_nothing(session, world, monkeypatch) -> None:
    monkeypatch.setattr(audit_log, "add_export", lambda *args, **kwargs: None)  # as if written, and lost, elsewhere
    assert await _statuses_when_the_event_is_refused(session, world) == [200] * 4
