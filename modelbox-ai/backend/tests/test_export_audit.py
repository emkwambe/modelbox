"""One rule for every export, drift reports and model comparisons included: its audit
event is committed before the file is returned, and one that cannot be recorded is refused with a
plain message.

Every export route is driven over HTTP with real credentials, in each format it
has. The routes are read from ``route_policy.py``, which ``test_route_policy.py``
holds to the application's own, and the formats from the routes' own enums, so a
new route or format fails here until it is driven and audited.

The refusal is made where the database would make it: a listener refuses every
insert into ``audit_event``. Sessions are made as the application makes them.

Negative controls: with the recorder doing nothing, the check names every
export; and with the recorder replaced by the sink that logs a failure and
carries on, every export is delivered unrecorded, and the refusal check says so.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.api.v1 import dependencies
from app.api.v1.route_policy import ROUTE_POLICY
from app.models.metadata_store import AuditEvent, WorkspaceMember
from app.schemas.data_model import (
    ContractFormat,
    DictionaryFormat,
    ExportFormat,
    SeedFormat,
    SemanticEngine,
)
from app.services import audit_log
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

_V1 = "/api/v1"
_MODEL = f"{_V1}/model/{{model_id}}/export"
_MAPPING = f"{_V1}/mappings/{{document_id}}/export"
_DECISIONS = f"{_V1}/workspaces/{{workspace_id}}/decisions/export"
_DECISION = f"{_V1}/decisions/{{decision_id}}/export"
_DRIFT = f"{_V1}/model/{{model_id}}/drift"
DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2));"

Export = tuple[tuple[str, str], dict[str, Any]]

#: Every export: its name, its route, and the query, or the body of a POST.
EXPORTS: dict[str, Export] = {
    **{f"model, {f.value}": (("GET", _MODEL), {"format": f.value}) for f in ExportFormat},
    **{f"model, {f.value} zip": (("GET", f"{_MODEL}/zip"), {"format": f.value}) for f in ExportFormat},
    **{f"contract, {f.value}": (("GET", f"{_MODEL}/contract"), {"format": f.value}) for f in ContractFormat},
    **{f"semantic layer, {e.value}": (("GET", f"{_MODEL}/semantic"), {"engine": e.value}) for e in SemanticEngine},
    **{f"dictionary, {f.value}": (("GET", f"{_MODEL}/dictionary"), {"format": f.value}) for f in DictionaryFormat},
    **{f"seeds, {f.value}": (("POST", f"{_MODEL}/synthetic-data"), {"format": f.value, "row_count_per_entity": 1})
       for f in SeedFormat},
    **{f"mapping, {f}": (("GET", _MAPPING), {"format": f}) for f in ("csv", "markdown", "html", "json")},
    **{f"decisions, {f}": (("GET", _DECISIONS), {"format": f}) for f in ("markdown", "json")},
    "open decisions, json": (("GET", _DECISIONS), {"scope": "open", "format": "json"}),
    **{f"one decision, {f}": (("GET", _DECISION), {"format": f}) for f in ("markdown", "json")},
    **{f"drift report, {f}": (("POST", _DRIFT), {"format": f, "dialect": "postgres"})
       for f in ("markdown", "html", "json")},
    "model comparison": (("POST", f"{_V1}/model/diff"), {"source_model_id": "{model_id}",
                                                         "target_model_id": "{model_id}", "dialect": "postgres"}),
    "audit trail": (("GET", f"{_V1}/audit/export"), {"workspace_id": "{workspace_id}"}),
    "appliance audit trail": (("GET", f"{_V1}/audit/appliance-export"), {}),
}


def _export_routes() -> set[tuple[str, str]]:
    """Every route that hands over something to keep. ``/export/status`` describes the build and exports nothing."""
    return {key for key in ROUTE_POLICY
            if any(part in ("export", "appliance-export", "drift", "diff") for part in key[1].split("/"))
            and key[1] != f"{_V1}/export/status"}


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    monkeypatch.setattr(audit_log, "_failures", audit_log._WriteFailures())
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


def _app_client() -> AsyncClient:
    """The application with nothing overridden: each request has its own session."""
    from app.main import create_app

    # raise_app_exceptions=False: the client sees the response the server sends.
    return AsyncClient(transport=ASGITransport(app=create_app(), raise_app_exceptions=False), base_url="http://test")


async def _call(c: AsyncClient, w: dict[str, Any], name: str, headers: dict[str, str]) -> Response:
    (method, path), given = EXPORTS[name]
    args = {k: v.format(**w["ids"]) if isinstance(v, str) else v for k, v in given.items()}
    sent: dict[str, Any] = {"params": args} if method == "GET" else {"json": args}
    if path == _DRIFT:  # compared with a file, so a form
        sent = {"data": args, "files": {"file": ("deployed.sql", DDL, "application/sql")}}
    return await c.request(method, path.format(**w["ids"]), headers=headers, **sent)


async def _events(session: AsyncSession) -> list[AuditEvent]:
    """Every export event, read by a session that shares nothing with the request's."""
    async with session.info["maker"]() as fresh:
        return list((await fresh.execute(select(AuditEvent).where(
            AuditEvent.action.in_(("ARTIFACT_GENERATED", "RECORDS_EXPORTED"))))).scalars())


