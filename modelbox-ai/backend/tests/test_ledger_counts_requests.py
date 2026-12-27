"""One ledger row per request sent, counted where the requests arrive.

A real HTTP server on this machine stands in for the provider, under the real
Instructor and the real LiteLLM, and counts what reaches it. The ledger's
attempts are held to that count, for every provider type the router accepts:

- a refusal is one request and one attempt;
- a 429, a 5xx, a timeout or a lost connection is sent again up to
  ``num_retries`` times, and each send is an attempt of its own;
- a redirect is not followed, so nothing goes to an address the router does not
  name.

The client libraries have resends of their own, below the gateway: LiteLLM's
``num_retries``, the OpenAI SDK's, and LiteLLM's HTTP handler, which sends again
after a lost connection whatever the retry settings say. The negative controls
let them happen, and the count no longer matches.
"""

from __future__ import annotations

import json
import socket
import struct
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pydantic import BaseModel

from app.core.config import Settings
from app.services import llm_gateway, provider_transport
from app.services.llm_gateway import LLMGateway, LLMRouterError
from tests._egress_doubles import FailingLedger, RecordingLedger

NUM_RETRIES = 3
PROMPT = "the-prompt-the-server-looks-for"
TIMEOUT_SECONDS = 0.5

# Scripted answers that are not a status of their own.
STALL = 0  # longer than the client waits
DROP = -1  # the connection closes with no answer
RESET = -2  # the connection is reset, which LiteLLM's handler answers by sending again
REDIRECT = 307  # to another path of the same server

# `struct linger`: two shorts on Windows, two ints elsewhere.
LINGER = "hh" if sys.platform == "win32" else "ii"

PROVIDER_TYPES = ("anthropic", "openai", "openai_compatible", "mistral", "gemini", "ollama")


class Trivial(BaseModel):
    value: str


_REFUSAL = {"type": "error", "error": {"type": "refused_for_test", "message": "refused"}}
_ANSWER = {
    "id": "msg_1", "type": "message", "role": "assistant", "model": "m",
    "content": [{"type": "tool_use", "id": "t1", "name": "Trivial", "input": {"value": "ok"}}],
    "stop_reason": "tool_use", "stop_sequence": None,
    "usage": {"input_tokens": 3, "output_tokens": 2},
}


class CountingProvider:
    """Answers with the next scripted status, then repeats the last.

    Every request is kept with its path, whatever it is, so nothing that
    reaches the server goes uncounted.
    """

    def __init__(self, *statuses: int) -> None:
        self.requests: list[tuple[str, str]] = []
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                provider.requests.append((self.path, body.decode("utf-8")))
                status = statuses[min(len(provider.requests), len(statuses)) - 1]
                if status == STALL:
                    time.sleep(TIMEOUT_SECONDS * 1.5)
                    return
                if status == DROP:
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                if status == RESET:
                    self.close_connection = True
                    # Closing with no linger time sends a reset, not an end.
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(LINGER, 1, 0))
                    self.connection.close()
                    return
                payload = json.dumps(_ANSWER if status == 200 else _REFUSAL).encode()
                self.send_response(status)
                if status == REDIRECT:
                    self.send_header("location", f"{provider.url}/elsewhere")
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_POST = do_GET = _answer

            def log_message(self, *_: Any) -> None:
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        # The interval is how long `close` waits.
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def started() -> Iterator[list[CountingProvider]]:
    providers: list[CountingProvider] = []
    yield providers
    for provider in providers:
        provider.close()


@pytest.fixture(scope="module")
def lookups() -> Iterator[CountingProvider]:
    """Where LiteLLM asks for an Ollama model's details.

    Its default is ``localhost:11434``, whatever address the router declares,
    and the question carries the model's name. It is not a request for an answer
    and is not in the ledger, which PL-008 states as a limit.
    """
    server = CountingProvider(404)
    yield server
    server.close()


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch, lookups: CountingProvider) -> None:
    monkeypatch.setenv("FAKE_PROVIDER_KEY", "not-a-real-key")
    monkeypatch.setenv("OLLAMA_API_BASE", lookups.url)


