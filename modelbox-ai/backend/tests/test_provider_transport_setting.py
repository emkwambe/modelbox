"""DISABLE_AIOHTTP_TRANSPORT stops every AI task, and each one says so.

With that variable set, LiteLLM sends through a transport the gateway cannot
count requests in, so the gateway sends nothing. What is held here is that
nobody is left to guess why: a synthesis job, a paradigm transform, a tutor
turn, ``/health`` and the start-up log each name the variable.

A local HTTP server stands in for the provider and counts what reaches it. The
negative control takes away the gateway's own check. Nothing is sent then
either, because the transport still refuses, but the person is told that the
provider is limiting requests.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import litellm
import pytest
import pytest_asyncio
import yaml
from httpx import AsyncClient, Response
from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_llm_gateway
from app.core.config import Settings
from app.models.metadata_store import DataModel, SynthesisJob, TrainerAssignment
from app.services import llm_gateway, provider_transport
from app.services.job_service import JobService
from app.services.llm_gateway import LLMGateway
from tests._egress_doubles import RecordingLedger
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests.test_ledger_counts_requests import CountingProvider

VARIABLE = "DISABLE_AIOHTTP_TRANSPORT"
TASKS = ("unstructured_doc_parsing", "schema_reasoning_and_erd", "socratic_tutoring")


@pytest.fixture
def provider() -> Iterator[CountingProvider]:
    server = CountingProvider(200)
    yield server
    server.close()


@pytest.fixture
def ledger() -> RecordingLedger:
    return RecordingLedger()


@pytest.fixture
def gateway(
    provider: CountingProvider, ledger: RecordingLedger, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> LLMGateway:
    """The real gateway and client libraries, on an appliance with the variable set."""
    monkeypatch.setenv(VARIABLE, "True")
    monkeypatch.setenv("FAKE_PROVIDER_KEY", "not-a-real-key")
    # LiteLLM keeps the clients it made, and one made before the variable was set
    # would still be used.
    litellm.in_memory_llm_clients_cache.flush_cache()
    router = tmp_path / "model_router.yaml"
    router.write_text(yaml.safe_dump({
        "providers": {"p": {
            "type": "anthropic", "default_model": "stand-in-model", "egress": "cloud",
            "base_url": provider.url, "api_key_env": "FAKE_PROVIDER_KEY",
        }},
        "egress_policy": {"cloud": ["cloud"]},
        "task_routing": {t: {"primary": "p", "max_egress_class": "cloud"} for t in TASKS},
    }), encoding="utf-8")
    return LLMGateway(
        Settings(model_router_config_path=str(router), allow_provider_calls=True),  # type: ignore[call-arg]
        ledger=ledger,
    )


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
    job = SynthesisJob(workspace_id=workspace.workspace_id, user_id=member.user_id, status="PENDING",
                       prompt="track customers", paradigm="3NF", dialect="snowflake")
    session.add_all([model, assignment, job])
    await session.commit()
    return {"member": member, "model": model, "assignment": assignment, "job": job}


def _check_named(message: str | None) -> None:
    """The check, shared by the tests and their negative control."""
    assert message is not None, "it failed and said nothing"
    assert VARIABLE in message, f"the message does not name the variable: {message}"
    assert "nothing is sent" in message
    assert "remove it" in message, "and it says what to do"


async def _run_job(session: AsyncSession, gateway: LLMGateway, job_id: uuid.UUID) -> SynthesisJob:
    assert await JobService.process_job(session, gateway, job_id) == "FAILED"
    return (await session.execute(select(SynthesisJob).where(SynthesisJob.job_id == job_id))).scalar_one()


async def test_a_synthesis_job_fails_and_names_the_variable(
    session: AsyncSession, world: dict[str, Any], gateway: LLMGateway, provider: CountingProvider,
    ledger: RecordingLedger,
) -> None:
    job = await _run_job(session, gateway, world["job"].job_id)
    assert job.status == "FAILED"
    _check_named(job.error_message)
    assert provider.requests == []
    assert ledger.rows == [], "nothing was attempted, so nothing is recorded"


async def _transform(client: AsyncClient, world: dict[str, Any]) -> Response:
    return await client.post(f"/api/v1/model/{world['model'].model_id}/transform-paradigm",
                             json={"target_paradigm": "DATA_VAULT"}, headers=bearer(world["member"]))


async def _tutor(client: AsyncClient, world: dict[str, Any]) -> Response:
    return await client.post("/api/v1/trainer/socratic/step",
                             json={"assignment_id": str(world["assignment"].assignment_id)},
                             headers=bearer(world["member"]))


@pytest.mark.parametrize("ask", [_transform, _tutor])
async def test_a_feature_that_answers_in_the_request_names_the_variable(
    ask: Any, session: AsyncSession, world: dict[str, Any], gateway: LLMGateway, provider: CountingProvider
) -> None:
    async with real_client(session, {get_llm_gateway: lambda: gateway}) as client:
        response = await ask(client, world)
    assert response.status_code == 503, response.text
    _check_named(response.json()["detail"])
    assert provider.requests == []


async def test_health_and_the_start_up_log_name_the_variable_once(
    gateway: LLMGateway, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app import main

    monkeypatch.setattr(main, "get_llm_gateway", lambda: gateway)
    app = main.create_app()
    main.logger.addHandler(caplog.handler)  # another test's logging setup may stop propagation
    try:
        async with main.lifespan(app):
            pass
    finally:
        main.logger.removeHandler(caplog.handler)
    logged = {id(r): r.getMessage() for r in caplog.records if r.levelno == logging.WARNING}
    assert sum(VARIABLE in message for message in logged.values()) == 1

    (problem,) = gateway.configuration_problems()
    _check_named(problem)
    for task in gateway.readiness().values():
        assert task["ready"] is False
        _check_named(task["problem"])


@pytest.mark.parametrize("value", ["True", "true", " TRUE ", "False", "false", "0", "1", "yes", ""])
def test_the_gateway_reads_the_variable_as_litellm_does(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Refusing on a value LiteLLM ignores would stop an appliance that works."""
    monkeypatch.setenv(VARIABLE, value)
    assert provider_transport.transport_disabled() is not AsyncHTTPHandler._should_use_aiohttp_transport()


async def test_an_appliance_without_the_variable_is_not_stopped(
    session: AsyncSession, world: dict[str, Any], gateway: LLMGateway, provider: CountingProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(VARIABLE)
    assert gateway.configuration_problems() == []
    assert all(task["ready"] and "problem" not in task for task in gateway.readiness().values())
    await _run_job(session, gateway, world["job"].job_id)  # the stand-in's answer is not a data model
    assert provider.requests != []


async def test_negative_control_without_the_check_the_message_blames_the_provider(
    session: AsyncSession, world: dict[str, Any], gateway: LLMGateway, provider: CountingProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_gateway, "transport_disabled", lambda: False)
    job = await _run_job(session, gateway, world["job"].job_id)
    with pytest.raises(AssertionError, match="does not name the variable: The AI provider is limiting requests"):
        _check_named(job.error_message)
    async with real_client(session, {get_llm_gateway: lambda: gateway}) as client:
        response = await _tutor(client, world)
    with pytest.raises(AssertionError, match="does not name the variable: The AI provider is limiting requests"):
        _check_named(response.json()["detail"])
    assert provider.requests == [], "the transport refuses on its own"
