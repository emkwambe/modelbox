"""What the home page and the decisions list offer to start is the server's to allow.

Opening a decision, importing a schema, asking for a synthesis and testing the
AI provider: each is tried on its own route, over HTTP with real credentials,
for every role, an outsider and an API key. As for the acts on a record
(``test_screen_actions.py``), three things must agree: the route's answer, what
was written, and what ``/workspaces/{id}/actions`` said beforehand.

**The provider test** sends one request and no more, whatever comes back, and
the egress ledger in the database says so.

Negative controls: the role check replaced by one that allows, and a VIEWER's
act lands; an offer that does not ask, and it disagrees with the routes; a
provider test sent the way a synthesis is, and one refusal is several requests.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import dependencies, offers
from app.api.v1.dependencies import get_llm_gateway
from app.api.v1.endpoints.jobs import get_job_enqueuer
from app.api.v1.endpoints.workspaces import TESTED_TASK
from app.api.v1.route_policy import ROUTE_POLICY
from app.core.config import Settings
from app.models.metadata_store import DataModel
from app.schemas.offer import Offer
from app.services import llm_gateway
from app.services.llm_gateway import PROVIDER_TEST_TASK, LLMGateway
from tests._egress_doubles import FailingLedger, StubProviderClient
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

_V1 = "/api/v1"
ROLES = ("VIEWER", "MEMBER", "APPROVER", "ADMIN", "OWNER")
DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY);"
QUESTION = "What is an order?"


class _Answer:
    """A provider's answer: anything that validated."""


class _Refusal(Exception):
    """A provider's refusal, as a client library raises it."""

    def __init__(self, status: int) -> None:
        super().__init__("zz-provider-text-zz")
        self.status_code = status


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    people = {role: await make_user(session, f"{role.lower()}@example.com") for role in ROLES}
    outsider = await make_user(session, "outsider@example.com")
    ws = await make_workspace(session, "W", {u: r for r, u in people.items()})
    elsewhere = await make_workspace(session, "Elsewhere", {outsider: "OWNER"})
    await session.commit()
    return {**people, "outsider": outsider, "ws": ws, "elsewhere": elsewhere}


def _gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: object, **changed: Any) -> LLMGateway:
    """Two configured providers, a retry budget, the database's own ledger, and
    a client that answers every request with ``outcome``."""
    monkeypatch.setenv("FIRST_KEY", "not-a-real-key")
    monkeypatch.setenv("SECOND_KEY", "not-a-real-key")
    monkeypatch.setattr(llm_gateway, "transport_disabled", lambda: False)
    router = tmp_path / "router.yaml"
    router.write_text(yaml.safe_dump({
        "settings": {"num_retries": 3},
        "providers": {name: {"label": label, "type": "anthropic", "default_model": f"{name}-model",
                             "egress": "cloud", "region": "us", "api_key_env": f"{name.upper()}_KEY"}
                      for name, label in (("first", "First Provider"), ("second", "Second Provider"))},
        "egress_policy": {"cloud": ["cloud"]},
        "task_routing": {TESTED_TASK: {"primary": "first", "fallback": ["second"], "max_egress_class": "cloud"}},
    }), encoding="utf-8")
    settings = {"allow_provider_calls": True, **changed}
    gateway = LLMGateway(Settings(model_router_config_path=str(router), **settings))  # type: ignore[call-arg]
    gateway._client = StubProviderClient([outcome] * 40)
    return gateway


# ---------------------------------------------------------------------------
# Each act, for every caller
# ---------------------------------------------------------------------------
#: Each act: its name in ``/actions`` and its route.
ACTS = {
    "open_decision": ("POST", "/workspaces/{workspace_id}/decisions"),
    "import_schema": ("POST", "/import/ddl"),
    "synthesize": ("POST", "/jobs/synthesize"),
    "compare_deployed": ("POST", "/model/{model_id}/drift"),
    "test_provider": ("POST", "/workspaces/{workspace_id}/provider-test"),
}
#: Written out rather than read from the table under test.
MINIMUM = {**dict.fromkeys(ACTS, "MEMBER"), "compare_deployed": "VIEWER"}
#: The acts a VIEWER is refused, which the negative controls take the check from.
REFUSED_TO_A_VIEWER = [act for act, role in MINIMUM.items() if role != "VIEWER"]