async def _ask(
    started: list[CountingProvider], tmp_path: Path, provider_type: str, *statuses: int,
    ledger: Any = None,
) -> tuple[CountingProvider, Any, BaseException | None]:
    """One completion against a provider answering with these statuses."""
    provider = CountingProvider(*statuses)
    started.append(provider)
    router = tmp_path / "model_router.yaml"
    router.write_text(yaml.safe_dump({
        "settings": {"request_timeout_seconds": TIMEOUT_SECONDS if STALL in statuses else 30,
                     "num_retries": NUM_RETRIES},
        "providers": {"p": {
            "type": provider_type, "default_model": "stand-in-model", "egress": "cloud",
            "base_url": provider.url, "api_key_env": "FAKE_PROVIDER_KEY",
        }},
        "egress_policy": {"cloud": ["cloud"]},
        "task_routing": {"t": {"primary": "p", "max_egress_class": "cloud"}},
    }), encoding="utf-8")
    ledger = ledger or RecordingLedger()
    gateway = LLMGateway(
        Settings(model_router_config_path=str(router), allow_provider_calls=True),  # type: ignore[call-arg]
        ledger=ledger,
    )
    try:
        await gateway.structured_completion("t", PROMPT, Trivial, max_retries=0)
    except (LLMRouterError, llm_gateway.EgressLedgerError) as exc:
        return provider, ledger, exc
    return provider, ledger, None


def _check_counts(provider: CountingProvider, ledger: RecordingLedger, sent: int) -> None:
    """The check, shared by the tests and their negative controls."""
    arrived, attempts = len(provider.requests), len(ledger.attempts())
    assert arrived == attempts, f"{arrived} requests arrived under {attempts} attempts"
    assert arrived == sent
    assert len({row["attempt_id"] for row in ledger.attempts()}) == sent, "each has an id of its own"
    # In order: each attempt is closed by its own outcome before the next is written.
    pairs = list(zip(ledger.rows[::2], ledger.rows[1::2], strict=True))
    assert all(a["event"] == "ATTEMPT" and a["attempt_id"] == b["attempt_id"] for a, b in pairs)


@pytest.mark.parametrize("provider_type", PROVIDER_TYPES)
@pytest.mark.parametrize("status", [400, 401, 403, 404, 413])
async def test_a_refusal_is_one_request_and_one_attempt(
    status: int, provider_type: str, started: list[CountingProvider], tmp_path: Path
) -> None:
    provider, ledger, failure = await _ask(started, tmp_path, provider_type, status)
    assert failure is not None
    _check_counts(provider, ledger, 1)
    assert ledger.events() == ["ATTEMPT", "FAILURE"]
    assert PROMPT in provider.requests[0][1], "fixture sanity: what is counted carries the prompt"


@pytest.mark.parametrize("provider_type", PROVIDER_TYPES)
@pytest.mark.parametrize("status", [429, 500, 503, DROP, RESET, STALL])
async def test_every_resend_is_an_attempt_of_its_own(
    status: int, provider_type: str, started: list[CountingProvider], tmp_path: Path
) -> None:
    provider, ledger, failure = await _ask(started, tmp_path, provider_type, status)
    assert failure is not None
    _check_counts(provider, ledger, 1 + NUM_RETRIES)
    assert ledger.events() == ["ATTEMPT", "FAILURE"] * (1 + NUM_RETRIES)


async def test_failures_that_pass_and_the_answer_are_three_attempts(
    started: list[CountingProvider], tmp_path: Path
) -> None:
    provider, ledger, failure = await _ask(started, tmp_path, "anthropic", 529, DROP, 200)
    assert failure is None
    _check_counts(provider, ledger, 3)
    assert ledger.events() == ["ATTEMPT", "FAILURE", "ATTEMPT", "FAILURE", "ATTEMPT", "SUCCESS"]
    # The same prompt each time, so one digest finds all three.
    assert len({row["prompt_sha256"] for row in ledger.rows}) == 1


