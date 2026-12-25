"""A synthesis job names the provider whose output it kept, and the others (0034).

Each case runs a job through ``JobService.process_job`` with the real gateway
and the real database egress ledger; only the provider client is replaced, by
one that answers or fails as scripted. Every scripted answer writes its
provider's name into the model's description, so the stored model says whose
output was kept, independently of what the job claims. The check, read back with
SQL:

* the job's ``provider`` is the one that wrote the stored model, or NULL when
  no model was stored;
* ``also_contacted`` is every other provider with an ATTEMPT row in the egress
  ledger, in order of first contact.

``GET /jobs/{id}`` is then read by a workspace member with a real token.

Negative controls, each failing the same check: naming the last provider to
answer (the discarded repair's), and naming the first provider tried.
"""

from __future__ import annotations

import json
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
from app.services.llm_gateway import LLMGateway, ProviderTrace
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


def _model(by: str, *, keyed: bool = True) -> SynthesizedModel:
    """One table, described by the provider that wrote it. Without its key, the
    linter asks for a repair round."""
    return SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[
            EntitySchema(
                entity_name="customer",
                entity_type="TABLE",  # type: ignore[arg-type]
                columns=[ColumnSchema(name="customer_id", data_type="BIGINT", is_primary_key=keyed,
                                      is_nullable=False, description="Surrogate key.")],
                description=by,
            )
        ],
        relationships=[],
    )


# The first provider's model needs a repair, which it is too unreachable to give;
# the second answers, and its repair fixes nothing, so it is discarded.
def _discarded_repair() -> list[object]:
    return [_model(FIRST, keyed=False), _down(), _model(SECOND, keyed=False)]


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for value in sqlite_session(monkeypatch):
        yield value


async def _run_job(session: AsyncSession, tmp_path: Path, outcomes: list[object]
                   ) -> tuple[uuid.UUID, dict[str, str]]:
    """Run one job to its end; its id, and a member's authorization header."""
    config = tmp_path / "model_router.yaml"
    config.write_text(yaml.safe_dump(_ROUTER), encoding="utf-8")
    gateway = LLMGateway(Settings(  # type: ignore[call-arg]
        model_router_config_path=str(config), allow_provider_calls=True,
    ))
    client = StubProviderClient(outcomes)
    gateway._client = client

    user = await make_user(session, "job-provider@example.com")
    workspace = await make_workspace(session, "jobs", {user: "VIEWER"})
    request = SynthesizeRequest(content="track customers", target_paradigm="3NF",  # type: ignore[arg-type]
                                workspace_id=workspace.workspace_id)
    job = await JobService(session).create_job(user, request, workspace.workspace_id)
    # Committed, as the route does: the ledger writes in a session of its own.
    await session.commit()
    await JobService.process_job(session, gateway, job.job_id)
    await session.commit()
    assert len(client.calls) == len(outcomes), "fixture sanity: every scripted outcome was used"
    return job.job_id, bearer(user)


async def _job(session: AsyncSession) -> tuple[str, str | None, list[str] | None]:
    row = (await session.execute(text("SELECT status, provider, also_contacted FROM synthesis_jobs"))).one()
    others = row.also_contacted
    return row.status, row.provider, json.loads(others) if isinstance(others, str) else others


async def _ledger(session: AsyncSession, event: str) -> list[str]:
    """The providers on the ledger's rows of one event, oldest first."""
    # SQLite's clock has one-second resolution, so there the insertion order decides.
    order = "rowid" if session.get_bind().dialect.name == "sqlite" else "occurred_at"
    rows = await session.execute(
        text(f"SELECT provider FROM egress_audit WHERE event = :event ORDER BY {order}"), {"event": event}
    )
    return [str(p) for p in rows.scalars()]


async def _author_of_the_stored_model(session: AsyncSession) -> str | None:
    return (await session.execute(text("SELECT description FROM model_entities"))).scalar_one_or_none()