async def _recorded(session: AsyncSession, w: dict[str, Any], name: str) -> bool:
    """Whether the export, once delivered, has written exactly one event, naming its caller."""
    before = {e.audit_id for e in await _events(session)}
    async with _app_client() as c:
        response = await _call(c, w, name, bearer(w["owner"]))
    assert response.status_code == 200, f"{name}: {response.status_code} {response.text[:300]}"
    return [e.actor_email for e in await _events(session) if e.audit_id not in before] == ["owner@example.com"]


@contextmanager
def _audit_writes_refused() -> Iterator[None]:
    def refuse(*_: object) -> None:
        raise RuntimeError("the database refuses the event")

    event.listen(AuditEvent, "before_insert", refuse)
    try:
        yield
    finally:
        event.remove(AuditEvent, "before_insert", refuse)


async def _answer_when_refused(w: dict[str, Any], name: str) -> tuple[int, str]:
    with _audit_writes_refused():
        async with _app_client() as c:
            response = await _call(c, w, name, bearer(w["owner"]))
    return response.status_code, response.text


def test_every_export_route_is_driven_here() -> None:
    assert _export_routes() == {route for route, _ in EXPORTS.values()}


@pytest.mark.parametrize("name", EXPORTS)
async def test_every_export_writes_one_event_naming_who(session, world, name: str) -> None:
    assert await _recorded(session, world, name)


@pytest.mark.parametrize("name", EXPORTS)
async def test_an_export_that_cannot_be_recorded_is_refused_plainly(session, world, name: str) -> None:
    status, body = await _answer_when_refused(world, name)
    assert (status, json.loads(body)) == (503, {"detail": dependencies.EXPORT_NOT_RECORDED})
    assert await _events(session) == []
    assert audit_log.write_failure_status()["write_failures"] == 1, "/health must report the failure"


async def test_negative_control_an_export_that_skips_the_event_is_found(session, world, monkeypatch) -> None:
    async def skip(self: object, *args: object, **detail: object) -> None: ...

    monkeypatch.setattr(dependencies.ExportRecorder, "__call__", skip)
    assert [n for n in EXPORTS if not await _recorded(session, world, n)] == list(EXPORTS)


async def test_negative_control_a_recorder_that_carries_on_delivers_unrecorded(session, world, monkeypatch) -> None:
    async def carry_on(self: object, action: str, workspace_id: Any, resource_type: str, resource_id: Any,
                       **detail: object) -> None:
        await audit_log.record(action=action, workspace_id=workspace_id, resource_type=resource_type)

    monkeypatch.setattr(dependencies.ExportRecorder, "__call__", carry_on)
    assert {n: (await _answer_when_refused(world, n))[0] for n in EXPORTS} == dict.fromkeys(EXPORTS, 200)
    assert await _events(session) == []


