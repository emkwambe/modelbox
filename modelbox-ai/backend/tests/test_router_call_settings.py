"""The router's ``settings:`` block is honoured, not merely present.

``request_timeout_seconds`` and ``num_retries`` sat in
``config/model_router.yaml`` from the beginning and nothing read them. A grep
for ``timeout`` over ``llm_gateway.py`` returned nothing while the file said 60
seconds, and a live failure logged "Max retries exceeded. Total attempts: 1"
while the file said 3.

That is D2's defect class reaching the appliance through the router file rather
than through the environment: **a configuration that states a behaviour the code
does not implement.** It is worse than a missing feature, because the file is
what an operator reads to find out what the appliance will do, and reading it
gave the wrong answer.

The timeout is the one with consequences. With no per-request deadline anywhere
in the call path, a provider that accepts a connection and then stalls blocks
the failover chain indefinitely: the chain never advances, the task never fails,
and whatever is waiting upstream gives up first. The user sees a client-side
timeout naming no provider, which describes the caller's budget rather than what
happened to the work.

``num_retries`` is honoured by the gateway and not handed to LiteLLM, whose own
retry repeats refusals too. So it is tested by counting requests, and the client
is always told not to retry.

**The load-bearing tests are the ones with two configs.** The others would pass
against an implementation that hard-codes the shipped values — exactly the
plausible wrong implementation, and exactly what register standard 1 says a test
must be able to tell apart. Two configs declaring *different* values is what
distinguishes "reads the config" from "happens to agree with it".

**The output limit** (``max_output_tokens``, per provider) follows the same rule:
it is sent as declared, and the shipped router declares one for every provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

from app.core.config import Settings
from app.services.llm_gateway import LLMGateway, LLMRouterError
from tests._egress_doubles import RecordingLedger, StubProviderClient

SHIPPED_ROUTER = (
    Path(__file__).resolve().parents[2] / "config" / "model_router.yaml"
)


class Trivial(BaseModel):
    """Minimal response model — this suite never reaches a real provider."""

    ok: bool = True


class APIConnectionError(Exception):
    """Named like litellm's, which the gateway classifies as transient."""


# The longest synthesis answer measured, in output tokens. Every shipped limit
# must leave room above it.
MEASURED_ANSWER_TOKENS = 5136


def _router_file(
    tmp_path: Path, settings_block: dict | None, output_limit: int | None = None
) -> str:
    provider: dict = {"type": "ollama", "default_model": "m", "egress": "local"}
    if output_limit is not None:
        provider["max_output_tokens"] = output_limit
    spec: dict = {
        "version": "1.0",
        "providers": {"p_local": provider},
        "egress_policy": {"local": ["local"]},
        "task_routing": {
            "synthesis": {"primary": "p_local", "max_egress_class": "local"}
        },
    }
    if settings_block is not None:
        spec["settings"] = settings_block
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "model_router.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    return str(path)


def _gateway(router: str):
    settings = Settings(  # type: ignore[call-arg]
        model_router_config_path=router, allow_provider_calls=True
    )
    gateway = LLMGateway(settings, ledger=RecordingLedger())
    client = StubProviderClient([Trivial()])
    gateway._client = client
    return gateway, client


async def _call(router: str) -> dict:
    """Run one completion and return the kwargs that reached the client."""
    gateway, client = _gateway(router)
    await gateway.structured_completion("synthesis", "hello", Trivial)
    assert len(client.calls) == 1
    return client.calls[0]


@pytest.mark.asyncio
async def test_the_declared_timeout_reaches_the_provider_call(
    tmp_path: Path,
) -> None:
    kwargs = await _call(
        _router_file(tmp_path, {"request_timeout_seconds": 42, "num_retries": 1})
    )
    assert kwargs["timeout"] == 42.0


async def _requests_while_unreachable(router: str) -> int:
    """How many requests one attempt makes when every one fails to connect."""
    gateway, _ = _gateway(router)
    client = StubProviderClient([APIConnectionError("unreachable")] * 20)
    gateway._client = client
    with pytest.raises(LLMRouterError):
        await gateway.structured_completion("synthesis", "hello", Trivial)
    return len(client.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("declared", [0, 1, 5])
async def test_the_declared_retry_budget_is_the_number_of_resends(
    tmp_path: Path, declared: int
) -> None:
    router = _router_file(tmp_path, {"num_retries": declared})
    assert await _requests_while_unreachable(router) == 1 + declared


@pytest.mark.asyncio
async def test_the_client_library_is_told_not_to_retry(tmp_path: Path) -> None:
    """Its own retry repeats a refusal, and would multiply the gateway's."""
    kwargs = await _call(_router_file(tmp_path, {"num_retries": 5}))
    assert kwargs["num_retries"] == 0


@pytest.mark.asyncio
async def test_the_values_are_read_rather_than_restated(tmp_path: Path) -> None:
    """The discriminating case: two configs, two different results.

    An implementation that hard-codes the shipped values fails here. Without
    this the suite could not tell "honours the configuration" from "carries a
    copy of the same numbers".
    """
    first = await _call(
        _router_file(tmp_path / "a", {"request_timeout_seconds": 7}, output_limit=9000)
    )
    second = await _call(
        _router_file(tmp_path / "b", {"request_timeout_seconds": 99}, output_limit=12345)
    )
    assert (first["timeout"], first["max_tokens"]) == (7.0, 9000)
    assert (second["timeout"], second["max_tokens"]) == (99.0, 12345)


@pytest.mark.asyncio
async def test_an_undeclared_setting_is_left_to_the_client_default(
    tmp_path: Path,
) -> None:
    """Absent is not zero.

    Substituting an invented default for a setting the deployment did not make
    would be this module's own defect restated: the code deciding a behaviour
    the operator never declared. A key that is not there is not passed, and
    with no retry budget declared nothing is sent again.
    """
    router = _router_file(tmp_path, None)
    kwargs = await _call(router)
    assert "timeout" not in kwargs
    assert "max_tokens" not in kwargs
    assert await _requests_while_unreachable(router) == 1


def test_the_shipped_router_limits_every_answer_with_room_to_spare() -> None:
    providers = yaml.safe_load(SHIPPED_ROUTER.read_text(encoding="utf-8"))["providers"]
    assert providers
    limits = {name: spec.get("max_output_tokens") for name, spec in providers.items()}
    short = {name: limit for name, limit in limits.items()
             if not isinstance(limit, int) or limit < 1.5 * MEASURED_ANSWER_TOKENS}
    assert not short, f"too short, or not declared: {short}"


def test_the_shipped_router_declares_both_settings() -> None:
    """The other half of the pair, which is what actually rots.

    The honouring code above is invisible when the key disappears from the
    router file — it simply stops applying, silently, in the permissive
    direction. This is the test that fails if the shipped deployment stops
    declaring a per-request deadline.
    """
    spec = yaml.safe_load(SHIPPED_ROUTER.read_text(encoding="utf-8"))
    block = spec.get("settings", {})
    assert block.get("request_timeout_seconds") == 180
    assert block.get("num_retries") == 3
