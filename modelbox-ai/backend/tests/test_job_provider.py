"""A synthesis job names the provider that answered it (migration 0034).

Each case runs a job through ``JobService.process_job`` with the real gateway
and the real database egress ledger; only the provider client is replaced, by
one that answers or fails as scripted. The job row and the ledger are read back
with SQL, and the check is that the job's provider is the provider on the
ledger's final SUCCESS row, or NULL where the ledger has none.

``GET /jobs/{id}`` is then read by a workspace member with a real token.

The cases that can tell the provider that answered from the first one tried are
a first provider that fails, and a repair round answered by another provider.
Negative control: a gateway that reports the first provider it tried, rather
than the one that answered, fails the same check.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.schemas.data_model import (
    ColumnSchema,
    EntitySchema,
    SynthesizedModel,
    SynthesizeRequest,
)
from app.services.job_service import JobService
from app.services.llm_gateway import LLMGateway
from app.services.synthesis_engine import SynthesisEngine
from tests._egress_doubles import StubProviderClient
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

FIRST, SECOND = "first_cloud", "second_cloud"

_ROUTER = {
    "providers": {
        name: {"type": "anthropic", "default_model": "unreachable", "egress": "cloud"}
        for name in (FIRST, SECOND)
    },
    "egress_policy": {"local": ["local"], "cloud": ["local", "cloud"]},
    "task_routing": {
        "unstructured_doc_parsing": {
            "primary": FIRST, "fallback": [SECOND], "max_egress_class": "cloud",
        },
    },
}


class APIConnectionError(Exception):
    """Named as LiteLLM names it, which is what the gateway classifies by."""


def _down() -> APIConnectionError:
    return APIConnectionError("unreachable")


def _model(*, keyed: bool = True) -> SynthesizedModel:
    """One table. Without its key, the linter asks for a repair round."""
    return SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[
            EntitySchema(
                entity_name="customer",
                entity_type="TABLE",  # type: ignore[arg-type]
                columns=[ColumnSchema(name="customer_id", data_type="BIGINT", is_primary_key=keyed,
                                      is_nullable=False, description="Surrogate key.")],
                description="A person who buys.",
            )
        ],
        relationships=[],
    )


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for value in sqlite_session(monkeypatch):
        yield value


def _gateway(tmp_path: Path, outcomes: list[object]) -> tuple[LLMGateway, StubProviderClient]:
    config = tmp_path / "model_router.yaml"
    config.write_text(yaml.safe_dump(_ROUTER), encoding="utf-8")
    gateway = LLMGateway(Settings(  # type: ignore[call-arg]
        model_router_config_path=str(config), allow_provider_calls=True,
    ))
    client = StubProviderClient(outcomes)
    gateway._client = client
    return gateway, client


async def _run_job(session: AsyncSession, tmp_path: Path, outcomes: list[object]
                   ) -> tuple[uuid.UUID, dict[str, str]]:
    """Run one job to its end; its id, and a member's authorization header."""
    user = await make_user(session, "job-provider@example.com")
    workspace = await make_workspace(session, "jobs", {user: "VIEWER"})
    request = SynthesizeRequest(content="track customers", target_paradigm="3NF",  # type: ignore[arg-type]
                                workspace_id=workspace.workspace_id)
    job = await JobService(session).create_job(user, request, workspace.workspace_id)
    # Committed, as the route does: the ledger writes in a session of its own.
    await session.commit()
    gateway, client = _gateway(tmp_path, outcomes)
    await JobService.process_job(session, gateway, job.job_id)
    await session.commit()
    assert len(client.calls) == len(outcomes), "fixture sanity: every scripted outcome was used"
    return job.job_id, bearer(user)


async def _job(session: AsyncSession) -> tuple[str, str | None]:
    row = (await session.execute(text("SELECT status, provider FROM synthesis_jobs"))).one()
    return row.status, row.provider


