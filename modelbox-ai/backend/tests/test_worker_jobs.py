"""Synthesis jobs run through the real Celery task, on the worker's own loops.

Each test calls ``app.worker.run_synthesis_job`` as the worker does, so every job
runs in a fresh ``asyncio.run()`` loop with the engine the task builds itself.
The database is the test database (``tests._test_db``), and results are read
back with the database's own driver (``sqlite3``, or ``psycopg2`` on
PostgreSQL), never through the ORM.

- **Consecutive jobs** (PostgreSQL only: an asyncpg pool is what binds to the
  loop that created it): two real jobs in one process, each writing to the real
  egress ledger through the real gateway, with only the provider replaced, both
  complete, each linked to a stored model. Negative control: without the job's
  session factory bound, the ledger opens its session from the process-wide
  pool, and the second job fails.
- **Failure reporting**: a job whose synthesis fails is committed FAILED and
  reported to Celery as failed. Negative control: a task that returns normally
  after a failure is recorded by Celery as a success.
- **What a person is told**: the job stores a plain account of what failed and
  what to do; the exception's own text goes to the log, not the job. Negative
  controls: storing the exception's text puts the developer detail on the job,
  and a message with that text in it, a status code included, fails the check.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import worker
from app.core import database
from app.core.config import Settings
from app.core.security import hash_password
from app.models.metadata_store import (
    Base,
    SynthesisJob,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.data_model import ColumnSchema, EntitySchema, SynthesizedModel
from app.services import job_service
from app.services.egress_ledger import EgressLedgerError
from app.services.llm_gateway import (
    EgressPolicyError,
    EgressResidencyError,
    LLMGateway,
    LLMRouterError,
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderCallsDisabledError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitError,
    ProviderRequestTooLargeError,
    ProviderSchemaError,
    UnclassifiedProviderError,
)
from tests._egress_doubles import StubProviderClient
from tests._test_db import DATABASE_ENV, make_test_database_url

_POSTGRES = pytest.mark.skipif(
    not os.environ.get(DATABASE_ENV),
    reason="an asyncpg pool binds to its event loop; SQLite cannot show it",
)

# The developer detail a second job in one worker used to store and show: the
# ledger's refusal, quoting the event-loop error underneath it.
_LOOP_DETAIL = (
    "could not record an egress attempt for task 'unstructured_doc_parsing' to "
    "provider 'anthropic_cloud', so the request was not made: Task got Future "
    "<Future pending> attached to a different loop"
)


# --- The database the worker uses ----------------------------------------------


@pytest.fixture
def worker_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A fresh database, set as the one both the worker and the process use."""
    url = make_test_database_url(tmp_path / "worker.db")
    monkeypatch.setattr(worker.settings, "database_url", url)
    monkeypatch.setattr(database.settings, "database_url", url)
    database.get_engine.cache_clear()
    database.get_sessionmaker.cache_clear()
    asyncio.run(_create_schema(url))
    yield url
    # A process-wide engine created by a negative control is bound to a loop
    # that has closed, so it cannot be disposed from here; the database is
    # dropped with its connections by the conftest teardown.
    database.get_engine.cache_clear()
    database.get_sessionmaker.cache_clear()


async def _create_schema(url: str) -> None:
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _seed_jobs(url: str, count: int) -> list[uuid.UUID]:
    """``count`` PENDING jobs, each in a workspace of its own, so ledger rows
    can be attributed to the job that wrote them."""
    engine = create_async_engine(url)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    job_ids: list[uuid.UUID] = []
    async with maker() as session:
        for index in range(count):
            user = User(email=f"worker-{index}-{uuid.uuid4().hex[:8]}@example.com",
                        hashed_password=hash_password("pw"))
            workspace = Workspace(name=f"worker workspace {index}")
            session.add_all([user, workspace])
            await session.flush()
            session.add(WorkspaceMember(workspace_id=workspace.workspace_id,
                                        user_id=user.user_id, role="OWNER"))
            job = SynthesisJob(workspace_id=workspace.workspace_id, user_id=user.user_id,
                               status="PENDING", prompt="track customers",
                               paradigm="3NF", dialect="snowflake")
            session.add(job)
            await session.flush()
            job_ids.append(job.job_id)
        await session.commit()
    await engine.dispose()
    return job_ids


