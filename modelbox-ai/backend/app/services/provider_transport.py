"""One HTTP request per recorded attempt, held where requests are sent.

The gateway writes one ledger row before it asks a provider anything. The client
libraries under it can send more than one request for one ask: LiteLLM's HTTP
handler sends again after a connection is reset, whatever its retry settings
say, and every client follows redirects. So the count is kept here, in the
transport each of LiteLLM's async clients sends through:

* :func:`one_request` opens a permit for one request, and the gateway opens one
  per attempt;
* a request with no permit, or a second one under the same permit, is not sent;
* a second one after a lost connection reports that loss again, so the gateway
  sees the failure it would have seen, and decides about sending again itself;
* a redirect is returned as the answer it is, and not followed: the address it
  names is not one the router declares.

This module imports no provider SDK. The gateway installs it.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


# LiteLLM's switch to a transport this module cannot count requests in.
_TRANSPORT_VARIABLE = "DISABLE_AIOHTTP_TRANSPORT"
TRANSPORT_DISABLED_MESSAGE = (
    f"{_TRANSPORT_VARIABLE} is set on this appliance, so nothing is sent to an AI "
    "provider: a request sent that way could not be counted in the egress ledger. "
    "An operator should remove it from the appliance's .env file, then restart the "
    "backend and worker."
)


def transport_disabled() -> bool:
    """Whether the variable is set to what LiteLLM reads as true: ``true``, in any case."""
    return os.environ.get(_TRANSPORT_VARIABLE, "").strip().lower() == "true"


class UnrecordedRequestError(RuntimeError):
    """A client library tried to send a request that no ledger row stands for."""


@dataclass
class _Permit:
    """Shared by reference: a task the client starts copies the context, not this."""

    spent: bool = False
    failure: Exception | None = None


_permit: ContextVar[_Permit | None] = ContextVar("provider_request_permit", default=None)


@contextmanager
def one_request() -> Iterator[None]:
    """Allow one request to a provider inside this block."""
    token = _permit.set(_Permit())
    try:
        yield
    finally:
        _permit.reset(token)


class OneRequestTransport(httpx.AsyncBaseTransport):
    """Sends through ``inner``, once per permit."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        permit = _permit.get()
        if permit is None:
            raise UnrecordedRequestError("a request to a provider was refused: no attempt is recorded for it")
        if permit.spent:
            if permit.failure is not None:
                raise permit.failure
            raise UnrecordedRequestError("a second request under one recorded attempt was refused")
        permit.spent = True
        try:
            response = await self._inner.handle_async_request(request)
        except Exception as exc:
            permit.failure = exc
            raise
        if response.has_redirect_location:
            # The address is not logged: it is the provider's text.
            logger.warning(
                "A provider answered with a redirect (status %s), which is not followed. "
                "If its address has changed, set base_url in the model router.",
                response.status_code,
            )
            del response.headers["location"]
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def install(handler: Any) -> None:
    """Make every async transport LiteLLM's ``handler`` class creates count its requests.

    LiteLLM builds the transport of every async client in one factory,
    ``AsyncHTTPHandler._create_async_transport``, the OpenAI SDK's included. It
    has no public setting for this, so the factory is wrapped, once. If a later
    LiteLLM has no such factory this raises, and nothing is sent.
    ``test_ledger_counts_requests`` counts arrivals for each provider type, so a
    client that stops using the factory fails there.
    """
    create: Callable[..., httpx.AsyncBaseTransport | None] = handler._create_async_transport
    if getattr(create, "counts_requests", False):
        return

    def counting(*args: Any, **kwargs: Any) -> OneRequestTransport:
        inner = create(*args, **kwargs)
        if inner is None:
            # LiteLLM leaves the choice to httpx when DISABLE_AIOHTTP_TRANSPORT
            # is set, and a transport httpx picks for itself is not counted. The
            # gateway refuses before it gets here; this holds if it does not.
            raise UnrecordedRequestError(TRANSPORT_DISABLED_MESSAGE)
        return OneRequestTransport(inner)

    counting.counts_requests = True  # type: ignore[attr-defined]
    handler._create_async_transport = staticmethod(counting)


__all__ = [
    "TRANSPORT_DISABLED_MESSAGE",
    "OneRequestTransport",
    "UnrecordedRequestError",
    "install",
    "one_request",
    "transport_disabled",
]
