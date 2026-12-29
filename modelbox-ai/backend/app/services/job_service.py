"""Async synthesis job service (FR-1.1).

Splits synthesis into: (1) fast job creation on the request path, and (2) the
heavy LLM synthesis, run by a Celery worker via :meth:`process_job`. Keeping
``process_job`` as a plain ``(session, gateway, job_id)`` coroutine makes it
directly testable without a broker.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import SynthesisJob, User
from app.schemas.data_model import SynthesizeRequest
from app.services import ai_failures, row_guard
from app.services.llm_gateway import LLMGateway, ProviderTrace
from app.services.synthesis_engine import SynthesisEngine

logger = logging.getLogger(__name__)

FAILED = "FAILED"


def user_message(exc: BaseException, job_id: uuid.UUID) -> str:
    """The plain-language account of a failed job, stored on it and shown to people."""
    return f"{ai_failures.explain(exc, ai_failures.SYNTHESIS_JOB)} Reference: job {job_id}."


class JobService:
    """Create and process async synthesis jobs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_job(
        self,
        user: User,
        request: SynthesizeRequest,
        workspace_id: uuid.UUID,
    ) -> SynthesisJob:
        """Persist a PENDING job for a (pre-authorized) workspace.

        Text that holds rows is refused here, before it is stored; the
        synthesis checks it again, for a job stored by an earlier release.
        """
        await row_guard.refuse_rows(self._session, [request.content], feature="synthesis", where="the text",
                                    user_id=user.user_id, workspace_id=workspace_id)
        job = SynthesisJob(
            workspace_id=workspace_id,
            user_id=user.user_id,
            status="PENDING",
            prompt=request.content,
            paradigm=str(request.target_paradigm),
            dialect=request.dialect,
        )
        self._session.add(job)
        await self._session.flush()
        return job

    @staticmethod
    async def process_job(
        session: AsyncSession, gateway: LLMGateway, job_id: uuid.UUID
    ) -> str | None:
        """Run synthesis for a job, recording COMPLETED/FAILED + result.

        Safe to call from a worker: opens no transactions of its own beyond
        flush; the caller commits. Returns the job's final status (None for a
        job that does not exist), so the worker can report a failure to Celery
        after committing the FAILED row.
        """
        job = await session.get(SynthesisJob, job_id)
        if job is None:
            logger.warning("process_job: job %s not found", job_id)
            return None

        job.status = "PROCESSING"
        await session.flush()

        trace = ProviderTrace()
        try:
            engine = SynthesisEngine(session, gateway)
            request = SynthesizeRequest(
                source_type="natural_language",  # type: ignore[arg-type]
                content=job.prompt,
                target_paradigm=job.paradigm,  # type: ignore[arg-type]
                dialect=job.dialect,
                workspace_id=job.workspace_id,
            )
            # The worker runs the same synthesis path off the queue, so it owes
            # the ledger the same attribution the HTTP route supplies. The job
            # row carries both, which is why an async synthesis is still
            # accountable to a person rather than to "the worker".
            result = await engine.synthesize(
                request, user_id=job.user_id, trace=trace
            )
            job.result_model_id = result.model_id
            job.status = "COMPLETED"
            job.provider = trace.provider
        except Exception as exc:  # broad: record any failure on the job
            # The detail goes to the log; the job keeps the plain account.
            logger.exception("Synthesis job %s failed", job_id)
            job.status = FAILED
            job.error_message = user_message(exc, job_id)
        # A failed job kept no output, so it names no provider and lists every
        # one it contacted.
        job.also_contacted = [p for p in trace.contacted if p != job.provider]
        await session.flush()
        return str(job.status)