def _query(url: str, sql: str) -> list[tuple[Any, ...]]:
    """Rows read with the database's own driver, not the ORM."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        with sqlite3.connect(str(parsed.database)) as conn:
            return conn.execute(sql).fetchall()
    import psycopg2

    conn = psycopg2.connect(host=parsed.host, port=parsed.port, user=parsed.username,
                            password=parsed.password, dbname=parsed.database)
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql)
            return [tuple(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def _as_uuid(value: object) -> uuid.UUID | None:
    # SQLite stores a Uuid as 32 hex digits, PostgreSQL as a uuid; both parse.
    return None if value is None else uuid.UUID(str(value))


def _jobs(url: str) -> dict[uuid.UUID, tuple[str, uuid.UUID | None, str | None]]:
    rows = _query(url, "SELECT job_id, status, result_model_id, error_message FROM synthesis_jobs")
    return {_as_uuid(j): (s, _as_uuid(m), e) for j, s, m, e in rows}  # type: ignore[misc]


# --- Consecutive jobs on the real ledger ------------------------------------------


_ROUTER = {
    "providers": {
        "stub_cloud": {"type": "anthropic", "default_model": "unreachable", "egress": "cloud"},
    },
    "egress_policy": {"local": ["local"], "cloud": ["local", "cloud"]},
    "task_routing": {
        "unstructured_doc_parsing": {"primary": "stub_cloud", "max_egress_class": "cloud"},
    },
}


def _synthesized() -> SynthesizedModel:
    return SynthesizedModel(
        paradigm="3NF",  # type: ignore[arg-type]
        entities=[
            EntitySchema(
                entity_name="customer",
                entity_type="TABLE",  # type: ignore[arg-type]
                columns=[
                    ColumnSchema(name="customer_id", data_type="BIGINT", is_primary_key=True,
                                 is_nullable=False, description="Surrogate key."),
                    ColumnSchema(name="email", data_type="VARCHAR(255)",
                                 description="Contact address."),
                ],
                description="A person who buys.",
            )
        ],
        relationships=[],
    )


def _real_gateway(tmp_path: Path) -> tuple[LLMGateway, StubProviderClient]:
    """The real gateway and its real database ledger; only the provider is replaced."""
    config = tmp_path / "model_router.yaml"
    config.write_text(yaml.safe_dump(_ROUTER), encoding="utf-8")
    gateway = LLMGateway(Settings(  # type: ignore[call-arg]
        model_router_config_path=str(config), allow_provider_calls=True,
    ))
    client = StubProviderClient([_synthesized() for _ in range(8)])
    gateway._client = client
    return gateway, client


def _run_consecutive(url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                     ) -> tuple[list[uuid.UUID], list[BaseException | None]]:
    gateway, _ = _real_gateway(tmp_path)
    monkeypatch.setattr(worker, "get_llm_gateway", lambda: gateway)
    job_ids = asyncio.run(_seed_jobs(url, 2))
    raised: list[BaseException | None] = []
    for job_id in job_ids:
        try:
            assert worker.run_synthesis_job(str(job_id)) == str(job_id)
            raised.append(None)
        except worker.SynthesisJobFailed as exc:
            raised.append(exc)
    return job_ids, raised


def _check_both_completed_on_the_ledger(url: str, job_ids: list[uuid.UUID]) -> None:
    """The check, shared by the test and its negative control."""
    jobs = _jobs(url)
    models = {_as_uuid(m) for (m,) in _query(url, "SELECT model_id FROM data_models")}
    ledger = _query(url, "SELECT workspace_id, event FROM egress_audit")
    providers = {_as_uuid(j): p for j, p in _query(url, "SELECT job_id, provider FROM synthesis_jobs")}
    workspaces = {_as_uuid(j): _as_uuid(w) for j, w in
                  _query(url, "SELECT job_id, workspace_id FROM synthesis_jobs")}
    for number, job_id in enumerate(job_ids, start=1):
        status, model_id, error = jobs[job_id]
        assert status == "COMPLETED", f"job {number} ended {status}: {error}"
        # A completed job links to a model that is stored.
        assert model_id is not None, f"job {number} completed linked to no model"
        assert model_id in models, f"job {number} links to {model_id}, which is not stored"
        events = [e for w, e in ledger if _as_uuid(w) == workspaces[job_id]]
        attempts, successes = events.count("ATTEMPT"), events.count("SUCCESS")
        assert attempts >= 1 and attempts == successes, (
            f"job {number} wrote {events} to the egress ledger"
        )
        # Committed by the worker; test_job_provider.py covers which one it is.
        assert providers[job_id] == "stub_cloud", f"job {number} names provider {providers[job_id]!r}"


@_POSTGRES
def test_two_consecutive_jobs_in_one_worker_both_complete_on_the_real_ledger(
    worker_db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_ids, raised = _run_consecutive(worker_db, tmp_path, monkeypatch)
    assert raised == [None, None]
    _check_both_completed_on_the_ledger(worker_db, job_ids)


@_POSTGRES
def test_negative_control_the_process_wide_pool_fails_the_second_job(
    worker_db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The job's factory is not bound, so the ledger and the audit log open their
    # sessions from the process-wide engine, as before the fix.
    monkeypatch.setattr(worker, "task_sessionmaker", lambda _maker: contextlib.nullcontext())
    job_ids, raised = _run_consecutive(worker_db, tmp_path, monkeypatch)
    assert raised[0] is None and isinstance(raised[1], worker.SynthesisJobFailed)
    # It is the ledger that refused, before the request was sent.
    _, _, error = _jobs(worker_db)[job_ids[1]]
    assert error == job_service.user_message(EgressLedgerError("x"), job_ids[1])
    with pytest.raises(AssertionError, match="job 2 ended FAILED"):
        _check_both_completed_on_the_ledger(worker_db, job_ids)


# --- A failed job, as Celery and as a person see it -------------------------------


class _FailingGateway:
    """A gateway whose provider call fails with the given exception."""

    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def structured_completion(self, *_: Any, **__: Any) -> Any:
        raise self._exc


def _failed_job(url: str, monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> uuid.UUID:
    monkeypatch.setattr(worker, "get_llm_gateway", lambda: _FailingGateway(exc))
    (job_id,) = asyncio.run(_seed_jobs(url, 1))
    return job_id


def _check_celery_records_a_failure(url: str, job_id: uuid.UUID, state: str) -> None:
    """The check, shared by the test and its negative control."""
    assert _jobs(url)[job_id][0] == "FAILED", "the FAILED row was not committed"
    assert state == "FAILURE", f"Celery recorded the failed job as {state}"


def test_a_failed_job_is_reported_to_celery_as_failed(
    worker_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = _failed_job(worker_db, monkeypatch, ProviderAuthError("401 from provider"))
    result = worker.run_synthesis_job.apply(args=[str(job_id)])
    _check_celery_records_a_failure(worker_db, job_id, result.state)
    assert isinstance(result.result, worker.SynthesisJobFailed)


def test_negative_control_returning_after_a_failure_reads_as_success(
    worker_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "_report", lambda job_id, _status: job_id)
    job_id = _failed_job(worker_db, monkeypatch, ProviderAuthError("401 from provider"))
    result = worker.run_synthesis_job.apply(args=[str(job_id)])
    with pytest.raises(AssertionError, match="Celery recorded the failed job as SUCCESS"):
        _check_celery_records_a_failure(worker_db, job_id, result.state)


@contextlib.contextmanager
def _job_service_log(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    # The worker's logging configuration stops `app.*` records propagating to
    # the root logger, where caplog listens, so its handler is attached here.
    target = logging.getLogger(job_service.__name__)
    target.addHandler(caplog.handler)
    try:
        yield
    finally:
        target.removeHandler(caplog.handler)


def _check_the_person_sees_a_plain_account(url: str, job_id: uuid.UUID, log: str) -> None:
    """The check, shared by the test and its negative control."""
    error = _jobs(url)[job_id][2] or ""
    for detail in ("Future", "different loop", "egress attempt for task"):
        assert detail not in error, f"the job shows developer detail: {error!r}"
    assert error.startswith("The request was not sent to the AI provider"), error
    assert "an operator should check the worker log" in error
    assert error.endswith(f"Reference: job {job_id}.")
    assert "attached to a different loop" in log, "the detail is not in the worker log"


def test_a_failed_job_stores_a_plain_account_and_logs_the_detail(
    worker_db: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    job_id = _failed_job(worker_db, monkeypatch, EgressLedgerError(_LOOP_DETAIL))
    with _job_service_log(caplog), caplog.at_level(logging.ERROR):
        worker.run_synthesis_job.apply(args=[str(job_id)])
    _check_the_person_sees_a_plain_account(worker_db, job_id, caplog.text)


def test_negative_control_storing_the_exception_text_shows_developer_detail(
    worker_db: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(job_service, "user_message", lambda exc, _job_id: str(exc))
    job_id = _failed_job(worker_db, monkeypatch, EgressLedgerError(_LOOP_DETAIL))
    with _job_service_log(caplog), caplog.at_level(logging.ERROR):
        worker.run_synthesis_job.apply(args=[str(job_id)])
    with pytest.raises(AssertionError, match="the job shows developer detail"):
        _check_the_person_sees_a_plain_account(worker_db, job_id, caplog.text)


# --- Which account each failure gets --------------------------------------------


# The message ends with the job's ID, and a random ID can contain "403". This one
# has no two digits together, so it contains no status code.
_JOB_ID = uuid.UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")

_ACCOUNTS: list[tuple[BaseException, str]] = [
    (ProviderCallsDisabledError("gate closed"), "Synthesis needs an AI provider"),
    (ProviderAuthError("401"), "The AI provider refused this appliance's key"),
    (ProviderPermissionError("403"), "The AI provider accepted this appliance's key but"),
    (ProviderNotFoundError("404"), "The AI provider could not find the model or the workspace"),
    (ProviderRequestTooLargeError("413"), "The request was too large for the AI provider"),
    (ProviderBadRequestError("400"), "The AI provider refused the request as invalid"),
    (ProviderRateLimitError("429"), "The AI provider is limiting requests"),
    (ProviderSchemaError("bad json"), "The AI provider answered, but"),
    (EgressResidencyError("eu only"), "No AI provider allowed by this appliance's"),
    (EgressPolicyError("no class"), "This appliance's provider routing is misconfigured"),
    (EgressLedgerError("ledger down"), "The request was not sent to the AI provider"),
    (UnclassifiedProviderError("odd"), "No AI provider could complete the synthesis"),
    (LLMRouterError("exhausted"), "No AI provider could complete the synthesis"),
    (KeyError("model_id"), "Synthesis failed because of an internal error"),
]


def _account_id(value: object) -> str:
    return type(value).__name__ if isinstance(value, BaseException) else ""


def _check_the_text_is_not_shown(exc: BaseException, message: str) -> None:
    """The check, shared by the test and its negative control."""
    assert str(exc) not in message, f"the message shows the exception's text: {message}"


@pytest.mark.parametrize(("exc", "opening"), _ACCOUNTS, ids=_account_id)
def test_each_failure_gets_its_own_account_and_never_its_text(
    exc: BaseException, opening: str
) -> None:
    assert str(exc) not in str(_JOB_ID), "the job ID itself contains the text looked for"
    message = job_service.user_message(exc, _JOB_ID)
    assert message.startswith(opening), message
    _check_the_text_is_not_shown(exc, message)
    assert message.endswith(f"Reference: job {_JOB_ID}.")


@pytest.mark.parametrize("exc", [exc for exc, _ in _ACCOUNTS], ids=_account_id)
def test_negative_control_a_message_with_the_exceptions_text_fails_the_check(
    exc: BaseException,
) -> None:
    message = job_service.user_message(exc, _JOB_ID).replace("Reference:", f"{exc} Reference:")
    with pytest.raises(AssertionError, match="the message shows the exception's text"):
        _check_the_text_is_not_shown(exc, message)
