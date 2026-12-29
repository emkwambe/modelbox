"""What a person is told when an AI feature fails: what failed and what to do.

One set of messages for every feature that asks a provider, whether it answers
from a job or in the request, so the same failure reads the same way in each.
The exception's own text is for the log, which records it in full; it names
internals (event loops, pools, provider SDK classes) and is never shown.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace

from fastapi import HTTPException, status

from app.services.egress_ledger import EgressLedgerError
from app.services.llm_gateway import (
    EgressPolicyError,
    EgressResidencyError,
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
    ProviderTransportDisabledError,
    describe_supported,
)
from app.services.provider_transport import TRANSPORT_DISABLED_MESSAGE
from app.services.row_guard import RowsRefused

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Feature:
    """An AI feature, in the words its messages use."""

    #: As it starts a sentence: "Synthesis".
    name: str
    #: As it stands inside one: "the synthesis".
    this: str
    #: What a provider is configured for: "synthesis".
    task: str
    #: What to do when the request is too large for the provider.
    shorten: str
    #: What the answer could not be read as, and what to do about it.
    unreadable: str
    #: Where an operator finds the detail: a job runs in the worker.
    log: str = "backend log"


SYNTHESIS = Feature(
    "Synthesis", "the synthesis", "synthesis",
    shorten="Shorten the description, then try again.",
    unreadable="its answer could not be read as a data model. Try again, or describe the model differently.")
SYNTHESIS_JOB = replace(SYNTHESIS, log="worker log")
TRANSFORM = Feature(
    "The transformation", "the transformation", "paradigm transformation",
    shorten="Transform a smaller model.",
    unreadable="its answer could not be read as a data model. The model is unchanged. Try again.")
TUTOR = Feature(
    "The tutor", "the tutor's answer", "the trainer",
    shorten="Start a new conversation, then try again.",
    unreadable="its answer could not be read as a question. Try again.")
PROVIDER_TEST = Feature(
    "The provider test", "the provider test", "synthesis",
    shorten="An operator should check the provider routing.",
    unreadable="its answer was not in the form this appliance asks for. An operator should check that the "
               "configured model supports structured answers.")

# First match wins, so a subclass precedes its base.
_MESSAGES: tuple[tuple[type[BaseException], str], ...] = (
    (ProviderCallsDisabledError, (
        "{f.name} needs an AI provider, and calls to AI providers are turned off on this appliance. "
        "An operator can turn them on by setting MODELBOX_ALLOW_PROVIDER_CALLS=1.")),
    (ProviderTransportDisabledError, TRANSPORT_DISABLED_MESSAGE),
    (ProviderAuthError, (
        "The AI provider refused this appliance's key. An operator should check the provider key in the "
        "appliance's configuration, then try again.")),
    (ProviderPermissionError, (
        "The AI provider accepted this appliance's key but did not permit the request. An operator should "
        "check what the key, its account and its workspace are allowed to use, then try again.")),
    (ProviderNotFoundError, (
        "The AI provider could not find the model or the workspace this appliance asked for. An operator "
        "should check that the provider still offers the configured model, which /health names, and that the "
        "workspace ID is right if one is set, then try again.")),
    (ProviderRequestTooLargeError, (
        "The request was too large for the AI provider. {f.shorten} An operator can check the configured "
        "model's input limit.")),
    (ProviderBadRequestError, (
        "The AI provider refused the request as invalid. An operator should check that the configured model, "
        "which /health names, accepts this appliance's requests, and that the provider account has credit. "
        "The provider's reply is in the {f.log}.")),
    (ProviderRateLimitError, (
        "The AI provider is limiting requests at the moment. Wait a few minutes, then try again.")),
    (ProviderSchemaError, "The AI provider answered, but {f.unreadable}"),
    (EgressResidencyError, (
        "No AI provider allowed by this appliance's data-residency settings could take this request. An "
        "operator should check the provider routing.")),
    (EgressPolicyError, (
        "This appliance's provider routing is misconfigured, so the request was not sent. An operator should "
        "check the provider routing.")),
    (EgressLedgerError, (
        "The request was not sent to the AI provider, because the appliance could not record it in its egress "
        "ledger first. Try again; if it fails again, an operator should check the {f.log}.")),
    (LLMRouterError, (
        "No AI provider could complete {f.this}. An operator should check that a provider is configured for "
        "{f.task}, then try again.")),
)

_INTERNAL_ERROR = (
    "{f.name} failed because of an internal error. Try again; if it fails again, an operator can find the "
    "details in the {f.log}."
)

#: Every failure the gateway raises for its own reasons.
GATEWAY_FAILURES = (LLMRouterError, ProviderCallsDisabledError, EgressLedgerError)

# The provider answered, and its answer is the failure. Everything else is this
# appliance's configuration, or a provider that may recover.
_BAD_GATEWAY = (ProviderAuthError, ProviderPermissionError, ProviderNotFoundError, ProviderRequestTooLargeError,
                ProviderBadRequestError, ProviderSchemaError)


def explain(exc: BaseException, feature: Feature) -> str:
    """The plain account of ``exc``, without a reference."""
    if isinstance(exc, RowsRefused):
        return str(exc)  # Written for the person who asked, and quotes nothing.
    if isinstance(exc, NoConfiguredProviderError):
        # Built from the router configuration, not from the exception's text:
        # which providers the task can use, and the variable that sets each.
        return (
            f"No AI provider is configured for {exc.label}. It can use "
            f"{describe_supported(exc.supported)}. An operator can set one of "
            f"these in the appliance's .env file, then restart it."
        )
    text = next((text for klass, text in _MESSAGES if isinstance(exc, klass)), _INTERNAL_ERROR)
    return text.format(f=feature)


def _status(exc: Exception) -> int:
    if isinstance(exc, _BAD_GATEWAY):
        return status.HTTP_502_BAD_GATEWAY
    if isinstance(exc, GATEWAY_FAILURES):
        return status.HTTP_503_SERVICE_UNAVAILABLE
    return status.HTTP_500_INTERNAL_SERVER_ERROR


@contextmanager
def answered_plainly(feature: Feature, *, but: tuple[type[Exception], ...] = ()) -> Iterator[None]:
    """Answer a failure inside this block as a job reports one, with a reference
    that is also in the log.

    ``but``: what the route answers itself. The exception it raises ends the
    request, so the request's transaction is rolled back as for any other.
    """
    try:
        yield
    except RowsRefused as exc:
        # The request's own text is the reason, and it is in the audit trail.
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    except Exception as exc:
        if isinstance(exc, (HTTPException, *but)):
            raise
        reference = uuid.uuid4()
        logger.exception("%s failed; reference: request %s", feature.name, reference)
        raise HTTPException(status_code=_status(exc),
                            detail=f"{explain(exc, feature)} Reference: request {reference}.") from exc
