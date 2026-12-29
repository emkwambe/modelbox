"""Agnostic LLM gateway & orchestrator.

Component B from TRD §2.2. Wraps LiteLLM (unified provider access) and
Instructor (structured-output enforcement) behind a single service class:

* loads and caches ``model_router.yaml``,
* resolves a task name -> ordered provider chain, honouring air-gapped mode
  (FR-6.2) and per-task overrides,
* executes structured completions with automatic failover across the chain
  (FR-5.3), coercing raw LLM output into a validated Pydantic model.

All network calls are ``async``. Providers/keys are resolved lazily so the
class is importable without any credentials present.
"""

from __future__ import annotations

import logging
import math
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings, get_settings
from app.schemas.overview import AiAssistance
from app.services.egress_ledger import (
    EGRESS_FAILURE,
    EGRESS_SUCCESS,
    DatabaseEgressLedger,
    EgressAttempt,
    EgressLedger,
    EgressLedgerError,
    prompt_digest,
    usage_tokens,
)
from app.services.provider_transport import (
    TRANSPORT_DISABLED_MESSAGE,
    install,
    one_request,
    transport_disabled,
)

logger = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)

# Map router provider ``type`` -> LiteLLM model-string prefix.
_LITELLM_PREFIX: dict[str, str] = {
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "mistral": "mistral",
    "ollama": "ollama",
    # OpenAI-compatible servers (vLLM, LocalAI) route through the openai adapter
    # with a custom api_base.
    "openai_compatible": "openai",
}

# Provider ``egress`` values considered local / air-gap safe.
_LOCAL_EGRESS = {"local"}

#: What a provider test is called in the egress ledger. It is not a routed task.
PROVIDER_TEST_TASK = "provider_test"
_TEST_PROMPT = "This is a connection test. Set ok to true."


class _TestAnswer(BaseModel):
    """The smallest structured answer: a provider that gives it can be asked for a model."""

    ok: bool


# The request fields a provider's ``output_limit_field`` may name.
_OUTPUT_LIMIT_FIELDS = frozenset({"max_tokens", "max_completion_tokens"})


class ProviderCallsDisabledError(RuntimeError):
    """Raised when the choke point is asked to call out and has not been allowed.

    Fail-closed, for a product whose central claim is that an operator knows
    what leaves their network. A gateway that reaches a provider because nobody
    configured it not to is the same failure as an air-gap test passing on a
    box that happened to have no keys — absence read as permission.

    It also makes an otherwise unenforceable rule structural. "Only the
    conformance harness may make real provider calls" is a statement of intent
    until something refuses; this is the something.
    """


class LLMRouterError(RuntimeError):
    """Raised when routing configuration is invalid or exhausts all fallbacks."""


class EgressPolicyError(LLMRouterError):
    """The router's residency configuration is unusable (D5).

    A configuration defect, never a routing outcome. Raised when a task omits
    ``max_egress_class``, names a class the policy does not declare, or a
    provider carries a class nothing admits. Each of those could have been
    treated as "allow everything", and each would then be an absent constraint
    read as permission — standard 12, in the venue where it costs most.
    """


class EgressResidencyError(LLMRouterError):
    """A provider outside the task's residency pin was about to be called (D5).

    Distinct from ``EgressPolicyError``: the configuration is coherent and the
    request is the thing being refused.
    """


class ProviderTransportDisabledError(LLMRouterError):
    """A setting leaves the gateway no way to count what it sends, so it sends nothing.

    Raised before any attempt, so nothing is recorded in the ledger. Its text
    names the variable and is written for the person who sees it.
    """

    def __init__(self) -> None:
        super().__init__(TRANSPORT_DISABLED_MESSAGE)


class NoConfiguredProviderError(LLMRouterError):
    """No provider able to perform the task is configured on this appliance.

    Raised by ``resolve_route`` before any request, so nothing is attempted and
    nothing is recorded in the ledger. Carries the providers the task supports,
    each with the variable that configures it, so the caller can say what to set
    rather than that something failed.
    """

    def __init__(self, task: str, label: str, supported: list[tuple[str, str | None]]) -> None:
        self.task = task
        self.label = label
        self.supported = supported
        super().__init__(
            f"No AI provider is configured for {label} (task '{task}'). "
            f"It can use: {describe_supported(supported)}."
        )


def describe_supported(supported: list[tuple[str, str | None]]) -> str:
    """``Anthropic (ANTHROPIC_API_KEY), Ollama (local)``: names and what sets them."""
    return ", ".join(f"{label} ({env})" if env else f"{label} (local)" for label, env in supported)


class ProviderAuthError(LLMRouterError):
    """A provider rejected our credentials.

    Not a transient fault, and the distinction is the point of D8. An expired
    key and a 429 both make a provider unavailable, but only one of them is
    fixed by waiting — reporting the first as the second sends an operator to
    look at quota dashboards for a problem that is in their environment file.
    """


class ProviderPermissionError(LLMRouterError):
    """HTTP 403: the key is accepted, and may not do what was asked."""


class ProviderNotFoundError(LLMRouterError):
    """HTTP 404: the provider does not have the model, or the workspace, named.

    Model names expire. A retired model fails here, with a working key.
    """


class ProviderRequestTooLargeError(LLMRouterError):
    """HTTP 413: the request is larger than the provider accepts."""


class ProviderBadRequestError(LLMRouterError):
    """HTTP 400, or another 4xx with no class of its own: the request is refused.

    The model does not accept something the request says, or the provider
    account cannot make it (some report an empty balance this way).
    """


class ProviderRateLimitError(LLMRouterError):
    """A provider is throttling us, failing, or not answering in time.

    Genuinely transient, and the only class the gateway sends again.
    """


class ProviderSchemaError(LLMRouterError):
    """A provider answered, but could not be coerced into the response model."""


class UnclassifiedProviderError(LLMRouterError):
    """A provider failed in a way this gateway does not recognise.

    **Aborts the chain rather than failing over**, deliberately. The reflex is
    to treat an unrecognised failure as transient and try the next provider,
    which is the same shape as an absent value read as permission: we do not
    know that continuing is safe, so we do not continue. The remedy is to
    classify the exception in ``_FAILURE_SIGNATURES``, which is a one-line
    change and leaves a record of the decision.
    """


