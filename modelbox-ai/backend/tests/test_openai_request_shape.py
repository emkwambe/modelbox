"""The request the shipped OpenAI entry sends is one its default model accepts.

``gpt-6-luna`` refuses ``max_tokens``, and refuses a forced tool call unless
``reasoning_effort`` is ``none``. Both refusals were seen from OpenAI on
2026-12-26, and the server here repeats them: a real HTTP server on this
machine, under the real Instructor and the real LiteLLM, so what is checked is
the request that arrives. That matters for ``reasoning_effort``: LiteLLM drops a
setting it does not know the model accepts, and says nothing.

It holds the request to what OpenAI required on that date. It cannot tell
whether OpenAI requires something else now.

Negative controls: without either setting, and without the permission that stops
LiteLLM dropping one, the same request is refused.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from app.core.config import Settings
from app.services.llm_gateway import LLMGateway, LLMRouterError, ProviderBadRequestError
from tests._egress_doubles import RecordingLedger

SHIPPED = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "config" / "model_router.yaml").read_text(encoding="utf-8")
)["providers"]


class Trivial(BaseModel):
    value: str


def _refusal(request: dict[str, Any]) -> str | None:
    """The field OpenAI's refusal named, or None for a request it accepted."""
    if "max_tokens" in request:
        return "max_tokens"
    if request.get("tools") and request.get("reasoning_effort") != "none":
        return "reasoning_effort"
    return None


class OpenAIStandIn:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                request = json.loads(self.rfile.read(int(self.headers["content-length"])))
                stand_in.requests.append(request)
                field = _refusal(request)
                body: dict[str, Any] = {
                    "error": {"message": f"refused: {field}", "type": "invalid_request_error", "param": field}
                } if field else {
                    "id": "c1", "object": "chat.completion", "created": 0, "model": request["model"],
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {
                        "role": "assistant", "content": None, "tool_calls": [{
                            "id": "t1", "type": "function",
                            "function": {"name": "Trivial", "arguments": '{"value": "ok"}'}}]}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
                }
                payload = json.dumps(body).encode()
                self.send_response(400 if field else 200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_: Any) -> None:
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def openai() -> Iterator[OpenAIStandIn]:
    stand_in = OpenAIStandIn()
    yield stand_in
    stand_in.close()


def _gateway(tmp_path: Path, entry: dict[str, Any]) -> LLMGateway:
    router = tmp_path / "model_router.yaml"
    router.write_text(yaml.safe_dump({
        "settings": {"request_timeout_seconds": 30, "num_retries": 0},
        "providers": {"p": entry},
        "egress_policy": {"cloud": ["cloud"]},
        "task_routing": {"t": {"primary": "p", "temperature": 0.1, "max_egress_class": "cloud"}},
    }), encoding="utf-8")
    return LLMGateway(
        Settings(model_router_config_path=str(router), allow_provider_calls=True),  # type: ignore[call-arg]
        ledger=RecordingLedger(),
    )


def _shipped_entry(url: str, *without: str) -> dict[str, Any]:
    """The shipped OpenAI entry, pointed at the stand-in."""
    entry = {k: v for k, v in SHIPPED["openai_cloud"].items() if k not in without}
    return {**entry, "base_url": url}


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")


async def test_the_shipped_openai_entry_sends_a_request_its_model_accepts(
    openai: OpenAIStandIn, tmp_path: Path
) -> None:
    entry = _shipped_entry(openai.url)
    result = await _gateway(tmp_path, entry).structured_completion("t", "prompt", Trivial, max_retries=0)
    assert result.value == "ok"
    (request,) = openai.requests
    assert request["model"] == SHIPPED["openai_cloud"]["default_model"]
    assert request["max_completion_tokens"] == SHIPPED["openai_cloud"]["max_output_tokens"]
    assert request["tool_choice"]["function"]["name"] == "Trivial", "the tool call is forced"


@pytest.mark.parametrize(
    ("setting", "refused_field"),
    [("output_limit_field", "max_tokens"), ("reasoning_effort", "reasoning_effort")],
)
async def test_negative_control_without_either_setting_the_request_is_refused(
    setting: str, refused_field: str, openai: OpenAIStandIn, tmp_path: Path
) -> None:
    entry = _shipped_entry(openai.url, setting)
    assert entry != _shipped_entry(openai.url), "fixture sanity: the setting was there to remove"
    with pytest.raises(ProviderBadRequestError):
        await _gateway(tmp_path, entry).structured_completion("t", "prompt", Trivial, max_retries=0)
    assert [_refusal(r) for r in openai.requests] == [refused_field]


async def test_negative_control_without_the_permission_the_setting_never_arrives(
    openai: OpenAIStandIn, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = _gateway(tmp_path, _shipped_entry(openai.url))
    declared: Callable[[str], dict[str, Any]] = gateway._litellm_kwargs
    monkeypatch.setattr(gateway, "_litellm_kwargs", lambda name: {
        k: v for k, v in declared(name).items() if k != "allowed_openai_params"})
    with pytest.raises(ProviderBadRequestError):
        await gateway.structured_completion("t", "prompt", Trivial, max_retries=0)
    assert ["reasoning_effort" in r for r in openai.requests] == [False]


def test_a_provider_that_declares_neither_is_asked_as_before(tmp_path: Path) -> None:
    entry = {"type": "openai_compatible", "default_model": "m", "egress": "cloud", "max_output_tokens": 9000}
    kwargs = _gateway(tmp_path, entry)._litellm_kwargs("p")
    assert kwargs["max_tokens"] == 9000
    assert not {"max_completion_tokens", "reasoning_effort", "allowed_openai_params"} & set(kwargs)


def test_an_unknown_output_limit_field_is_refused_by_name(tmp_path: Path) -> None:
    entry = {**SHIPPED["openai_cloud"], "output_limit_field": "max_words"}
    with pytest.raises(LLMRouterError, match="output_limit_field 'max_words'"):
        _gateway(tmp_path, entry)._litellm_kwargs("p")