async def test_the_event_says_what_was_taken_and_not_what_it_holds(session, world) -> None:
    ids = world["ids"]
    one = "one decision, markdown"
    async with _app_client() as c:
        for name in ("open decisions, json", one, "audit trail", "appliance audit trail", "model, ddl",
                     "mapping, csv", "drift report, json", "model comparison"):
            assert (await _call(c, world, name, bearer(world["owner"]))).status_code == 200
        minted = await c.post(f"{_V1}/auth/api-keys", headers=bearer(world["owner"]), json={
            "name": "k", "workspace_id": ids["workspace_id"], "role_cap": "VIEWER"})
        assert (await _call(c, world, one, {"X-API-Key": minted.json()["api_key"]})).status_code == 200
        assert (await _call(c, world, one, bearer(world["viewer"]))).status_code == 200
    agenda = {"records": "decisions", "scope": "open", "format": "json", "count": 1}
    decision = {"records": "decisions", "scope": "decision", "format": "markdown", "count": 1}
    trail = {"records": "audit_trail", "format": "jsonl"}
    signed_in, by_key = {"credential": "bearer"}, {"credential": "api_key"}
    owner, viewer = "owner@example.com", "viewer@example.com"
    expected = [
        ("workspace", "workspace", ids["workspace_id"], owner, {**agenda, **signed_in}),
        ("workspace", "decision", ids["decision_id"], owner, {**decision, **signed_in}),
        ("workspace", "audit_trail", ids["workspace_id"], owner, {**trail, **signed_in}),
        ("appliance", "audit_trail", None, owner, {**trail, **signed_in}),
        ("workspace", "model", ids["model_id"], owner,
         {"title": "m", "artifact": "ddl", "dialect": "postgres", **signed_in}),
        ("workspace", "model", ids["model_id"], owner,
         {"title": "m", "artifact": "drift_report", "format": "json", "dialect": "postgres", "version": 1,
          "drift": {"breaking": 0, "non_breaking": 0, "informational": 0}, **signed_in}),
        ("workspace", "model", ids["model_id"], owner,
         {"title": "m", "artifact": "model_comparison", "dialect": "postgres", "compared_with": ids["model_id"],
          **signed_in}),
        ("workspace", "mapping", ids["document_id"], owner, {"artifact": "mapping", "format": "csv", **signed_in}),
        ("workspace", "decision", ids["decision_id"], owner, {**decision, **by_key}),
        ("workspace", "decision", ids["decision_id"], viewer, {**decision, **signed_in}),
    ]

    def order(row: tuple[Any, ...]) -> str:
        return json.dumps(row, sort_keys=True)

    found = [(e.scope, e.resource_type, e.resource_id, e.actor_email, e.detail) for e in await _events(session)]
    assert sorted(found, key=order) == sorted(expected, key=order)


async def test_a_comparison_across_workspaces_is_recorded_in_each_without_naming_the_other(session, world) -> None:
    owner, ids = world["owner"], world["ids"]
    other = str((await make_workspace(session, "Other", {owner: "MEMBER"})).workspace_id)
    await session.commit()
    async with _app_client() as c:
        made = await c.post(f"{_V1}/import/ddl", headers=bearer(owner), params={"workspace_id": other},
                            data={"dialect": "postgres"}, files={"file": ("t.sql", DDL, "application/sql")})
        assert made.status_code == 201, made.text
        theirs = made.json()["model_id"]
        response = await c.post(f"{_V1}/model/diff", headers=bearer(owner), json={
            "source_model_id": ids["model_id"], "target_model_id": theirs, "dialect": "postgres"})
    assert response.status_code == 200, response.text
    found = {str(e.workspace_id): (e.resource_id, e.detail["compared_with"]) for e in await _events(session)}
    assert found == {
        ids["workspace_id"]: (ids["model_id"], "a model in another workspace"),
        other: (theirs, "a model in another workspace")}


async def test_an_export_refused_for_its_role_is_not_recorded_as_one(session, world) -> None:
    outsider = await make_user(session, "outsider@example.com")
    await session.commit()
    async with _app_client() as c:
        for name in EXPORTS:
            assert (await _call(c, world, name, bearer(outsider))).status_code == 403, name
    assert await _events(session) == []