# Exception *class names* — including base classes — mapped to a classification.
# Matched by name rather than by importing litellm's exception hierarchy: the
# gateway must stay importable without the SDK present, which is the same reason
# the client is built lazily. The cost is that a provider renaming an exception
# silently drops to unclassified — which aborts rather than fails over, so the
# failure direction of this shortcut is safe.
_FAILURE_SIGNATURES: dict[str, type[LLMRouterError]] = {
    "AuthenticationError": ProviderAuthError,
    "PermissionDeniedError": ProviderPermissionError,
    "InvalidAPIKeyError": ProviderAuthError,
    "NotFoundError": ProviderNotFoundError,
    "BadRequestError": ProviderBadRequestError,
    "RateLimitError": ProviderRateLimitError,
    "Timeout": ProviderRateLimitError,
    "APIConnectionError": ProviderRateLimitError,
    "ServiceUnavailableError": ProviderRateLimitError,
    "InternalServerError": ProviderRateLimitError,
    "ValidationError": ProviderSchemaError,
    "InstructorRetryException": ProviderSchemaError,
    "IncompleteOutputException": ProviderSchemaError,
}

# HTTP statuses with a classification of their own. Every other 4xx is a refusal
# of the request (`ProviderBadRequestError`), and every 5xx is transient.
_STATUS_CLASSES: dict[int, type[LLMRouterError]] = {
    401: ProviderAuthError,
    403: ProviderPermissionError,
    404: ProviderNotFoundError,
    408: ProviderRateLimitError,
    413: ProviderRequestTooLargeError,
    429: ProviderRateLimitError,
}

# Which classifications may move on to the next provider. Written as an explicit
# set so that adding a class without deciding its failover behaviour is a
# KeyError at the decision point, not a default.
_MAY_FAIL_OVER: dict[type[LLMRouterError], bool] = {
    ProviderAuthError: True,
    ProviderPermissionError: True,
    ProviderNotFoundError: True,
    ProviderRequestTooLargeError: True,
    ProviderBadRequestError: True,
    ProviderRateLimitError: True,
    ProviderSchemaError: True,
    UnclassifiedProviderError: False,
}

# Which classification wins when a chain produced several. A configuration
# defect outranks a transient one: if one provider's key is invalid and the
# next is merely throttled, the operator needs to hear about the key.
_REPORTING_PRECEDENCE: tuple[type[LLMRouterError], ...] = (
    ProviderAuthError,
    ProviderPermissionError,
    ProviderNotFoundError,
    ProviderRequestTooLargeError,
    ProviderBadRequestError,
    ProviderSchemaError,
    ProviderRateLimitError,
)


# Instructor and LiteLLM each make exactly one request per call; the gateway
# owns every retry. A schema re-ask (`_call_with_schema_retries`) and a resend
# after a transient failure (`_call_with_resends`) are each a new attempt with
# its own ledger row. `provider_transport` holds the clients to one request per
# attempt, because these two settings do not stop every resend of LiteLLM's.
_INSTRUCTOR_MAX_RETRIES = 0
_LITELLM_NUM_RETRIES = 0


def _exception_chain(exc: BaseException) -> list[BaseException]:
    """``exc`` followed by its causes, outermost first.

    Follows ``__cause__``, then ``__context__`` unless the raiser suppressed it
    with ``raise ... from None``. Guarded against cycles, which Python permits.
    """
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        if current.__cause__ is not None:
            current = current.__cause__
        elif current.__suppress_context__:
            current = None
        else:
            current = current.__context__
    return chain


