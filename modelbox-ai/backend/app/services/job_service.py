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
from app.services.egress_ledger import EgressLedgerError
from app.services.llm_gateway import (
    EgressPolicyError,
    EgressResidencyError,
    LLMGateway,
    LLMRouterError,
    NoConfiguredProviderError,
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderCallsDisabledError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitError,
    ProviderRequestTooLargeError,
    ProviderSchemaError,
    ProviderTrace,
    ProviderTransportDisabledError,
    describe_supported,
)
from app.services.provider_transport import TRANSPORT_DISABLED_MESSAGE
from app.services.synthesis_engine import SynthesisEngine

logger = logging.getLogger(__name__)

FAILED = "FAILED"

# What a person is told when a synthesis job fails: what failed and what to do,
# in that order. The exception's own text is for the worker log, which records
# it in full; it names internals (event loops, pools, provider SDK classes) and
# is never stored on the job. First match wins, so a subclass precedes its base.
_USER_MESSAGES: tuple[tuple[type[BaseException], str], ...] = (
    (
        ProviderCallsDisabledError,
        (
            "Synthesis needs an AI provider, and calls to AI providers are turned "
            "off on this appliance. An operator can turn them on by setting "
            "MODELBOX_ALLOW_PROVIDER_CALLS=1."
        ),
    ),
    (ProviderTransportDisabledError, TRANSPORT_DISABLED_MESSAGE),
    (
        ProviderAuthError,
        (
            "The AI provider refused this appliance's key. An operator should "
            "check the provider key in the appliance's configuration, then try again."
        ),
    ),
    (
        ProviderPermissionError,
        (
            "The AI provider accepted this appliance's key but did not permit the "
            "request. An operator should check what the key, its account and its "
            "workspace are allowed to use, then try again."
        ),
    ),
    (
        ProviderNotFoundError,
        (
            "The AI provider could not find the model or the workspace this "
            "appliance asked for. An operator should check that the provider still "
            "offers the configured model, which /health names, and that the "
            "workspace ID is right if one is set, then try again."
        ),
    ),
    (
        ProviderRequestTooLargeError,
        (
            "The request was too large for the AI provider. Shorten the "
            "description, then try again. An operator can check the configured "
            "model's input limit."
        ),
    ),
    (
        ProviderBadRequestError,
        (
            "The AI provider refused the request as invalid. An operator should "
            "check that the configured model, which /health names, accepts this "
            "appliance's requests, and that the provider account has credit. The "
            "provider's reply is in the worker log."
        ),
    ),
    (
        ProviderRateLimitError,
        (
            "The AI provider is limiting requests at the moment. Wait a few "
            "minutes, then try again."
        ),
    ),
    (
        ProviderSchemaError,
        (
            "The AI provider answered, but its answer could not be read as a data "
            "model. Try again, or describe the model differently."
        ),
    ),
    (
        EgressResidencyError,
        (
            "No AI provider allowed by this appliance's data-residency settings "
            "could take this request. An operator should check the provider routing."
        ),
    ),
    (
        EgressPolicyError,
        (
            "This appliance's provider routing is misconfigured, so the request "
            "was not sent. An operator should check the provider routing."
        ),
    ),
    (
        EgressLedgerError,
        (
            "The request was not sent to the AI provider, because the appliance "
            "could not record it in its egress ledger first. Try again; if it "
            "fails again, an operator should check the worker log."
        ),
    ),
    (
        LLMRouterError,
        (
            "No AI provider could complete the synthesis. An operator should "
            "check that a provider is configured for synthesis, then try again."
        ),
    ),
)

_INTERNAL_ERROR = (
    "Synthesis failed because of an internal error. Try again; if it fails "
    "again, an operator can find the details in the worker log."
)


def user_message(exc: BaseException, job_id: uuid.UUID) -> str:
    """The plain-language account of a failed job, stored on it and shown to people."""
    if isinstance(exc, NoConfiguredProviderError):
        # Built from the router configuration, not from the exception's text:
        # which providers the task can use, and the variable that sets each.
        return (
            f"No AI provider is configured for {exc.label}. It can use "
            f"{describe_supported(exc.supported)}. An operator can set one of "
            f"these in the appliance's .env file, then restart it. "
            f"Reference: job {job_id}."
        )
    message = next(
        (text for klass, text in _USER_MESSAGES if isinstance(exc, klass)),
        _INTERNAL_ERROR,
    )
    return f"{message} Reference: job {job_id}."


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
        """Persist a PENDING job for a (pre-authorized) workspace."""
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