async def _act(c: AsyncClient, act: str, ws: str, model: str, headers: dict[str, str]) -> Response:
    sent: dict[str, dict[str, Any]] = {
        "compare_deployed": {"data": {"dialect": "postgres"}, "files": {"file": ("m.sql", DDL, "application/sql")}},
        "open_decision": {"json": {"question": QUESTION, "blocking": True}},
        "import_schema": {"params": {"workspace_id": ws}, "data": {"dialect": "postgres"},
                          "files": {"file": ("m.sql", DDL, "application/sql")}},
        "synthesize": {"json": {"content": "customers", "workspace_id": ws}},
        "test_provider": {},
    }
    method, path = ACTS[act]
    return await c.request(method, f"{_V1}{path.format(workspace_id=ws, model_id=model)}", headers=headers, **sent[act])


async def _written(session: AsyncSession) -> tuple[int, ...]:
    """Everything these acts write, counted with raw SQL. A comparison keeps
    nothing but its audit event."""
    tables = ("decisions", "decision_events", "data_models", "synthesis_jobs", "egress_audit",
              "audit_event WHERE action = 'ARTIFACT_GENERATED'")
    counts = [(await session.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() for t in tables]
    return tuple(counts)


async def _check_act(session: AsyncSession, w: dict[str, Any], gateway: LLMGateway, act: str) -> None:
    """The agreement in this module's docstring, for every caller."""
    ws = str(w["ws"].workspace_id)
    overrides: dict[object, object] = {get_llm_gateway: lambda: gateway, get_job_enqueuer: lambda: lambda _: None}
    async with real_client(session, overrides) as c:
        minted = await c.post(f"{_V1}/auth/api-keys", headers=bearer(w["OWNER"]), json={
            "name": "automation", "workspace_id": ws, "role_cap": "ADMIN"})
        assert minted.status_code == 201, minted.text
        imported = await _act(c, "import_schema", ws, "", bearer(w["MEMBER"]))
        model = imported.json()["model_id"]
        callers = {role: bearer(w[role]) for role in ROLES}
        callers |= {"outsider": bearer(w["outsider"]), "api key": {"X-API-Key": minted.json()["api_key"]}}
        landed = 0
        for caller, headers in callers.items():
            # Each may be done by an automation: none settles a record.
            expected = caller == "api key" or (caller in ROLES and ROLES.index(caller) >= ROLES.index(MINIMUM[act]))
            offered = await c.get(f"{_V1}/workspaces/{ws}/actions", headers=headers)
            before = await _written(session)
            response = await _act(c, act, ws, model, headers)
            after = await _written(session)
            assert response.is_success is expected, f"{act} by {caller}: {response.status_code} {response.text[:300]}"
            if expected:
                assert after != before, f"{act} by {caller} said yes and wrote nothing"
                landed += 1
            else:
                assert response.status_code == 403 and after == before, f"{act} refused to {caller} left a mark"
            if caller == "outsider":
                assert offered.status_code == 403
                continue
            offer = offered.json()[act]
            assert offer["allowed"] is expected, f"{act}: /actions disagrees with the route for {caller}"
            if not expected:
                assert offer["reason"] == response.json()["detail"], f"{act}: a different reason for {caller}"
    assert landed, "precondition: someone could do it"


@pytest.mark.parametrize("act", ACTS)
async def test_each_act_is_enforced_by_its_route_and_the_page_is_told_the_same(session, world, tmp_path, monkeypatch,
                                                                              act: str) -> None:
    await _check_act(session, world, _gateway(tmp_path, monkeypatch, _Answer()), act)


@pytest.mark.parametrize("act", REFUSED_TO_A_VIEWER)
async def test_negative_control_without_the_role_check_a_refused_act_lands(session, world, tmp_path, monkeypatch,
                                                                          act: str) -> None:
    async def allow(request: Any, session: AsyncSession, user: Any, workspace_id: uuid.UUID, role: str) -> Any:
        return await dependencies.require_membership(session, user.user_id, workspace_id)

    gateway = _gateway(tmp_path, monkeypatch, _Answer())
    monkeypatch.setattr(dependencies, "_authorize", allow)
    with pytest.raises(AssertionError, match="by VIEWER: 20"):
        await _check_act(session, world, gateway, act)


@pytest.mark.parametrize("act", REFUSED_TO_A_VIEWER)
async def test_negative_control_an_offer_that_does_not_ask_disagrees(session, world, tmp_path, monkeypatch,
                                                                    act: str) -> None:
    async def always(self: Any, *args: Any, **kwargs: Any) -> Offer:
        return Offer(allowed=True)

    monkeypatch.setattr(offers.Offers, "of", always)
    with pytest.raises(AssertionError, match="/actions disagrees with the route for VIEWER"):
        await _check_act(session, world, _gateway(tmp_path, monkeypatch, _Answer()), act)


def test_the_minimum_roles_are_the_policy_tables_and_every_offer_is_tried() -> None:
    from app.schemas.offer import WorkspaceActions

    assert set(ACTS) == set(WorkspaceActions.model_fields)
    for act, (method, path) in ACTS.items():
        assert ROUTE_POLICY[(method, f"{_V1}{path}")] == MINIMUM[act], act


_API = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "api.ts"


def test_every_write_the_pages_make_to_a_workspace_is_tried_or_named_here() -> None:
    """The client's writes under ``/workspaces/{id}/``, read from its source."""
    source = _API.read_text(encoding="utf-8")
    found = set(re.findall(r"apiClient\.(?:post|put|patch|delete)(?:<\w+>)?\(\s*`/workspaces/\$\{\w+\}/([\w-]+)", source))
    # Members and classification have role tests of their own.
    assert found - {"members", "classification"} == {"decisions", "provider-test"}


# ---------------------------------------------------------------------------
# Opening a decision
# ---------------------------------------------------------------------------
async def test_an_opened_decision_holds_what_the_page_sent_and_who_sent_it(session, world) -> None:
    w, ws = world, str(world["ws"].workspace_id)
    model = DataModel(workspace_id=w["ws"].workspace_id, title="Orders", target_dialect="postgres")
    session.add(model)
    await session.commit()
    element = {"model_id": str(model.model_id), "entity_name": "orders", "column_name": "total"}
    async with real_client(session) as c:
        async def opened(**body: Any) -> Response:
            return await c.post(f"{_V1}/workspaces/{ws}/decisions", headers=bearer(w["MEMBER"]),
                                json={"question": QUESTION, **body})

        made = (await opened(blocking=True, domain_owner="Finance", elements=[element])).json()
        read = (await c.get(f"{_V1}/decisions/{made['decision_id']}", headers=bearer(w["VIEWER"]))).json()
        blank = await opened(question="   ")
        foreign = DataModel(workspace_id=w["elsewhere"].workspace_id, title="theirs", target_dialect="postgres")
        session.add(foreign)
        await session.commit()
        elsewhere = await opened(elements=[{"model_id": str(foreign.model_id)}])
        listed = (await c.get(f"{_V1}/workspaces/{ws}/decisions", headers=bearer(w["VIEWER"]))).json()["decisions"]
    assert (read["question"], read["blocking"], read["status"], read["domain_owner"], read["created_by_email"]) == (
        QUESTION, True, "open", "Finance", "member@example.com")
    assert [{k: e[k] for k in element} for e in read["elements"]] == [element]
    assert [(e["kind"], e["actor_email"], e["channel"]) for e in read["events"]] == [
        ("opened", "member@example.com", "portal")]
    assert blank.status_code in (409, 422) and elsewhere.status_code == 409
    assert "is not in this workspace" in elsewhere.json()["detail"]
    assert [d["decision_id"] for d in listed] == [made["decision_id"]], "a refused question is not recorded"


# ---------------------------------------------------------------------------
# A workspace's mappings
# ---------------------------------------------------------------------------
async def test_a_workspaces_mappings_are_listed_to_its_members_only(session, world) -> None:
    w, ws = world, str(world["ws"].workspace_id)
    async with real_client(session) as c:
        made = await c.post(f"{_V1}/import/ddl", params={"workspace_id": ws}, headers=bearer(w["MEMBER"]),
                            data={"dialect": "postgres", "title": "Warehouse"},
                            files={"file": ("m.sql", DDL, "application/sql")})
        model = made.json()["model_id"]
        document = (await c.post(f"{_V1}/model/{model}/mappings", headers=bearer(w["MEMBER"]), json={
            "source_model_id": model, "title": "Shop to warehouse"})).json()["document"]
        listed = await c.get(f"{_V1}/workspaces/{ws}/mappings", headers=bearer(w["VIEWER"]))
        outside = await c.get(f"{_V1}/workspaces/{ws}/mappings", headers=bearer(w["outsider"]))
        theirs = await c.get(f"{_V1}/workspaces/{w['elsewhere'].workspace_id}/mappings", headers=bearer(w["outsider"]))
    assert outside.status_code == 403 and theirs.json() == []
    # The document as every other route shows it, with its target's title.
    assert listed.json() == [{**document, "target_model_title": "Warehouse"}]


# ---------------------------------------------------------------------------
# The provider test
# ---------------------------------------------------------------------------
async def _test(session: AsyncSession, w: dict[str, Any], gateway: LLMGateway) -> dict[str, Any]:
    async with real_client(session, {get_llm_gateway: lambda: gateway}) as c:
        response = await c.post(f"{_V1}/workspaces/{w['ws'].workspace_id}/provider-test", headers=bearer(w["MEMBER"]))
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _ledger(session: AsyncSession) -> list[tuple[str, str, str]]:
    rows = await session.execute(text("SELECT event, task, provider FROM egress_audit"))
    return sorted(tuple(r) for r in rows.all())  # type: ignore[misc]


def _check_one_request(gateway: LLMGateway) -> None:
    """The check, shared by the tests and their negative control."""
    count = len(gateway._client.calls)
    assert count == 1, f"the provider test sent {count} requests"


async def test_an_answer_is_one_request_reported_and_in_the_ledger(session, world, tmp_path, monkeypatch) -> None:
    gateway = _gateway(tmp_path, monkeypatch, _Answer())
    result = await _test(session, world, gateway)
    assert result == {"sent": True, "answered": True, "provider": "First Provider", "model": "first-model",
                      "problem": None}
    _check_one_request(gateway)
    assert await _ledger(session) == [("ATTEMPT", PROVIDER_TEST_TASK, "first"), ("SUCCESS", PROVIDER_TEST_TASK, "first")]
    who = (await session.execute(text("SELECT count(*) FROM egress_audit WHERE user_id IS NULL OR workspace_id IS NULL")))
    assert who.scalar_one() == 0, "each row names who asked, and where"
    # The model synthesis asks for, and a fixed sentence: nothing of the appliance's.
    (sent,) = gateway._client.calls
    assert sent["model"] == "anthropic/first-model"
    assert sent["messages"] == [{"role": "user", "content": llm_gateway._TEST_PROMPT}]


@pytest.mark.parametrize(("status", "said"), [
    (401, "The AI provider refused this appliance's key."),
    (404, "The AI provider could not find the model or the workspace"),
    # A failure that can pass is not sent again: the person asked about now.
    (429, "The AI provider is limiting requests at the moment."),
    (529, "The AI provider is limiting requests at the moment."),
])
async def test_a_failure_is_one_request_and_says_what_to_do(session, world, tmp_path, monkeypatch, status: int,
                                                            said: str) -> None:
    gateway = _gateway(tmp_path, monkeypatch, _Refusal(status))
    result = await _test(session, world, gateway)
    assert (result["sent"], result["answered"], result["provider"]) == (True, False, "First Provider")
    assert result["problem"].startswith(said) and "zz-provider-text-zz" not in result["problem"]
    _check_one_request(gateway)
    assert await _ledger(session) == [("ATTEMPT", PROVIDER_TEST_TASK, "first"), ("FAILURE", PROVIDER_TEST_TASK, "first")]


async def test_negative_control_sent_as_a_synthesis_is_it_is_several_requests(session, world, tmp_path,
                                                                             monkeypatch) -> None:
    async def as_a_synthesis(self: LLMGateway, task: str, *, user_id: Any, workspace_id: Any, trace: Any) -> None:
        await self.structured_completion(task, llm_gateway._TEST_PROMPT, llm_gateway._TestAnswer, user_id=user_id,
                                         workspace_id=workspace_id, trace=trace)

    monkeypatch.setattr(LLMGateway, "test_provider", as_a_synthesis)
    gateway = _gateway(tmp_path, monkeypatch, _Refusal(429))
    await _test(session, world, gateway)
    with pytest.raises(AssertionError, match="the provider test sent 8 requests"):
        _check_one_request(gateway)


async def test_with_provider_calls_off_nothing_is_sent_and_it_says_so(session, world, tmp_path, monkeypatch) -> None:
    gateway = _gateway(tmp_path, monkeypatch, _Answer(), allow_provider_calls=False)
    result = await _test(session, world, gateway)
    assert (result["sent"], result["answered"], result["provider"]) == (False, False, None)
    assert "calls to AI providers are turned off on this appliance" in result["problem"]
    assert gateway._client.calls == [] and await _ledger(session) == []


async def test_a_request_the_ledger_cannot_record_is_not_sent(session, world, tmp_path, monkeypatch) -> None:
    gateway = _gateway(tmp_path, monkeypatch, _Answer())
    gateway._ledger = FailingLedger()
    result = await _test(session, world, gateway)
    assert (result["sent"], result["answered"]) == (False, False)
    assert "could not record it in its egress ledger" in result["problem"]
    assert gateway._client.calls == []