def _reask_messages(
    exc: BaseException, sent: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The conversation for a schema re-ask.

    Instructor puts it on its exception as ``messages``: the request as sent,
    plus the invalid response and the validation error. Without it the request
    is repeated as sent.
    """
    messages = getattr(exc, "messages", None)
    if isinstance(messages, list) and messages:
        return messages
    return sent


def _field_errors(exc: BaseException) -> list[str]:
    """``field.path:error_type`` for every pydantic error along the chain.

    Read with ``include_input=False`` and without messages or context, which is
    where pydantic puts the value it was given: here, the model's output.
    """
    errors: list[str] = []
    for link in _exception_chain(exc):
        if isinstance(link, PydanticValidationError):
            for error in link.errors(
                include_input=False, include_url=False, include_context=False
            ):
                path = ".".join(str(part) for part in error["loc"]) or "(root)"
                errors.append(f"{path}:{error['type']}")
    return errors


# A provider's error type or code is recorded only if it looks like one: an
# identifier, never a sentence. Anything else is dropped rather than truncated.
_ERROR_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_MAX_RETRY_AFTER_SECONDS = 86_400


def _token(value: object) -> str | None:
    if isinstance(value, str) and _ERROR_TOKEN.fullmatch(value):
        return value
    return None


def _status(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and 100 <= value <= 599:
        return value
    return None


def _retry_after(headers: object) -> int | None:
    """Whole seconds from ``retry-after`` or ``retry-after-ms``; an HTTP date is
    not read, and a value outside 0..86400 seconds is dropped."""
    getter = getattr(headers, "get", None)
    if getter is None:
        return None
    for name, scale in (("retry-after", 1.0), ("retry-after-ms", 0.001)):
        raw = getter(name)
        if raw is None:
            continue
        try:
            seconds = float(str(raw).strip()) * scale
        except ValueError:
            continue
        if 0 <= seconds <= _MAX_RETRY_AFTER_SECONDS:
            return math.ceil(seconds)
    return None


def _response_json(response: object) -> object:
    """The provider response's JSON body, or None. LiteLLM keeps the response
    but does not parse its error object; only tokens are read from it."""
    reader = getattr(response, "json", None)
    if reader is None:
        return None
    try:
        return reader()
    # Not JSON (ValueError, which JSONDecodeError and UnicodeDecodeError are),
    # or a streamed body never read (httpx raises a RuntimeError subclass).
    except (ValueError, RuntimeError):
        return None


def _http_status(exc: BaseException) -> int | None:
    """The HTTP status the provider answered with, or None if it did not answer.

    Read from the innermost exception that carries one: LiteLLM gives some of
    its own exceptions a status the provider did not send, such as 500 around a
    403 from Anthropic.
    """
    for link in reversed(_exception_chain(exc)):
        status = _status(getattr(link, "status_code", None)) or _status(
            getattr(getattr(link, "response", None), "status_code", None)
        )
        if status is not None:
            return status
    return None


def _provider_fields(exc: BaseException) -> list[str]:
    """``status=``, ``type=``, ``code=`` and ``retry_after=`` from the chain.

    The status is the provider's own (`_http_status`). Each other value is taken
    from the first exception in the chain that carries a valid one: retry-after
    from its headers or its response's. The type and code come only from the
    provider's own error object (an SDK's parsed ``body``, else the response's
    JSON): LiteLLM sets ``type`` and ``code`` attributes of its own, such as
    ``throttling_error`` for every 429, which are not what the provider said.
    Every value is validated as a number or an identifier; nothing is copied as
    text.
    """
    fields: dict[str, int | str] = {}
    status = _http_status(exc)
    for link in _exception_chain(exc):
        body = getattr(link, "body", None)
        if not isinstance(body, dict):
            body = _response_json(getattr(link, "response", None))
        error = body.get("error") if isinstance(body, dict) else None
        error = error if isinstance(error, dict) else {}
        candidates: dict[str, int | str | None] = {
            "status": status,
            "type": _token(error.get("type")),
            "code": _token(error.get("code")),
            "retry_after": _retry_after(getattr(link, "headers", None))
            or _retry_after(getattr(getattr(link, "response", None), "headers", None)),
        }
        for key, value in candidates.items():
            if value is not None and key not in fields:
                fields[key] = value
    return [f"{key}={fields[key]}" for key in ("status", "type", "code", "retry_after") if key in fields]


def describe_provider_failure(
    exc: BaseException,
    *,
    classification: type[LLMRouterError],
    provider: str,
    model: str,
) -> str:
    """What the ledger, the gateway's log and its raised errors say about a failure.

    Provider, model, the classification, the exception classes along the
    chain; for a provider failure its HTTP status, error type or code, and
    retry-after seconds (`_provider_fields`); for a schema failure each error's
    field path and type. Never an exception's message: a validation error's
    message quotes the invalid value, which is the model's output, and a
    wrapper's message quotes the validation error. The ledger is append-only,
    so what is written there stays.
    """
    classes = "<".join(type(link).__name__ for link in _exception_chain(exc))
    parts = [f"{classification.__name__}/{classes}", f"provider={provider}", f"model={model}"]
    parts += _provider_fields(exc)
    errors = _field_errors(exc)
    if errors:
        parts.append("errors=" + ",".join(errors))
    return " ".join(parts)


def classify_provider_failure(exc: BaseException) -> type[LLMRouterError]:
    """Map a provider exception to one of the typed failures.

    **The provider's HTTP status decides first**, when it answered with an
    error one: the exception classes around it are the client libraries' own,
    and they differ by provider for the same status.

    With no status, it classifies the **innermost recognised cause first**, then
    works outward to the exception's own class. Instructor wraps every failure of a structured
    call, a provider's ``AuthenticationError`` included, in
    ``InstructorRetryException`` raised from the original; that wrapper is a
    schema failure only when what it wraps is one. The walk goes innermost
    first so a transport error nested under a provider's own exception still
    classifies by the provider's exception, not by the wrapper around it.

    Each exception is matched along its MRO, so a subclass of a known error
    classifies with its parent. Anything unrecognised anywhere in the chain
    becomes :class:`UnclassifiedProviderError`, which does not fail over.
    """
    status = _http_status(exc)
    if status is not None and status >= 400:
        default = ProviderRateLimitError if status >= 500 else ProviderBadRequestError
        return _STATUS_CLASSES.get(status, default)
    if status is not None and status >= 300:
        return ProviderBadRequestError  # a redirect, which is not followed (`provider_transport`)
    for link in reversed(_exception_chain(exc)):
        for klass in type(link).__mro__:
            mapped = _FAILURE_SIGNATURES.get(klass.__name__)
            if mapped is not None:
                return mapped
    return UnclassifiedProviderError


def _is_transient(exc: BaseException) -> bool:
    """Whether sending the same request again could succeed."""
    return classify_provider_failure(exc) is ProviderRateLimitError


@dataclass
class ProviderTrace:
    """Which providers a piece of work contacted, and whose output it uses.

    The gateway fills it in. A caller that asks twice and keeps the earlier
    answer says so with :meth:`keep`, because only the caller knows which output
    was kept. The egress ledger remains the full record.
    """

    #: Every provider a request was sent to, once each, in order of first contact.
    contacted: list[str] = field(default_factory=list)
    #: The provider whose output is in use: the last to answer, unless `keep` says otherwise.
    provider: str | None = None

    def contacting(self, provider: str) -> None:
        if provider not in self.contacted:
            self.contacted.append(provider)

    def answered(self, provider: str) -> None:
        self.provider = provider

    def keep(self, provider: str | None) -> None:
        """An earlier answer was kept, and the ones after it discarded."""
        self.provider = provider


class LLMGateway:
    """Task-routed, structured-output LLM client with failover."""

    def __init__(
        self,
        settings: Settings | None = None,
        ledger: EgressLedger | None = None,
    ) -> None:
        self._settings: Settings = settings or get_settings()
        # Defaults to the database ledger, never to nothing. The parameter
        # exists so the choke point can be exercised without a database, not so
        # the audit trail can be switched off — there is no null implementation,
        # and `test_the_default_gateway_writes_to_the_database` asserts what an
        # unconfigured gateway gets.
        self._ledger: EgressLedger = ledger or DatabaseEgressLedger()
        self._config: dict[str, Any] = self._load_config(
            self._settings.model_router_config_path
        )
        # Instructor client is built lazily on first use so importing this
        # module (and the app) does not require litellm/instructor to be
        # installed when the gateway is mocked out (e.g. under test).
        self._client: Any = None

    @property
    def client(self) -> Any:
        """Lazily construct the Instructor-patched async completion client."""
        if self._client is None:
            import instructor
            import litellm
            from litellm import acompletion
            from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler

            # Before the first request, so every client it makes is counted.
            install(AsyncHTTPHandler)
            # Drop provider-unsupported params instead of erroring — e.g. Claude 5
            # reasoning models only accept temperature=1, so a configured
            # temperature=0.0 is silently dropped rather than 400-ing.
            litellm.drop_params = True
            self._client = instructor.from_litellm(acompletion)
        return self._client

    # -- configuration ------------------------------------------------------
    @staticmethod
    def _load_config(config_path: str) -> dict[str, Any]:
        """Load and parse the model-router YAML."""
        path = Path(config_path)
        if not path.is_file():
            logger.warning("Model router config not found at %s", config_path)
            return {"providers": {}, "task_routing": {}}
        with path.open("r", encoding="utf-8") as handle:
            data: dict[str, Any] = yaml.safe_load(handle) or {}
        return data

    @property
    def providers(self) -> dict[str, Any]:
        return self._config.get("providers", {})

    # -- routing ------------------------------------------------------------
    def resolve_route(
        self, task: str, llm_override: str | None = None
    ) -> list[str]:
        """Return the ordered chain of configured providers for ``task``.

        The candidates come from :meth:`candidates`; this keeps the ones that are
        configured, in the same order. With none, it raises
        :class:`NoConfiguredProviderError` naming every candidate and what
        configures it, before any request is attempted.
        """
        chain = self.candidates(task, llm_override)
        usable = [p for p in chain if self.is_configured(p)]
        if not usable:
            raise NoConfiguredProviderError(
                task,
                self.task_label(task),
                [(self.provider_label(p), self.providers.get(p, {}).get("api_key_env")) for p in chain],
            )
        return usable

    def is_configured(self, provider_name: str) -> bool:
        """Whether the provider's credential is present.

        A provider that declares ``api_key_env`` is configured when that variable
        is set and not blank. One that declares none (a local runtime the
        operator runs) has nothing to check, and is kept where it is declared.
        """
        env = self.providers.get(provider_name, {}).get("api_key_env")
        return not env or bool(os.environ.get(env, "").strip())

    def provider_label(self, provider_name: str) -> str:
        return str(self.providers.get(provider_name, {}).get("label") or provider_name)

    def provider_model(self, provider_name: str) -> str:
        """The model this appliance asks the provider for."""
        return str(self.providers.get(provider_name, {}).get("default_model") or "")

    def task_label(self, task: str) -> str:
        return str(self._config.get("task_routing", {}).get(task, {}).get("label") or task)

    def _also_able(self, declared: list[str]) -> list[str]:
        """Cloud providers the task does not list, in a region the operator allows.

        Any of them can perform any task: each is a general model behind the
        same structured-output client. They follow the declared chain, so the
        declared order stays the preference. A configured key is not consent to
        send every task to that provider, so an unlisted one is added only if
        its ``region`` is on ``MODELBOX_FALLTHROUGH_REGIONS`` (default us, eu);
        one with no region is never added. Local runtimes are never added: an
        operator's own infrastructure is used where it is declared.
        """
        return [
            name for name, provider in self.providers.items()
            if name not in declared
            and provider.get("api_key_env")
            and provider.get("egress") not in _LOCAL_EGRESS
            and self._fallthrough_allowed(provider)
        ]

    def _fallthrough_allowed(self, provider: dict[str, Any]) -> bool:
        region = str(provider.get("region") or "").lower()
        return bool(region) and region in self._settings.fallthrough_region_set

    def candidates(self, task: str, llm_override: str | None = None) -> list[str]:
        """Every provider ``task`` may use, in preference order, configured or not.

        Precedence:
          1. an explicit ``llm_override`` (validated against known providers),
          2. air-gapped overrides when zero-egress mode is active,
          3. the task's ``primary`` + ``fallback`` list, followed by every other
             cloud provider that has a credential variable.

        In air-gapped mode any cloud provider is stripped, and the task's
        residency pin is applied to the whole list.
        """
        if llm_override:
            if llm_override not in self.providers:
                raise LLMRouterError(f"Unknown llm_override provider: {llm_override}")
            chain = [llm_override]
        else:
            routing_key = "airgapped_overrides" if self._settings.is_airgapped else "task_routing"
            route = self._config.get(routing_key, {}).get(task)
            if route is None and routing_key != "task_routing":
                route = self._config.get("task_routing", {}).get(task)
            if route is None:
                raise LLMRouterError(f"No routing rule defined for task: {task}")
            declared = [route["primary"], *route.get("fallback", [])]
            chain = declared + self._also_able(declared)

        if self._settings.is_airgapped:
            chain = [p for p in chain if self._is_local(p)]
            if not chain:
                raise LLMRouterError(
                    f"Air-gapped mode active but task '{task}' has no local provider."
                )

        # ---- residency, applied to the whole chain (D5) ---------------------
        # Filtered here rather than checked on the primary, because the failover
        # targets are the ones that leak. The plausible wrong implementation
        # validates `chain[0]` and lets the rest through, which passes every
        # happy-path test and breaches residency only when a provider is down —
        # the moment nobody is watching.
        permitted = self._permitted_egress_classes(task)
        chain = [p for p in chain if self._egress_class(p) in permitted]
        if not chain:
            raise EgressResidencyError(
                f"task '{task}' permits egress classes {sorted(permitted)}, and "
                f"no provider in its chain qualifies. Refusing rather than "
                f"falling back outside the pin."
            )
        return chain

    def _is_local(self, provider_name: str) -> bool:
        provider = self.providers.get(provider_name, {})
        return provider.get("egress") in _LOCAL_EGRESS

    # -- residency (D5) -----------------------------------------------------
    def _permitted_egress_classes(self, task: str) -> frozenset[str]:
        """The egress classes ``task`` may reach, from its declared pin.

        Every lookup here fails loudly rather than falling back to permissive.
        A missing pin, an undeclared class, and an empty permitted set are all
        configuration defects, and all three would otherwise present as "no
        constraint" — which is indistinguishable, at the call site, from a
        constraint that was checked and passed.
        """
        route = self._config.get("task_routing", {}).get(task)
        if route is None:
            raise LLMRouterError(f"No routing rule defined for task: {task}")

        pin = route.get("max_egress_class")
        if not pin:
            raise EgressPolicyError(
                f"task '{task}' declares no max_egress_class. Add one to "
                f"model_router.yaml; there is no permissive default, because an "
                f"absent residency constraint must not read as an allowance."
            )

        policy = self._config.get("egress_policy", {})
        if pin not in policy:
            raise EgressPolicyError(
                f"task '{task}' pins max_egress_class '{pin}', which the "
                f"egress_policy block does not declare. Known: {sorted(policy)}"
            )

        permitted = frozenset(policy[pin])
        if not permitted:
            raise EgressPolicyError(
                f"egress class '{pin}' admits nothing, so task '{task}' can "
                f"never route. This is a configuration error, not a refusal."
            )
        return permitted

    def _egress_class(self, provider_name: str) -> str:
        """The provider's declared egress class, for the ledger.

        Falls back to ``"unknown"`` rather than raising or defaulting to
        ``"local"``. A provider whose router entry omits ``egress`` is a
        configuration defect, and the ledger should say so plainly instead of
        recording a reassuring guess about where the data went.
        """
        return str(self.providers.get(provider_name, {}).get("egress", "unknown"))

    def _resolve_task_temperature(self, task: str) -> float:
        route = self._config.get("task_routing", {}).get(task, {})
        return float(route.get("temperature", 0.0))

    def _call_settings(self) -> dict[str, Any]:
        """Provider-call settings from the router's ``settings:`` block.

        ``request_timeout_seconds`` and ``num_retries`` have been in
        ``config/model_router.yaml`` from the start and **nothing read them**:
        a grep for ``timeout`` over this module returned nothing while the file
        said 60 seconds, and a failure logged "Max retries exceeded. Total
        attempts: 1" while the file said 3. Configuration that states a
        behaviour the code does not implement is the defect class D2 exists to
        prevent, arriving through the router file instead of the environment.

        The timeout is the one with teeth. Without it there is no per-request
        deadline anywhere in the call path, so a provider that accepts a
        connection and then stalls blocks the whole failover chain
        indefinitely — the chain never advances, the task never fails, and the
        caller's own budget expires first. That is precisely how a hung call
        reaches a user as "timed out waiting for synthesis" naming no provider
        at all.

        A timeout that is absent is left to the client library's default rather
        than given an invented one. The purpose here is to honour what the
        deployment declares, not to declare on its behalf.

        ``num_retries`` is honoured by the gateway, not passed on
        (`_transient_retries`): LiteLLM's own retry repeats every failure,
        including a refusal that cannot succeed.
        """
        block = self._config.get("settings", {}) or {}
        kwargs: dict[str, Any] = {"num_retries": _LITELLM_NUM_RETRIES}
        timeout = block.get("request_timeout_seconds")
        if timeout is not None:
            kwargs["timeout"] = float(timeout)
        return kwargs

    def _transient_retries(self) -> int:
        """How often a request is sent again after a transient failure.

        The router's ``num_retries``: a budget for the *same* provider, which is
        a different thing from failover to the *next* one. Undeclared, nothing
        is sent again.
        """
        block = self._config.get("settings", {}) or {}
        return max(int(block.get("num_retries") or 0), 0)

    def _litellm_kwargs(self, provider_name: str) -> dict[str, Any]:
        """Translate a router provider into LiteLLM call kwargs."""
        provider = self.providers.get(provider_name)
        if provider is None:
            raise LLMRouterError(f"Unknown provider: {provider_name}")

        ptype = provider["type"]
        prefix = _LITELLM_PREFIX.get(ptype)
        if prefix is None:
            raise LLMRouterError(f"Unsupported provider type: {ptype}")

        kwargs: dict[str, Any] = {
            "model": f"{prefix}/{provider['default_model']}",
        }
        # The longest answer to accept, declared beside the model it is sized for.
        # Unset, LiteLLM chooses one, and for a model it does not know that is
        # shorter than a synthesis answer.
        output_limit = provider.get("max_output_tokens")
        if output_limit is not None:
            # The request field that carries the limit differs by model:
            # `gpt-6-luna` refuses `max_tokens`. LiteLLM sends the field it is
            # given for a model it does not know, so the router says which.
            field_name = str(provider.get("output_limit_field") or "max_tokens")
            if field_name not in _OUTPUT_LIMIT_FIELDS:
                raise LLMRouterError(
                    f"provider '{provider_name}' declares output_limit_field "
                    f"'{field_name}'; it must be one of "
                    f"{', '.join(sorted(_OUTPUT_LIMIT_FIELDS))}."
                )
            kwargs[field_name] = int(output_limit)
        effort = provider.get("reasoning_effort")
        if effort is not None:
            # Named in `allowed_openai_params` too: LiteLLM drops a setting it
            # does not know the model accepts (`drop_params`), without an error.
            kwargs["reasoning_effort"] = str(effort)
            kwargs["allowed_openai_params"] = ["reasoning_effort"]
        if "base_url" in provider:
            kwargs["api_base"] = provider["base_url"]
        api_key_env = provider.get("api_key_env")
        if api_key_env:
            kwargs["api_key"] = os.environ.get(api_key_env)

        # Provider-declared headers, read from the environment rather than the
        # config file — the same discipline as `api_key_env`, because a header
        # can carry a tenant identifier and a committed YAML is the wrong place
        # for one.
        #
        # This exists because of a real failure rather than for generality.
        # Anthropic's **identity-linked** API keys refuse every request that does
        # not carry `anthropic-workspace-id`, and the appliance had no way to
        # send one: a customer holding that kind of key could configure this
        # provider correctly and still have every call rejected, with an error
        # that reads like a bad key. Encoded per-provider rather than as an
        # Anthropic special case, since the shape recurs across vendors.
        headers: dict[str, str] = {}
        for header_name, env_name in (provider.get("headers") or {}).items():
            value = os.environ.get(env_name)
            if not value:
                # Declared and unset is a configuration error, not an implicit
                # "send nothing" — the same ruling `max_egress_class` gets. The
                # provider would otherwise reject the call with a message about
                # its own API, several layers from the line that caused it.
                raise LLMRouterError(
                    f"provider '{provider_name}' declares header "
                    f"'{header_name}' from ${env_name}, which is unset. Set it "
                    f"or remove the declaration; sending the request without "
                    f"the header would fail at the provider."
                )
            headers[header_name] = value
        # Optional headers are sent when their variable is set and omitted when
        # it is not. Anthropic's workspace id is one: identity-linked keys need
        # it, and a standard key works without it. Declaring it as required
        # refused every request from a standard key, before it was sent.
        for header_name, env_name in (provider.get("optional_headers") or {}).items():
            value = os.environ.get(env_name)
            if value:
                headers[header_name] = value
        if headers:
            kwargs["extra_headers"] = headers
        # Global call settings last: every provider in every chain gets the
        # deployment's declared timeout and retry budget, because they are
        # assembled here — the one place call kwargs are built.
        kwargs.update(self._call_settings())
        return kwargs

    # -- the choke point ----------------------------------------------------
    async def _call_provider(
        self,
        *,
        attempt: EgressAttempt,
        permitted_egress: frozenset[str],
        response_model: type[TModel],
        messages: list[dict[str, Any]],
        temperature: float,
        call_kwargs: dict[str, Any],
        trace: ProviderTrace | None = None,
    ) -> TModel:
        """Send one request to one provider, recorded on every path through it.

        One attempt is one ledger row and at most one HTTP request:
        ``one_request`` refuses a second, whichever client library tries it.
        Resends and schema re-asks happen above this method, each through here
        with an attempt of its own.

        **This is the only method in the application that touches
        ``self.client``, and that is a tested property**
        (``test_only_one_function_reaches_the_provider_client``). Combined with
        the import scan — no module outside this file can import a provider SDK
        at all — it makes "no path bypasses the ledger" structural. The claim is
        not that three known call sites log; it is that the set of possible call
        sites is one, and that one records before it dials.

        The attempt write is an unconditional statement preceding every
        statement that reaches the client, so no early return, branch, or
        exception path can skip it, and a ledger that cannot write raises rather
        than letting an unrecorded request leave. Failover happens above this
        method, so each provider tried gets its own attempt and its own outcome:
        two providers contacted are two attempts in the ledger.
        """
        # ---- residency, re-checked at the moment of the call (D5) -----------
        # Not redundant with the filter in `resolve_route`. That one proves the
        # *chain* is compliant; this one proves the *request* is, in the same
        # function that reaches the client and after every other decision has
        # been made. A check that lives only upstream is a check that anything
        # mutating the chain in between can defeat, and nothing at the call site
        # can tell the difference between "validated" and "never validated".
        # `test_the_residency_check_lives_in_the_calling_function` pins it here.
        if attempt.egress_class not in permitted_egress:
            raise EgressResidencyError(
                f"refusing to call provider '{attempt.provider}' for task "
                f"'{attempt.task}': its egress class '{attempt.egress_class}' is "
                f"not in the permitted set {sorted(permitted_egress)}."
            )
        await self._ledger.record_attempt(attempt)
        # Here, so a provider is traced exactly when the ledger has its ATTEMPT row.
        if trace is not None:
            trace.contacting(attempt.provider)
        try:
            with one_request():
                result: TModel = await self.client.chat.completions.create(
                    response_model=response_model,
                    messages=messages,
                    temperature=temperature,
                    max_retries=_INSTRUCTOR_MAX_RETRIES,
                    **call_kwargs,
                )
        except Exception as exc:
            # The classification goes in the ledger, not just the log. "Which
            # provider failed and why" is an operator question, and the answer
            # is worth as much as the record that the request was made. What
            # is written is `describe_provider_failure`, never the exception's
            # message, which can quote the model's output.
            await self._ledger.record_outcome(
                attempt,
                event=EGRESS_FAILURE,
                error=describe_provider_failure(
                    exc,
                    classification=classify_provider_failure(exc),
                    provider=attempt.provider,
                    model=str(call_kwargs.get("model", "unknown")),
                ),
            )
            raise
        prompt_tokens, completion_tokens = usage_tokens(result)
        await self._ledger.record_outcome(
            attempt,
            event=EGRESS_SUCCESS,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        return result

    async def _call_with_resends(
        self,
        *,
        new_attempt: Callable[[], EgressAttempt],
        permitted_egress: frozenset[str],
        response_model: type[TModel],
        messages: list[dict[str, Any]],
        temperature: float,
        call_kwargs: dict[str, Any],
        trace: ProviderTrace | None = None,
    ) -> TModel:
        """The same request, sent again up to ``num_retries`` times.

        Only after a transient failure: a 429, a 5xx, a timeout or a lost
        connection. A refusal (400, 401, 403, 404, 413) fails at once, because
        the same request would be refused again. Each send goes through
        `_call_provider` with an attempt of its own, so the ledger is written
        before each, and one it cannot record is not sent.
        """
        resends_left = self._transient_retries()
        while True:
            attempt = new_attempt()
            try:
                return await self._call_provider(
                    attempt=attempt,
                    permitted_egress=permitted_egress,
                    response_model=response_model,
                    messages=messages,
                    temperature=temperature,
                    call_kwargs=call_kwargs,
                    trace=trace,
                )
            except (EgressLedgerError, EgressResidencyError, EgressPolicyError):
                raise
            except Exception as exc:
                if resends_left == 0 or not _is_transient(exc):
                    raise
                resends_left -= 1
                logger.warning(
                    "Provider '%s' failed for task '%s' and may recover (status %s); "
                    "sending the request again",
                    attempt.provider, attempt.task, _http_status(exc),
                )

    async def _call_with_schema_retries(
        self,
        *,
        new_attempt: Callable[[], EgressAttempt],
        permitted_egress: frozenset[str],
        response_model: type[TModel],
        messages: list[dict[str, Any]],
        temperature: float,
        max_retries: int,
        call_kwargs: dict[str, Any],
        trace: ProviderTrace | None = None,
    ) -> TModel:
        """One provider: a request, then up to ``max_retries`` schema re-asks.

        Every request goes through `_call_with_resends` with attempts of its own,
        so the ledger holds one ATTEMPT and one outcome for each request that
        left. Only a schema failure is retried here. Anything else goes straight
        back to the failover loop, which classifies it.

        A re-ask sends what Instructor's own retry sent: the conversation
        Instructor returns on the exception, which appends the invalid response
        and the validation error to the request. The attempt's digest stays the
        user prompt's, as it was when those retries ran under a single row.
        """
        request = messages
        # Clamped as Instructor clamped it: a negative budget is one request.
        for retries_left in range(max(max_retries, 0), -1, -1):
            try:
                return await self._call_with_resends(
                    new_attempt=new_attempt,
                    permitted_egress=permitted_egress,
                    response_model=response_model,
                    messages=request,
                    temperature=temperature,
                    call_kwargs=call_kwargs,
                    trace=trace,
                )
            except (EgressLedgerError, EgressResidencyError, EgressPolicyError):
                raise
            except Exception as exc:
                if retries_left == 0 or classify_provider_failure(exc) is not ProviderSchemaError:
                    raise
                request = _reask_messages(exc, request)
        raise AssertionError("unreachable: the last iteration returns or raises")

    # -- execution ----------------------------------------------------------
    def _refuse_unless_allowed(self) -> None:
        """The fail-closed gate, before anything is constructed.

        Called ahead of `self.client` deliberately: a refusal that fires after
        the client is built has already imported the SDK and, for some
        providers, opened a connection. Refusing after dialling out is not
        refusing.
        """
        if not self._settings.allow_provider_calls:
            raise ProviderCallsDisabledError(
                "Outbound provider calls are disabled. Set "
                "MODELBOX_ALLOW_PROVIDER_CALLS=1 to permit them. This gateway "
                "is the only path to a provider, so nothing reaches the network "
                "while it is off."
            )
        if transport_disabled():
            raise ProviderTransportDisabledError

    async def test_provider(
        self, task: str, *, user_id: uuid.UUID, workspace_id: uuid.UUID, trace: ProviderTrace
    ) -> None:
        """Send one minimal request to the provider ``task`` asks first, or raise why not.

        One request and no more: nothing is sent again, asked again or sent to
        the next provider, so the answer is about the one named in ``trace``.
        It goes out as the task's own requests do, with the same model, settings
        and residency pin, and is in the ledger under :data:`PROVIDER_TEST_TASK`.
        """
        self._refuse_unless_allowed()
        provider = self.resolve_route(task)[0]
        call_kwargs = self._litellm_kwargs(provider)
        attempt = EgressAttempt(
            attempt_id=uuid.uuid4(), task=PROVIDER_TEST_TASK, provider=provider,
            egress_class=self._egress_class(provider), prompt_sha256=prompt_digest(_TEST_PROMPT),
            prompt_chars=len(_TEST_PROMPT), user_id=user_id, workspace_id=workspace_id)
        try:
            await self._call_provider(
                attempt=attempt, permitted_egress=self._permitted_egress_classes(task),
                response_model=_TestAnswer, messages=[{"role": "user", "content": _TEST_PROMPT}],
                temperature=self._resolve_task_temperature(task), call_kwargs=call_kwargs, trace=trace)
        except (EgressLedgerError, EgressResidencyError, EgressPolicyError):
            raise
        except Exception as exc:
            classification = classify_provider_failure(exc)
            raise classification(describe_provider_failure(
                exc, classification=classification, provider=provider,
                model=str(call_kwargs["model"]))) from exc
        trace.answered(provider)

    async def structured_completion(
        self,
        task: str,
        prompt: str,
        response_model: type[TModel],
        *,
        system_prompt: str | None = None,
        llm_override: str | None = None,
        temperature: float | None = None,
        max_retries: int = 2,
        model_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
        trace: ProviderTrace | None = None,
    ) -> TModel:
        """Run a structured completion for ``task`` with automatic failover.

        Iterates the resolved provider chain; the first provider to return a
        response that validates against ``response_model`` wins. Each provider
        gets up to ``max_retries`` schema re-asks, owned by the gateway so each
        one is a ledger attempt of its own (`_call_with_schema_retries`).

        ``trace``, when given, is told of every provider this call contacts and
        of the one that answers. One trace can follow several calls.
        """
        self._refuse_unless_allowed()

        chain = self.resolve_route(task, llm_override)
        temp = temperature if temperature is not None else self._resolve_task_temperature(task)

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        # ---- egress choke point -------------------------------------------
        # Every prompt a feature sends passes through here (synthesis_engine,
        # paradigm_translator, trainer_service); `test_provider` above sends its
        # own fixed one. The append-only ledger (B3, D3) is written in
        # `_call_provider`, which both go through, so that each provider in a
        # failover chain, and each schema re-ask or resend to one provider, is
        # recorded as the separate request it is. Prompt masking previously sat here
        # and did nothing; see Settings.mask_metadata_in_prompts.
        messages.append({"role": "user", "content": prompt})

        # Computed once and shared by every attempt in the chain: the same
        # prompt going to a fallback provider is the same text, and an operator
        # asking "was this sent, and where did it go" needs one digest that
        # matches across all the rows for it.
        digest = prompt_digest(prompt)

        permitted = self._permitted_egress_classes(task)
        last_error: str | None = None
        seen: list[type[LLMRouterError]] = []
        for provider_name in chain:

            def new_attempt(provider_name: str = provider_name) -> EgressAttempt:
                return EgressAttempt(
                    attempt_id=uuid.uuid4(),
                    task=task,
                    provider=provider_name,
                    egress_class=self._egress_class(provider_name),
                    prompt_sha256=digest,
                    prompt_chars=len(prompt),
                    model_id=model_id,
                    user_id=user_id,
                    workspace_id=workspace_id,
                )

            model = "unknown"
            try:
                call_kwargs = self._litellm_kwargs(provider_name)
                model = str(call_kwargs.get("model", "unknown"))
                logger.info("Routing task '%s' -> provider '%s'", task, provider_name)
                result = await self._call_with_schema_retries(
                    new_attempt=new_attempt,
                    permitted_egress=permitted,
                    response_model=response_model,
                    messages=messages,
                    temperature=temp,
                    max_retries=max_retries,
                    call_kwargs=call_kwargs,
                    trace=trace,
                )
            except (EgressLedgerError, EgressResidencyError, EgressPolicyError):
                # Never failed over, for the same reason in three guises. A
                # ledger that cannot record is not a provider that is down, and
                # a residency refusal is not a provider that is down either —
                # trying the next one would make exactly the request the refusal
                # exists to prevent. Governance refusals propagate; only
                # provider faults fail over.
                raise
            # Broad by necessity: provider SDKs raise their own hierarchies.
            # `classify_provider_failure` is what narrows it, immediately.
            except Exception as exc:
                classification = classify_provider_failure(exc)
                seen.append(classification)
                # Described, never quoted: the message can carry the model's
                # output, and this text reaches the log and, through the error
                # raised below, a job's stored error.
                last_error = describe_provider_failure(
                    exc, classification=classification, provider=provider_name, model=model
                )
                logger.warning(
                    "Provider '%s' failed for task '%s': %s",
                    provider_name,
                    task,
                    last_error,
                )
                # Looked up rather than defaulted: a classification added
                # without deciding its failover behaviour raises here instead of
                # inheriting "retry", which is the permissive direction.
                if not _MAY_FAIL_OVER[classification]:
                    raise classification(
                        f"Provider '{provider_name}' failed for task '{task}' in "
                        f"a way this gateway does not recognise, so the chain was "
                        f"abandoned rather than continued: {last_error}. Classify "
                        f"it in _FAILURE_SIGNATURES if failing over is correct."
                    ) from exc
                continue
            if trace is not None:
                trace.answered(provider_name)
            return result

        # Report the failure that most needs acting on, not the last one that
        # happened to occur. A chain ending on a 429 whose first provider had an
        # invalid key must not be reported as a rate-limit problem.
        for klass in _REPORTING_PRECEDENCE:
            if klass in seen:
                raise klass(
                    f"All providers exhausted for task '{task}'. Failures: "
                    f"{[k.__name__ for k in seen]}. Last error: {last_error}"
                )
        raise LLMRouterError(
            f"All providers exhausted for task '{task}'. Last error: {last_error}"
        )

    # -- configuration status -------------------------------------------------
    def _ready(self, chain: list[str]) -> bool:
        """Whether a routed chain holds a provider known to be usable here.

        A configured cloud provider is. A local runtime counts only in air-gapped
        mode, the only mode in which the appliance runs one; elsewhere it is
        tried where declared, but nothing confirms it is running.
        """
        if self._settings.is_airgapped:
            return bool(chain)
        return any(self._egress_class(p) not in _LOCAL_EGRESS for p in chain)

    def readiness(self) -> dict[str, dict[str, Any]]:
        """Per task: whether it can run, through which providers and models, and
        what it supports.

        ``model`` is the first configured provider's, the one the task asks
        first; each entry in ``supports`` names its own. Configured, not checked:
        nothing here asks the provider whether it still offers the model.

        Names and variable names only, never a credential's value, so it can be
        served on ``/health``.
        """
        report: dict[str, dict[str, Any]] = {}
        for task in self._config.get("task_routing", {}):
            entry: dict[str, Any] = {"label": self.task_label(task)}
            try:
                supported = self.candidates(task)
            except LLMRouterError as exc:
                entry.update(ready=False, providers=[], model=None, supports=[], problem=str(exc))
                report[task] = entry
                continue
            chain = [p for p in supported if self.is_configured(p)]
            entry.update(
                ready=self._ready(chain),
                providers=chain,
                model=self.provider_model(chain[0]) if chain else None,
                supports=[
                    {"provider": p, "label": self.provider_label(p),
                     "model": self.provider_model(p),
                     "key": self.providers.get(p, {}).get("api_key_env")}
                    for p in supported
                ],
            )
            if transport_disabled():
                entry.update(ready=False, problem=TRANSPORT_DISABLED_MESSAGE)
            report[task] = entry
        return report

    def assistance(self) -> AiAssistance:
        """Whether an AI task may be asked of a provider, and where a request may go.

        The regions are those of every provider that :meth:`candidates` allows a
        task, configured or not, so a key added later changes nothing it says.
        """
        tasks = self.readiness()
        regions: set[str] = set()
        for task in tasks:
            try:
                allowed = self.candidates(task)
            except LLMRouterError:
                continue
            regions |= {str(self.providers[p].get("region") or "unstated").lower()
                        for p in allowed if not self._is_local(p)}
        if transport_disabled():
            reason: str | None = TRANSPORT_DISABLED_MESSAGE
        elif not self._settings.is_airgapped and not self._settings.allow_provider_calls:
            reason = "Calls to AI providers are turned off on this appliance."
        elif not any(entry["ready"] for entry in tasks.values()):
            reason = "No AI provider is configured on this appliance."
        else:
            reason = None
        return AiAssistance(on=reason is None, reason=reason, local_only=self._settings.is_airgapped,
                            regions=sorted(regions))

    def configured_models(self) -> list[str]:
        """``synthesis: claude-sonnet-5 (Anthropic)`` per task, for the start-up log.

        A task that would try several providers names each, in order.
        """
        return [
            f"{entry['label']}: "
            + ", then ".join(f"{self.provider_model(p)} ({self.provider_label(p)})" for p in entry["providers"])
            for entry in self.readiness().values()
            if entry["providers"]
        ]

    def configuration_problems(self) -> list[str]:
        """Every missing or invalid provider setting, in plain words.

        Logged at start-up and served on ``/health``. Each names the variable or
        the router entry to fix, and never quotes a value.
        """
        # Once, not once per task: it stops them all.
        problems: list[str] = [TRANSPORT_DISABLED_MESSAGE] if transport_disabled() else []
        for name, provider in self.providers.items():
            label = self.provider_label(name)
            env = provider.get("api_key_env")
            value = os.environ.get(env, "") if env else ""
            if value and (value != value.strip() or value.strip()[:1] in "\"'﻿"
                          or value.strip()[-1:] in "\"'"):
                problems.append(
                    f"{env} ({label}) has spaces, quotes or a byte-order mark around "
                    f"its value. Remove them in .env and restart."
                )
            if value.strip():
                for header, header_env in (provider.get("headers") or {}).items():
                    if not os.environ.get(header_env):
                        problems.append(
                            f"{label} requires {header_env} (sent as the {header} "
                            f"header), which is not set. Set it in .env and restart, "
                            f"or remove the declaration from the router configuration."
                        )
        for task, route in self._config.get("task_routing", {}).items():
            label = self.task_label(task)
            for name in [route.get("primary"), *route.get("fallback", [])]:
                if name not in self.providers:
                    problems.append(
                        f"{label} names provider '{name}', which the router "
                        f"configuration does not define."
                    )
        for task, entry in self.readiness().items():
            if entry["ready"] or entry.get("problem") == TRANSPORT_DISABLED_MESSAGE:
                continue
            if "problem" in entry:
                problems.append(f"{entry['label']}: {entry['problem']}")
                continue
            keys = [s["key"] for s in entry["supports"]
                    if s["key"] and self._egress_class(s["provider"]) not in _LOCAL_EGRESS]
            local = [s["label"] for s in entry["supports"]
                     if self._egress_class(s["provider"]) in _LOCAL_EGRESS
                     and self.is_configured(s["provider"])]
            message = f"No AI provider is configured for {entry['label']}."
            if keys:
                message += f" Set one of {', '.join(keys)} in .env and restart."
            if local:
                message += (
                    f" Without one it tries only {', '.join(local)}, which this "
                    f"appliance runs in air-gapped mode."
                )
            problems.append(message)
        return problems


_gateway: LLMGateway | None = None


def get_llm_gateway() -> LLMGateway:
    """Return a process-wide cached :class:`LLMGateway` (FastAPI dependency)."""
    global _gateway
    if _gateway is None:
        _gateway = LLMGateway()
    return _gateway