async def _successes(session: AsyncSession) -> list[str]:
    """The providers on the ledger's SUCCESS rows, oldest first."""
    # SQLite's clock has one-second resolution, so there the insertion order decides.
    order = "rowid" if session.get_bind().dialect.name == "sqlite" else "occurred_at"
    rows = await session.execute(
        text(f"SELECT provider FROM egress_audit WHERE event = 'SUCCESS' ORDER BY {order}")
    )
    return [str(p) for p in rows.scalars()]


async def _check_the_job_names_the_ledgers_final_provider(session: AsyncSession) -> None:
    """The check, shared by the test and its negative control."""
    successes = await _successes(session)
    final = successes[-1] if successes else None
    _, provider = await _job(session)
    assert provider == final, f"the job names {provider!r}; the ledger's final SUCCESS row names {final!r}"


@pytest.mark.parametrize(
    ("outcomes", "status", "successes"),
    [
        pytest.param([_model()], "COMPLETED", [FIRST], id="the-first-answers"),
        pytest.param([_down(), _model()], "COMPLETED", [SECOND], id="the-first-fails"),
        pytest.param([_model(keyed=False), _down(), _model()], "COMPLETED", [FIRST, SECOND],
                     id="another-answers-the-repair"),
        # The repair is discarded because it fixes nothing. Its request is still
        # the last one answered, so it is still the ledger's final SUCCESS row.
        pytest.param([_model(keyed=False), _down(), _model(keyed=False)], "COMPLETED", [FIRST, SECOND],
                     id="another-answers-a-discarded-repair"),
        pytest.param([_model(keyed=False), _down(), _down()], "COMPLETED", [FIRST], id="no-one-answers-the-repair"),
        pytest.param([_down(), _down()], "FAILED", [], id="no-one-answers"),
    ],
)
async def test_the_job_names_the_provider_on_the_ledgers_final_success_row(
    session: AsyncSession, tmp_path: Path, outcomes: list[object], status: str, successes: list[str]
) -> None:
    job_id, member = await _run_job(session, tmp_path, outcomes)
    assert await _successes(session) == successes, "fixture sanity: the ledger is as scripted"
    assert (await _job(session))[0] == status
    await _check_the_job_names_the_ledgers_final_provider(session)

    async with real_client(session) as client:
        response = await client.get(f"/api/v1/jobs/{job_id}", headers=member)
    assert response.status_code == 200, response.text
    assert response.json()["provider"] == (successes[-1] if successes else None)


async def test_a_job_that_fails_after_an_answer_still_names_the_provider(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _refuse(*_: Any, **__: Any) -> Any:
        raise RuntimeError("the model could not be stored")

    monkeypatch.setattr(SynthesisEngine, "_persist", _refuse)
    await _run_job(session, tmp_path, [_down(), _model()])
    assert await _job(session) == ("FAILED", SECOND)
    await _check_the_job_names_the_ledgers_final_provider(session)


async def test_negative_control_recording_the_first_provider_tried_fails_the_check(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = LLMGateway.structured_completion

    async def _report_the_first_tried(self: LLMGateway, task: str, *args: Any, on_answer: Any = None,
                                      **kwargs: Any) -> Any:
        result = await original(self, task, *args, **kwargs)
        on_answer(self.resolve_route(task)[0])
        return result

    monkeypatch.setattr(LLMGateway, "structured_completion", _report_the_first_tried)
    await _run_job(session, tmp_path, [_down(), _model()])
    assert await _successes(session) == [SECOND]
    with pytest.raises(AssertionError, match=f"the job names '{FIRST}'; .* names '{SECOND}'"):
        await _check_the_job_names_the_ledgers_final_provider(session)


async def test_an_error_in_the_callback_is_not_a_provider_failure(tmp_path: Path, session: AsyncSession) -> None:
    """It reaches the caller, and the prompt is not sent to the next provider."""
    gateway, client = _gateway(tmp_path, [_model(), _model()])

    def _broken(_: str) -> None:
        # A name the gateway would fail over on, had the callback run inside its try.
        raise APIConnectionError("the caller's own fault")

    with pytest.raises(APIConnectionError, match="the caller's own fault"):
        await gateway.structured_completion("unstructured_doc_parsing", "orders", SynthesizedModel,
                                            on_answer=_broken)
    assert len(client.calls) == 1
