"""A synthesis job request that omits an optional field is stored with its default.

The request goes through ``POST /jobs/synthesize`` as a member with a real
token, and the job row is read back with SQL. Negative control: with the default
left as an enum member, as Pydantic leaves a default it was not asked to
validate, the database refuses the row.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.jobs import get_job_enqueuer
from app.schemas.data_model import Paradigm, SynthesizeRequest
from app.services.job_service import JobService
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for value in sqlite_session(monkeypatch):
        yield value


async def _check_the_stored_paradigm(session: AsyncSession, sent: dict[str, str], stored: str) -> None:
    """The check, shared by the test and its negative control."""
    user = await make_user(session, "caller@example.com")
    workspace = await make_workspace(session, "W", {user: "MEMBER"})
    await session.commit()
    body = {"content": "track orders", "workspace_id": str(workspace.workspace_id), **sent}
    async with real_client(session, {get_job_enqueuer: lambda: lambda job_id: None}) as client:
        response = await client.post("/api/v1/jobs/synthesize", json=body, headers=bearer(user))
    assert response.status_code == 202, response.text
    rows = (await session.execute(text("SELECT status, paradigm FROM synthesis_jobs"))).all()
    assert [tuple(row) for row in rows] == [("PENDING", stored)]


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        pytest.param({}, "KIMBALL", id="omitted"),
        pytest.param({"target_paradigm": "3NF"}, "3NF", id="given"),
    ],
)
async def test_a_job_is_stored_with_the_paradigm_given_or_the_default(
    session: AsyncSession, sent: dict[str, str], stored: str
) -> None:
    await _check_the_stored_paradigm(session, sent, stored)


def test_an_omitted_field_and_its_default_sent_are_the_same_request() -> None:
    omitted = SynthesizeRequest(content="x")
    sent = SynthesizeRequest(content="x", target_paradigm="KIMBALL",  # type: ignore[arg-type]
                             source_type="natural_language")  # type: ignore[arg-type]
    for field in ("target_paradigm", "source_type"):
        assert str(getattr(omitted, field)) == str(getattr(sent, field)), field


async def test_negative_control_a_default_left_as_a_member_is_refused(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = JobService.create_job

    async def _with_an_unvalidated_default(self: JobService, user: Any, request: Any, workspace_id: Any) -> Any:
        request.target_paradigm = Paradigm.KIMBALL
        return await original(self, user, request, workspace_id)

    monkeypatch.setattr(JobService, "create_job", _with_an_unvalidated_default)
    with pytest.raises(IntegrityError, match="ck_synthesis_jobs_paradigm"):
        await _check_the_stored_paradigm(session, {}, "KIMBALL")