@pytest.mark.parametrize("provider_type", PROVIDER_TYPES)
async def test_a_redirect_is_not_followed(
    provider_type: str, started: list[CountingProvider], tmp_path: Path
) -> None:
    provider, ledger, failure = await _ask(started, tmp_path, provider_type, REDIRECT)
    assert failure is not None
    _check_counts(provider, ledger, 1)
    assert "/elsewhere" not in [path for path, _ in provider.requests]
    assert "status=307" in str(ledger.rows[-1]["error"])


async def test_a_resend_the_ledger_cannot_record_is_not_sent(
    started: list[CountingProvider], tmp_path: Path
) -> None:
    """The rule for a first request holds for each one after it."""

    class FailsOnTheSecond(RecordingLedger):
        async def record_attempt(self, attempt: Any) -> None:
            if self.attempts():
                await FailingLedger().record_attempt(attempt)
            await super().record_attempt(attempt)

    provider, _, failure = await _ask(started, tmp_path, "anthropic", 503, ledger=FailsOnTheSecond())
    assert isinstance(failure, llm_gateway.EgressLedgerError)
    assert len(provider.requests) == 1


async def test_the_lookup_the_ledger_does_not_hold_carries_no_prompt(
    started: list[CountingProvider], tmp_path: Path, lookups: CountingProvider
) -> None:
    lookups.requests.clear()
    await _ask(started, tmp_path, "ollama", 401)
    assert lookups.requests, "fixture sanity: LiteLLM made the lookup"
    assert {path for path, _ in lookups.requests} == {"/api/show"}
    assert {body for _, body in lookups.requests} == {'{"name":"stand-in-model"}'}


async def test_a_request_with_no_attempt_is_refused() -> None:
    """The transport sends nothing on its own account."""

    async def answer(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the request was sent")

    transport = provider_transport.OneRequestTransport(httpx.MockTransport(answer))
    with pytest.raises(provider_transport.UnrecordedRequestError):
        await transport.handle_async_request(httpx.Request("POST", "http://provider.test/"))


# -- negative controls ------------------------------------------------------
@pytest.fixture
def without_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """The transport as LiteLLM made it: any number of requests per attempt."""

    async def pass_through(self: Any, request: httpx.Request) -> httpx.Response:
        return await self._inner.handle_async_request(request)

    monkeypatch.setattr(provider_transport.OneRequestTransport, "handle_async_request", pass_through)


@pytest.mark.usefixtures("without_the_guard")
async def test_negative_control_a_resend_below_the_gateway_is_not_counted(
    started: list[CountingProvider], tmp_path: Path
) -> None:
    provider, ledger, _ = await _ask(started, tmp_path, "anthropic", RESET)
    with pytest.raises(AssertionError, match="8 requests arrived under 4 attempts"):
        _check_counts(provider, ledger, 1 + NUM_RETRIES)


@pytest.mark.usefixtures("without_the_guard")
async def test_negative_control_a_followed_redirect_is_not_counted(
    started: list[CountingProvider], tmp_path: Path
) -> None:
    provider, ledger, _ = await _ask(started, tmp_path, "openai", REDIRECT, 401)
    with pytest.raises(AssertionError, match="2 requests arrived under 1 attempts"):
        _check_counts(provider, ledger, 1)


async def test_negative_control_resends_under_one_row_are_not_counted(
    started: list[CountingProvider], tmp_path: Path
) -> None:
    """A ledger that keeps only the first attempt: what one row per call would hold."""

    class FirstOnly(RecordingLedger):
        async def record_attempt(self, attempt: Any) -> None:
            if not self.attempts():
                await super().record_attempt(attempt)

    provider, ledger, _ = await _ask(started, tmp_path, "anthropic", 500, ledger=FirstOnly())
    with pytest.raises(AssertionError, match="4 requests arrived under 1 attempts"):
        _check_counts(provider, ledger, 1 + NUM_RETRIES)