async def _check_the_job_against_the_model_and_the_ledger(session: AsyncSession) -> None:
    """The check, shared by the test and its negative controls."""
    author = await _author_of_the_stored_model(session)
    _, provider, others = await _job(session)
    assert provider == author, f"the job names {provider!r}; the stored model came from {author!r}"
    contacted = list(dict.fromkeys(await _ledger(session, "ATTEMPT")))
    assert others == [p for p in contacted if p != author], (
        f"the job lists {others} as also contacted; the ledger shows {contacted}"
    )


@pytest.mark.parametrize(
    ("outcomes", "status", "provider", "others"),
    [
        pytest.param([_model(FIRST)], "COMPLETED", FIRST, [], id="the-first-answers"),
        pytest.param([_down(), _model(SECOND)], "COMPLETED", SECOND, [FIRST], id="the-first-fails"),
        pytest.param([_model(FIRST, keyed=False), _model(FIRST)], "COMPLETED", FIRST, [],
                     id="the-first-repairs-its-own"),
        pytest.param([_model(FIRST, keyed=False), _down(), _model(SECOND)], "COMPLETED", SECOND, [FIRST],
                     id="another-answers-the-repair"),
        pytest.param(_discarded_repair(), "COMPLETED", FIRST, [SECOND], id="another-answers-a-discarded-repair"),
        pytest.param([_model(FIRST, keyed=False), _down(), _down()], "COMPLETED", FIRST, [SECOND],
                     id="no-one-answers-the-repair"),
        pytest.param([_down(), _down()], "FAILED", None, [FIRST, SECOND], id="no-one-answers"),
    ],
)
async def test_the_job_names_the_provider_whose_output_was_kept_and_lists_the_others(
    session: AsyncSession, tmp_path: Path, outcomes: list[object], status: str, provider: str | None,
    others: list[str]
) -> None:
    job_id, member = await _run_job(session, tmp_path, outcomes)
    assert await _job(session) == (status, provider, others)
    await _check_the_job_against_the_model_and_the_ledger(session)

    async with real_client(session) as client:
        response = await client.get(f"/api/v1/jobs/{job_id}", headers=member)
    assert response.status_code == 200, response.text
    assert (response.json()["provider"], response.json()["also_contacted"]) == (provider, others)


async def test_a_job_that_fails_after_an_answer_names_no_provider_and_lists_every_one(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing was kept, so none is named; both were sent the prompt, so both are listed."""

    async def _refuse(*_: Any, **__: Any) -> Any:
        raise RuntimeError("the model could not be stored")

    monkeypatch.setattr(SynthesisEngine, "_persist", _refuse)
    await _run_job(session, tmp_path, [_down(), _model(SECOND)])
    assert await _job(session) == ("FAILED", None, [FIRST, SECOND])
    await _check_the_job_against_the_model_and_the_ledger(session)


async def test_a_job_that_has_not_run_names_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "pending@example.com")
    workspace = await make_workspace(session, "jobs", {user: "VIEWER"})
    request = SynthesizeRequest(content="orders", target_paradigm="3NF",  # type: ignore[arg-type]
                                workspace_id=workspace.workspace_id)
    await JobService(session).create_job(user, request, workspace.workspace_id)
    assert await _job(session) == ("PENDING", None, None)


async def test_negative_control_naming_the_last_provider_to_answer_fails_the_check(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without `keep`, the trace names whichever provider answered last.
    monkeypatch.setattr(ProviderTrace, "keep", lambda self, provider: None)
    await _run_job(session, tmp_path, _discarded_repair())
    assert (await _ledger(session, "SUCCESS"))[-1] == SECOND, "fixture sanity: the second answered last"
    with pytest.raises(AssertionError, match=f"the job names '{SECOND}'; the stored model came from '{FIRST}'"):
        await _check_the_job_against_the_model_and_the_ledger(session)


async def test_negative_control_naming_the_first_provider_tried_fails_the_check(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _name_the_first_tried(self: ProviderTrace, provider: str) -> None:
        self.provider = self.contacted[0]

    monkeypatch.setattr(ProviderTrace, "answered", _name_the_first_tried)
    await _run_job(session, tmp_path, [_down(), _model(SECOND)])
    with pytest.raises(AssertionError, match=f"the job names '{FIRST}'; the stored model came from '{SECOND}'"):
        await _check_the_job_against_the_model_and_the_ledger(session)
