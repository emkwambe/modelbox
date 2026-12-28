"""Every act the Decisions and mapping pages offer is the server's to allow.

One test per act, for every role, an outsider and an API key, over HTTP with
real credentials. Each act is tried on its own route on a fresh record, and
three things must agree:

* the route's answer is the one its role table and the record's state call for;
* a refusal leaves the record exactly as it was;
* ``/actions``, which the page draws its buttons from, said so beforehand, and
  gave the reason the route then gave.

Negative controls, each seen to fail the assertion it guards:

* the role check replaced by one that allows: a VIEWER's act lands;
* ``/actions`` made to offer everything: it disagrees with the routes;
* the separation check replaced by one that allows: the proposer signs off.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import dependencies, offers
from app.api.v1.route_policy import ROUTE_POLICY
from app.models.metadata_store import WorkspaceMember
from app.schemas.offer import Offer
from app.services import decision_export, separation
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

_V1 = "/api/v1"
TARGET_DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY);"
SOURCE_DDL = b"CREATE TABLE src_orders (order_id INT PRIMARY KEY);"
ROLES = ("VIEWER", "MEMBER", "APPROVER", "ADMIN", "OWNER")


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    """One person per role, none of whom shaped anything: ``author`` did."""
    people = {role: await make_user(session, f"{role.lower()}@example.com") for role in ROLES}
    author = await make_user(session, "author@example.com")
    outsider = await make_user(session, "outsider@example.com")
    solo = await make_user(session, "solo@example.com")
    ws = await make_workspace(session, "W", {**{u: r for r, u in people.items()}, author: "ADMIN"})
    await make_workspace(session, "Elsewhere", {outsider: "OWNER"})
    alone = await make_workspace(session, "Alone", {solo: "OWNER"})
    await session.commit()
    return {**people, "author": author, "outsider": outsider, "solo": solo, "ws": ws, "alone": alone}


async def _ok(response: Any, *codes: int) -> Any:
    assert response.status_code in codes, f"{response.request.url}: {response.status_code} {response.text[:500]}"
    return response.json() if response.content else None


async def _key(c: AsyncClient, w: dict[str, Any]) -> dict[str, str]:
    """An OWNER's key, uncapped below OWNER: only its being a key can refuse it."""
    minted = await _ok(await c.post(f"{_V1}/auth/api-keys", headers=bearer(w["OWNER"]), json={
        "name": "automation", "workspace_id": str(w["ws"].workspace_id), "role_cap": "ADMIN"}), 201)
    return {"X-API-Key": minted["api_key"]}


# ---------------------------------------------------------------------------
# A record in the state each act needs
# ---------------------------------------------------------------------------
async def _open(c: AsyncClient, w: dict[str, Any], who: str = "author", ws: str = "ws") -> dict[str, Any]:
    opened = await _ok(await c.post(f"{_V1}/workspaces/{w[ws].workspace_id}/decisions", headers=bearer(w[who]),
                                    json={"question": "What is an order?", "blocking": True}), 201)
    return {"path": f"/decisions/{opened['decision_id']}", "body": None}


async def _proposed(c: AsyncClient, w: dict[str, Any], who: str = "author", ws: str = "ws") -> dict[str, Any]:
    record = await _open(c, w, who, ws)
    after = await _ok(await c.post(f"{_V1}{record['path']}/proposals", headers=bearer(w[who]),
                                   json={"hypothesis": "one row per order"}), 200)
    return {**record, "body": {"accepts": after["events"][-1]["event_id"]}}


async def _decided(c: AsyncClient, w: dict[str, Any], who: str = "author", ws: str = "ws") -> dict[str, Any]:
    record = await _proposed(c, w, who, ws)
    await _ok(await c.post(f"{_V1}{record['path']}/decide", headers=bearer(w[who]), json=record["body"]), 200)
    return {**record, "body": None}


async def _mapping(c: AsyncClient, w: dict[str, Any], who: str = "author", ws: str = "ws") -> dict[str, Any]:
    """A complete mapping document ``who`` made."""
    models = []
    for raw in (SOURCE_DDL, TARGET_DDL):
        body = await _ok(await c.post(
            f"{_V1}/import/ddl", params={"workspace_id": str(w[ws].workspace_id)}, headers=bearer(w[who]),
            files={"file": ("model.sql", raw, "application/sql")}, data={"dialect": "postgres"}), 201)
        models.append(body["model_id"])
    created = await _ok(await c.post(f"{_V1}/model/{models[1]}/mappings", headers=bearer(w[who]),
                                     json={"source_model_id": models[0], "title": "Orders"}), 201)
    path = f"/mappings/{created['document']['document_id']}"
    await _ok(await c.post(f"{_V1}{path}/entries", headers=bearer(w[who]), json={
        "target": {"entity": "orders", "column": "order_id"}, "kind": "mapped",
        "sources": [{"entity": "src_orders", "column": "order_id"}]}), 201)
    return {"path": path, "body": None}


