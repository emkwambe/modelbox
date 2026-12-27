"""What a provider's refusal costs, and what the person is told.

A real HTTP server on this machine stands in for the provider, under the real
Instructor and the real LiteLLM, so a request is counted where it arrives and
not where the gateway believes it sent one.

- **A refusal is one request.** 400, 401, 403, 404 and 413 would be refused
  again, so none is sent twice.
- **A failure that can pass is sent again**, up to the router's ``num_retries``:
  a 429, a 5xx or a timeout. Every resend is an attempt with its own ledger row
  (``test_ledger_counts_requests`` holds that for every provider type).
- **Each refusal is read as what it is**, by the provider's own HTTP status, and
  gets a plain message naming what an operator should check.
- **The output limit** the router declares is in the request that arrives.

Negative controls, each in-process: with every failure treated as one that can
pass, a refusal is four requests; without the status, a 403 from Anthropic is
read as a provider that is busy.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from app.core.config import Settings
from app.services import llm_gateway
from app.services.job_service import user_message
from app.services.llm_gateway import (
    LLMGateway,
    LLMRouterError,
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitError,
    ProviderRequestTooLargeError,
)
from tests._egress_doubles import RecordingLedger

NUM_RETRIES = 3
OUTPUT_LIMIT = 12_345
# Longer than the timeout the router declares below, so the request times out.
TIMEOUT_SECONDS = 1.0
STALL_SECONDS = 1.5

REFUSALS: dict[int, tuple[type[LLMRouterError], str]] = {
    400: (ProviderBadRequestError, "refused the request as invalid"),
    401: (ProviderAuthError, "refused this appliance's key"),
    403: (ProviderPermissionError, "did not permit the request"),
    404: (ProviderNotFoundError, "could not find the model or the workspace"),
    413: (ProviderRequestTooLargeError, "too large for the AI provider"),
}


class Trivial(BaseModel):
    value: str


class FakeProvider:
    """Answers each request with the next scripted status, then repeats the last.

    A status of 0 stalls past the client's timeout; 200 is a valid answer.
    """

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.requests: list[dict[str, Any]] = []
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["content-length"]))
                provider.requests.append(json.loads(body))
                position = min(len(provider.requests), len(provider.statuses)) - 1
                status = provider.statuses[position]
                if status == 0:
                    time.sleep(STALL_SECONDS)
                    return
                payload = json.dumps(_ANSWER if status == 200 else _REFUSAL).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_: Any) -> None:
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


_REFUSAL = {"type": "error", "error": {"type": "refused_for_test", "message": "refused"}}
_ANSWER = {
    "id": "msg_1", "type": "message", "role": "assistant", "model": "m",
    "content": [{"type": "tool_use", "id": "t1", "name": "Trivial", "input": {"value": "ok"}}],
    "stop_reason": "tool_use", "stop_sequence": None,
    "usage": {"input_tokens": 3, "output_tokens": 2},
}


@pytest.fixture
def providers() -> Iterator[list[FakeProvider]]:
    started: list[FakeProvider] = []
    yield started
    for provider in started:
        provider.close()


async def _ask(
    providers: list[FakeProvider], tmp_path: Path, *statuses: int
) -> tuple[FakeProvider, RecordingLedger, BaseException | None]:
    """One completion against a provider answering with these statuses."""
    provider = FakeProvider(*statuses)
    providers.append(provider)
    router = tmp_path / "model_router.yaml"
    router.write_text(yaml.safe_dump({
        "settings": {"request_timeout_seconds": TIMEOUT_SECONDS if 0 in statuses else 30,
                     "num_retries": NUM_RETRIES},
        "providers": {"p": {
            "type": "anthropic", "default_model": "claude-sonnet-5", "egress": "cloud",
            "base_url": provider.url, "api_key_env": "FAKE_PROVIDER_KEY",
            "max_output_tokens": OUTPUT_LIMIT,
        }},
        "egress_policy": {"cloud": ["cloud"]},
        "task_routing": {"t": {"primary": "p", "max_egress_class": "cloud"}},
    }), encoding="utf-8")
    ledger = RecordingLedger()
    gateway = LLMGateway(
        Settings(model_router_config_path=str(router), allow_provider_calls=True),  # type: ignore[call-arg]
        ledger=ledger,
    )
    try:
        await gateway.structured_completion("t", "prompt", Trivial, max_retries=0)
    except LLMRouterError as exc:
        return provider, ledger, exc
    return provider, ledger, None


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_PROVIDER_KEY", "not-a-real-key")


def _check_one_request(provider: FakeProvider) -> None:
    """The check, shared by the test and its negative control."""
    count = len(provider.requests)
    assert count == 1, f"a refusal was sent {count} times"


def _check_read_as(failure: BaseException | None, expected: type[LLMRouterError]) -> None:
    """The check, shared by the test and its negative control."""
    assert type(failure) is expected, f"read as {type(failure).__name__}"


@pytest.mark.parametrize("status", sorted(REFUSALS))
async def test_a_refusal_is_one_request_and_says_what_to_check(
    status: int, providers: list[FakeProvider], tmp_path: Path
) -> None:
    provider, ledger, failure = await _ask(providers, tmp_path, status)
    _check_one_request(provider)
    expected, said = REFUSALS[status]
    _check_read_as(failure, expected)
    assert failure is not None
    assert said in user_message(failure, uuid.uuid4())
    assert ledger.events() == ["ATTEMPT", "FAILURE"]
    # The provider's own status, not one the client library gave its exception.
    assert f"status={status}" in str(ledger.rows[-1]["error"])


async def test_negative_control_resending_every_failure_repeats_a_refusal(
    providers: list[FakeProvider], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(llm_gateway, "_is_transient", lambda exc: True)
    provider, _, _ = await _ask(providers, tmp_path, 404)
    with pytest.raises(AssertionError, match="a refusal was sent 4 times"):
        _check_one_request(provider)


@pytest.mark.parametrize("status", [403, 413])
async def test_negative_control_without_the_status_a_refusal_is_misread(
    status: int, providers: list[FakeProvider], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(llm_gateway, "_http_status", lambda exc: None)
    _, _, failure = await _ask(providers, tmp_path, status)
    with pytest.raises(AssertionError, match="read as "):
        _check_read_as(failure, REFUSALS[status][0])


@pytest.mark.parametrize("status", [429, 500, 503, 529, 0])
async def test_a_failure_that_can_pass_is_sent_again_each_with_its_own_row(
    status: int, providers: list[FakeProvider], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Attached here: another test's logging configuration may stop propagation.
    llm_gateway.logger.addHandler(caplog.handler)
    try:
        provider, ledger, failure = await _ask(providers, tmp_path, status)
    finally:
        llm_gateway.logger.removeHandler(caplog.handler)
    assert len(provider.requests) == 1 + NUM_RETRIES
    _check_read_as(failure, ProviderRateLimitError)
    assert ledger.events() == ["ATTEMPT", "FAILURE"] * (1 + NUM_RETRIES)
    resends = {id(r) for r in caplog.records if "sending the request again" in r.getMessage()}
    assert len(resends) == NUM_RETRIES, "the log names each resend"


async def test_a_failure_that_passes_is_answered(
    providers: list[FakeProvider], tmp_path: Path
) -> None:
    provider, ledger, failure = await _ask(providers, tmp_path, 529, 429, 200)
    assert failure is None
    assert len(provider.requests) == 3
    assert ledger.events() == ["ATTEMPT", "FAILURE", "ATTEMPT", "FAILURE", "ATTEMPT", "SUCCESS"]


async def test_a_refusal_after_a_passing_failure_stops_there(
    providers: list[FakeProvider], tmp_path: Path
) -> None:
    provider, _, failure = await _ask(providers, tmp_path, 503, 401)
    assert len(provider.requests) == 2
    _check_read_as(failure, ProviderAuthError)


async def test_the_declared_output_limit_is_in_the_request(
    providers: list[FakeProvider], tmp_path: Path
) -> None:
    provider, _, failure = await _ask(providers, tmp_path, 200)
    assert failure is None
    assert [r["max_tokens"] for r in provider.requests] == [OUTPUT_LIMIT]
