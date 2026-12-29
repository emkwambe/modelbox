"""An AI feature that fails in the request says what failed, as a job does.

A transform, a tutor turn and a direct synthesis are each driven over HTTP with
real credentials, against a gateway that fails in each way the gateway can.

* The answer is the shared account of that failure, with a status that says
  whose failure it was, and never the exception's own text.
* It ends with a reference that is also in the log, beside the detail.
* A transform that fails leaves the model as it was.

Negative controls: with the account taken away, each route answers a plain
server error; and with the exception's text added, the check says so.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_llm_gateway
from app.models.metadata_store import DataModel, TrainerAssignment
from app.services import ai_failures
from app.services.egress_ledger import EgressLedgerError
from app.services.llm_gateway import (
    LLMRouterError,
    NoConfiguredProviderError,
    ProviderAuthError,
    ProviderCallsDisabledError,
    ProviderRateLimitError,
    ProviderSchemaError,
    UnclassifiedProviderError,
)
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

#: In no message a person should see.
DETAIL = "zz-internal-detail-zz"

#: Each failure, the status it is answered with, and how the account begins.
FAILURES: list[tuple[Exception, int, str]] = [
    (ProviderCallsDisabledError(DETAIL), 503, "{name} needs an AI provider, and calls to AI providers are turned off"),
    (NoConfiguredProviderError(DETAIL, "synthesis", [("Anthropic", "ANTHROPIC_API_KEY")]), 503,
     "No AI provider is configured for synthesis. It can use Anthropic (ANTHROPIC_API_KEY)."),
    (ProviderAuthError(DETAIL), 502, "The AI provider refused this appliance's key."),
    (ProviderRateLimitError(DETAIL), 503, "The AI provider is limiting requests at the moment."),
    (ProviderSchemaError(DETAIL), 502, "The AI provider answered, but its answer could not be read as a "),
    (UnclassifiedProviderError(DETAIL), 503, "No AI provider could complete {this}."),
    (LLMRouterError(DETAIL), 503, "No AI provider could complete {this}."),
    (EgressLedgerError(DETAIL), 503, "The request was not sent to the AI provider, because"),
    (RuntimeError(DETAIL), 500, "{name} failed because of an internal error."),
]


class _FailingGateway:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def structured_completion(self, *_: Any, **__: Any) -> Any:
        raise self._exc


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    member = await make_user(session, "member@example.com")
    workspace = await make_workspace(session, "W", {member: "MEMBER"})
    model = DataModel(workspace_id=workspace.workspace_id, title="Ledger", target_dialect="postgres")
    assignment = TrainerAssignment(workspace_id=workspace.workspace_id, title="Grain", description="Find it.",
                                   expected_graph_invariants={})
    session.add_all([model, assignment])
    await session.commit()
    return {"member": member, "model": model, "assignment": assignment, "workspace": workspace}


#: Each route: its words, and its request.
ROUTES: dict[str, tuple[ai_failures.Feature, Any]] = {
    "transform": (ai_failures.TRANSFORM, lambda w: (
        f"/model/{w['model'].model_id}/transform-paradigm", {"target_paradigm": "DATA_VAULT"})),
    "tutor": (ai_failures.TUTOR, lambda w: (
        "/trainer/socratic/step", {"assignment_id": str(w["assignment"].assignment_id)})),
    "synthesis": (ai_failures.SYNTHESIS, lambda w: (
        "/model/synthesize", {"content": "customers", "workspace_id": str(w["workspace"].workspace_id)})),
}


def _client(session: AsyncSession, exc: Exception) -> AsyncClient:
    client = real_client(session, {get_llm_gateway: lambda: _FailingGateway(exc)})
    # The client sees the response the server sends, a server error included.
    client._transport.raise_app_exceptions = False  # type: ignore[attr-defined]
    return client


async def _ask(session: AsyncSession, w: dict[str, Any], route: str, exc: Exception) -> Response:
    path, body = ROUTES[route][1](w)
    async with _client(session, exc) as c:
        return await c.post(f"/api/v1{path}", json=body, headers=bearer(w["member"]))


def _check_plain(response: Response, status: int, opening: str) -> str:
    """The check, shared by the test and its negative controls; returns the reference."""
    assert response.status_code == status, f"{response.status_code}: {response.text}"
    assert response.text != "Internal Server Error", "a plain server error says nothing"
    detail = response.json()["detail"]
    assert detail.startswith(opening), detail
    assert DETAIL not in detail, "it shows the exception's text"
    reference = re.search(r" Reference: request ([0-9a-f-]{36})\.$", detail)
    assert reference, f"no reference to look for in the log: {detail}"
    return reference.group(1)


def _id(value: object) -> str:
    return type(value).__name__ if isinstance(value, Exception) else ""


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(("exc", "status", "opening"), FAILURES, ids=_id)
async def test_a_failure_is_answered_in_plain_words(
    session, world, caplog: pytest.LogCaptureFixture, route: str, exc: Exception, status: int, opening: str
) -> None:
    feature = ROUTES[route][0]
    ai_failures.logger.addHandler(caplog.handler)  # another test's logging setup may stop propagation
    try:
        response = await _ask(session, world, route, exc)
    finally:
        ai_failures.logger.removeHandler(caplog.handler)
    reference = _check_plain(response, status, opening.format(name=feature.name, this=feature.this))
    assert reference in caplog.text and DETAIL in caplog.text, "the log holds the detail, under the reference"


async def test_a_failed_transform_leaves_the_model_as_it_was(session, world) -> None:
    before = (world["model"].version_number, world["model"].current_paradigm)
    await _ask(session, world, "transform", ProviderAuthError(DETAIL))
    await session.refresh(world["model"])
    assert (world["model"].version_number, world["model"].current_paradigm) == before


@pytest.mark.parametrize("route", ROUTES)
async def test_negative_control_without_the_account_it_is_a_plain_server_error(session, world, monkeypatch,
                                                                              route: str) -> None:
    monkeypatch.setattr(ai_failures, "answered_plainly", lambda *_, **__: contextlib.nullcontext())
    response = await _ask(session, world, route, ProviderAuthError(DETAIL))
    assert (response.status_code, response.text) == (500, "Internal Server Error")
    with pytest.raises(AssertionError):
        _check_plain(response, 502, "The AI provider refused")


async def test_negative_control_an_answer_with_the_exceptions_text_fails_the_check(session, world, monkeypatch) -> None:
    plain = ai_failures.explain
    monkeypatch.setattr(ai_failures, "explain", lambda exc, feature: f"{plain(exc, feature)} {exc}")
    response = await _ask(session, world, "tutor", ProviderAuthError(DETAIL))
    with pytest.raises(AssertionError, match="it shows the exception's text"):
        _check_plain(response, 502, "The AI provider refused")


def test_every_message_is_complete_for_every_feature() -> None:
    """No placeholder reaches a person, and only a job points at the worker log."""
    features = (ai_failures.SYNTHESIS_JOB, ai_failures.SYNTHESIS, ai_failures.TRANSFORM, ai_failures.TUTOR,
                ai_failures.PROVIDER_TEST)
    for feature in features:
        for klass, _ in ai_failures._MESSAGES:
            text = ai_failures.explain(klass.__new__(klass), feature)
            assert "{" not in text and "}" not in text, (feature.name, klass.__name__)
            assert ("worker log" in text) <= (feature is ai_failures.SYNTHESIS_JOB), (feature.name, text)