Setup = Callable[..., Awaitable[dict[str, Any]]]

#: Each act the pages offer: its name in ``/actions``, its route, the record it
#: needs, its body (None: the record's own), and whether an API key may do it.
ACTS: dict[str, tuple[str, str, Setup, dict[str, Any] | None, bool]] = {
    "propose": ("POST", "/decisions/{decision_id}/proposals", _open, {"hypothesis": "one row per basket"}, True),
    "cite_evidence": ("POST", "/decisions/{decision_id}/evidence", _open,
                      {"kind": "document", "ref_text": "Order policy, section 2"}, True),
    "name_domain_owner": ("PUT", "/decisions/{decision_id}/domain-owner", _open, {"domain_owner": "Sales"}, False),
    "decide": ("POST", "/decisions/{decision_id}/decide", _proposed, None, False),
    "sign_off": ("POST", "/decisions/{decision_id}/sign-off", _decided, None, False),
    "approve": ("POST", "/mappings/{document_id}/approve", _mapping, None, False),
}

#: The minimum role for each, written out rather than read from the table under test.
MINIMUM = {"propose": "MEMBER", "cite_evidence": "MEMBER", "name_domain_owner": "MEMBER", "decide": "MEMBER",
           "sign_off": "APPROVER", "approve": "APPROVER"}


async def _act(c: AsyncClient, act: str, record: dict[str, Any], headers: dict[str, str],
               body: dict[str, Any] | None = None) -> Any:
    method, path, _, own, _ = ACTS[act]
    return await c.request(method, f"{_V1}{record['path']}/{path.rsplit('/', 1)[1]}", headers=headers,
                           json=body or own or record["body"])


async def _offer(c: AsyncClient, act: str, record: dict[str, Any], headers: dict[str, str]) -> Any:
    response = await c.get(f"{_V1}{record['path']}/actions", headers=headers)
    return response if response.status_code != 200 else response.json()[act]


async def _record_rows(session: AsyncSession) -> tuple[int, ...]:
    """Everything an act on either page writes, counted with raw SQL."""
    tables = ("decision_events", "decision_evidence", "mapping_decisions", "separation_exceptions")
    counts = [(await session.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() for t in tables]
    states = (await session.execute(text(
        "SELECT count(*) FROM decisions WHERE status = 'decided' OR domain_owner IS NOT NULL"))).scalar_one()
    approved = (await session.execute(text(
        "SELECT count(*) FROM mapping_documents WHERE approved_at IS NOT NULL"))).scalar_one()
    return (*counts, states, approved)


async def _check_act(session: AsyncSession, w: dict[str, Any], act: str) -> None:
    """The three-way agreement in this module's docstring, for every caller."""
    setup, key_may = ACTS[act][2], ACTS[act][4]
    async with real_client(session) as c:
        callers = {role: bearer(w[role]) for role in ROLES}
        callers["outsider"], callers["api key"] = bearer(w["outsider"]), await _key(c, w)
        landed = 0
        for caller, headers in callers.items():
            if caller == "outsider":
                expected = False
            elif caller == "api key":
                expected = key_may
            else:
                expected = ROLES.index(caller) >= ROLES.index(MINIMUM[act])
            record = await setup(c, w)
            offer = await _offer(c, act, record, headers)
            before = await _record_rows(session)
            response = await _act(c, act, record, headers)
            after = await _record_rows(session)
            assert (response.status_code == 200) is expected, f"{act} by {caller}: {response.status_code}"
            if expected:
                assert after != before, f"{act} by {caller} said 200 and wrote nothing"
                landed += 1
            else:
                assert response.status_code == 403 and after == before, f"{act} refused to {caller} left a mark"
            if caller == "outsider":
                # Not a member: not even what may be done is theirs to read.
                assert offer.status_code == 403
                continue
            assert offer["allowed"] is expected, f"{act}: /actions disagrees with the route for {caller}"
            if not expected:
                assert offer["reason"] == response.json()["detail"], f"{act}: a different reason for {caller}"
    assert landed, "precondition: someone could do it"


@pytest.mark.parametrize("act", list(ACTS))
async def test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same(session, world, act) -> None:
    await _check_act(session, world, act)


# ---------------------------------------------------------------------------
# Negative controls
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("act", list(ACTS))
async def test_negative_control_without_the_role_check_a_refused_act_lands(session, world, act, monkeypatch) -> None:
    async def allow(request: Any, session: AsyncSession, user: Any, workspace_id: uuid.UUID, role: str) -> Any:
        return await dependencies.require_membership(session, user.user_id, workspace_id)

    monkeypatch.setattr(dependencies, "_authorize", allow)
    with pytest.raises(AssertionError, match="by VIEWER: 200"):
        await _check_act(session, world, act)


@pytest.mark.parametrize("act", list(ACTS))
async def test_negative_control_an_offer_that_does_not_ask_disagrees(session, world, act, monkeypatch) -> None:
    async def always(self: Any, *args: Any, **kwargs: Any) -> Offer:
        return Offer(allowed=True)

    monkeypatch.setattr(offers.Offers, "of", always)
    with pytest.raises(AssertionError, match="/actions disagrees with the route for VIEWER"):
        await _check_act(session, world, act)


# ---------------------------------------------------------------------------
# What the record's state allows
# ---------------------------------------------------------------------------
async def test_the_offers_follow_the_decisions_state(session, world) -> None:
    w, h = world, bearer(world["APPROVER"])
    async with real_client(session) as c:
        seen = {}
        for name, setup in (("open", _open), ("proposed", _proposed), ("decided", _decided)):
            record = await setup(c, w)
            offered = await _ok(await c.get(f"{_V1}{record['path']}/actions", headers=h), 200)
            seen[name] = {act for act, offer in offered.items() if offer["allowed"]}
            for act, offer in offered.items():
                if not offer["allowed"]:
                    # Refused for its state, given a body the route accepts: it says the same.
                    refused = await _act(c, act, {**record, "body": None}, h,
                                         {"accepts": str(uuid.uuid4())} if act == "decide" else None)
                    assert (refused.status_code, refused.json()["detail"]) == (409, offer["reason"]), (name, act)
            if name == "decided":
                # Not "propose an answer first": that is refused too.
                assert offered["decide"]["reason"] == offered["propose"]["reason"]
                assert "supersede it" in offered["decide"]["reason"]
        await _ok(await _act(c, "sign_off", record, h), 200)
        again = await _offer(c, "sign_off", record, bearer(w["OWNER"]))
    always = {"cite_evidence", "name_domain_owner"}
    assert seen == {"open": always | {"propose"}, "proposed": always | {"propose", "decide"},
                    "decided": always | {"sign_off"}}
    assert not again["allowed"] and "already signed off by approver@example.com" in again["reason"]


# ---------------------------------------------------------------------------
# Separation of duties, and its single-operator exception
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("act", "verb"), [("sign_off", "settle"), ("approve", "approve")])
async def test_whoever_shaped_it_is_offered_nothing_while_someone_else_can(session, world, act, verb) -> None:
    w, h = world, bearer(world["author"])
    async with real_client(session) as c:
        record = await ACTS[act][2](c, w)
        offer = await _offer(c, act, record, h)
        before = await _record_rows(session)
        plain = await _act(c, act, record, h)
        exception = await _act(c, act, record, h, {"single_operator_exception": True})
        assert await _record_rows(session) == before
    assert (plain.status_code, exception.status_code) == (403, 409)
    assert offer == {"allowed": False, "exception_available": False, "reason": plain.json()["detail"]}
    assert f"you cannot {verb} a" in offer["reason"]


@pytest.mark.parametrize("act", ["sign_off", "approve"])
async def test_the_exception_is_offered_only_where_the_route_grants_it(session, world, act) -> None:
    w, h = world, bearer(world["solo"])
    async with real_client(session) as c:
        record = await ACTS[act][2](c, w, "solo", "alone")
        offer = await _offer(c, act, record, h)
        assert (offer["allowed"], offer["exception_available"]) == (False, True)
        # Asked for in so many words, never fallen into.
        plain = await _act(c, act, record, h)
        assert (plain.status_code, plain.json()["detail"]) == (403, offer["reason"])

        # Someone eligible joins: it is withdrawn, and refused.
        member = WorkspaceMember(workspace_id=w["alone"].workspace_id, user_id=w["APPROVER"].user_id, role="APPROVER")
        session.add(member)
        await session.commit()
        assert not (await _offer(c, act, record, h))["exception_available"]
        assert (await _act(c, act, record, h, {"single_operator_exception": True})).status_code == 409
        await session.delete(member)
        await session.commit()

        granted = await _ok(await _act(c, act, record, h, {"single_operator_exception": True}), 200)
    recorded = granted["settled_by"] == "single_operator_exception" if act == "sign_off" \
        else granted["document"]["single_operator_exception"]
    assert recorded, "granted, and recorded as the exception it is"


@pytest.mark.parametrize("act", ["sign_off", "approve"])
async def test_negative_control_without_the_separation_check_the_author_settles_it(session, world, act,
                                                                                    monkeypatch) -> None:
    async def allow(*args: Any, **kwargs: Any) -> separation.Settlement:
        return separation.Settlement(exception=False)

    monkeypatch.setattr(separation, "check_settlement", allow)
    monkeypatch.setattr(separation, "check_mapping_approval", allow)
    async with real_client(session) as c:
        record = await ACTS[act][2](c, world)
        assert (await _offer(c, act, record, bearer(world["author"])))["allowed"]
        assert (await _act(c, act, record, bearer(world["author"]))).status_code == 200


# ---------------------------------------------------------------------------
# The list's filters, and that no act on the pages is missing above
# ---------------------------------------------------------------------------
async def test_is_open_is_the_agendas_own_rule(session, world) -> None:
    """What the list calls open is what the workshop agenda lists."""
    w, h = world, bearer(world["APPROVER"])
    async with real_client(session) as c:
        still_open = [await _open(c, w), await _proposed(c, w), await _decided(c, w)]
        settled = await _decided(c, w)
        await _ok(await _act(c, "sign_off", settled, h), 200)
        base = f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions"
        listed = (await _ok(await c.get(base, headers=h), 200))["decisions"]
        agenda = await _ok(await c.get(f"{base}/export", params={"scope": "open", "format": "json"}, headers=h), 200)
    opened = {d["decision_id"] for d in listed if d["is_open"]}
    assert len(listed) == 4 and opened == {r["path"].rsplit("/", 1)[1] for r in still_open}
    assert opened == {d["decision_id"] for d in agenda["decisions"]}


_API = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "api.ts"
_WRITE = re.compile(r"apiClient\.(post|put|patch|delete)(?:<\w+>)?\(\s*`(/(?:decisions|mappings)/[^`]*)`")

#: Writing a mapping's entries and answering its proposals, which the panel did
#: before it offered approval. `test_mapping_api.py` holds their role tests.
_MAPPING_CONTENT = {
    ("POST", "/mappings/{}/proposals"), ("POST", "/mappings/{}/proposals/{}/accept"),
    ("POST", "/mappings/{}/proposals/{}/reject"), ("POST", "/mappings/{}/entries"),
    ("DELETE", "/mappings/{}/entries/{}"),
}


def test_every_write_the_pages_make_to_these_records_is_covered() -> None:
    """The client's writes to a decision or a mapping, read from its source: a
    new one fails here until it has an act above."""
    found = {(method.upper(), re.sub(r"\$\{\w+\}", "{}", path))
             for method, path in _WRITE.findall(_API.read_text(encoding="utf-8"))}
    acts = {(method, re.sub(r"\{\w+\}", "{}", path)) for method, path, *_ in ACTS.values()}
    assert found == acts | _MAPPING_CONTENT


def test_the_pages_state_the_limits_the_exports_state() -> None:
    """The three limits of separation of duties, word for word."""
    source = (_API.parent / "duties.ts").read_text(encoding="utf-8")
    source = source.replace("${NOT_INDEPENDENT}", decision_export.NOT_INDEPENDENT)
    stated = re.findall(r"^  (['`])(.+)\1,$", source, flags=re.MULTILINE)
    assert tuple(text for _, text in stated) == decision_export.LIMITS
    assert f"NOT_INDEPENDENT = '{decision_export.NOT_INDEPENDENT}'" in source


def test_the_minimum_roles_are_the_policy_tables() -> None:
    for act, (method, path, *_) in ACTS.items():
        assert ROUTE_POLICY[(method, f"{_V1}{path}")] == MINIMUM[act], act
