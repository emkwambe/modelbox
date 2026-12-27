"""Provider configuration: what a key enables, and what is said when one is missing.

Every test runs the real ``config/model_router.yaml`` unless it says otherwise,
with the environment cleared of every provider variable and then given exactly
the keys the case names. Only the provider client is replaced, so routing,
headers and the ledger are the gateway's own.

- **A standard Anthropic key** works with no workspace id, and the workspace
  header is sent only when ``ANTHROPIC_WORKSPACE_ID`` is set. Negative control:
  with the header declared as required, as before, the same key is refused
  before any request.
- **Each task routes to any configured provider**, the declared chain first.
  With only an Anthropic key, DDL generation and dictionary enrichment run on
  Anthropic. Negative control: the declared chains alone report no provider.
- **With no configured provider**, a task fails before any request and names
  the providers it supports and the variable for each.
- **An added provider**: no APAC provider ships, so those tests add the README's
  own example to the router, and the README is held to what works.
- **The start-up check** names missing and invalid settings in plain words, in
  the log and on ``/health``, and never quotes a value.
"""

from __future__ import annotations

import logging
import re
import textwrap
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.core.config import Settings
from app.services import llm_gateway
from app.services.job_service import user_message
from app.services.llm_gateway import (
    EgressResidencyError,
    LLMGateway,
    LLMRouterError,
    NoConfiguredProviderError,
    UnclassifiedProviderError,
)
from tests._egress_doubles import RecordingLedger, StubProviderClient

REPO = Path(__file__).resolve().parents[2]
ROUTER_PATH = REPO / "config" / "model_router.yaml"
ROUTER = yaml.safe_load(ROUTER_PATH.read_text(encoding="utf-8"))

# The variable of the provider the README adds, which the shipped router lacks.
ADDED_KEY = "DEEPSEEK_API_KEY"

# Every variable the shipped router reads, keys and header values, and that one.
PROVIDER_VARIABLES = sorted(
    {ADDED_KEY}
    | {p["api_key_env"] for p in ROUTER["providers"].values() if p.get("api_key_env")}
    | {
        env
        for p in ROUTER["providers"].values()
        for block in ("headers", "optional_headers")
        for env in (p.get(block) or {}).values()
    }
)

SECRET = "sk-ant-api03-ThisValueMustNeverAppear-0123456789"
ANTHROPIC_MODEL = ROUTER["providers"]["anthropic_cloud"]["default_model"]


class Trivial(BaseModel):
    value: str


class _Result:
    """Stands in for an Instructor result."""


class APIConnectionError(Exception):
    """Named like litellm's, which the gateway classifies by class name."""


class AuthenticationError(Exception):
    """Named like litellm's: a provider refusing the key, which fails over."""


def _ollama_unreachable() -> list[object]:
    """Every request of one attempt: the first, and each resend the router allows."""
    return [APIConnectionError("ollama-engine unreachable")] * (
        1 + ROUTER["settings"]["num_retries"]
    )


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Clear every provider variable, then set exactly the ones given."""

    def _set(**values: str) -> None:
        for name in PROVIDER_VARIABLES:
            monkeypatch.setenv(name, "")
        for name, value in values.items():
            monkeypatch.setenv(name, value)

    return _set


def _gateway(path: Path = ROUTER_PATH, *, outcomes: list[object] | None = None,
             **settings: Any) -> tuple[LLMGateway, StubProviderClient, RecordingLedger]:
    ledger = RecordingLedger()
    gateway = LLMGateway(
        Settings(model_router_config_path=str(path), allow_provider_calls=True,  # type: ignore[call-arg]
                 **settings),
        ledger=ledger,
    )
    client = StubProviderClient(outcomes if outcomes is not None else [_Result()])
    gateway._client = client
    return gateway, client, ledger


def _router_copy(tmp_path: Path, edit: Callable[[dict[str, Any]], None]) -> Path:
    router = yaml.safe_load(ROUTER_PATH.read_text(encoding="utf-8"))
    edit(router)
    path = tmp_path / "model_router.yaml"
    path.write_text(yaml.safe_dump(router), encoding="utf-8")
    return path


def _documented_addition() -> dict[str, Any]:
    """The YAML under the README's "Adding a provider", as written there."""
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n### Adding a provider\n", 1)[1].split("\n## ", 1)[0]
    block = re.search(r"^ *```yaml\n(.*?)^ *```$", section, re.DOTALL | re.MULTILINE)
    assert block, "the README's section has no YAML example"
    return yaml.safe_load(textwrap.dedent(block.group(1)))


@pytest.fixture
def router_with_deepseek(tmp_path: Path) -> Path:
    """The shipped router with the README's example applied to it."""
    addition = _documented_addition()
    assert addition["providers"]["deepseek_cloud"]["api_key_env"] == ADDED_KEY, "fixture sanity"

    def _add(router: dict[str, Any]) -> None:
        router["providers"].update(addition["providers"])
        for task, change in addition["task_routing"].items():
            router["task_routing"][task].update(change)

    return _router_copy(tmp_path, _add)


# --- A standard Anthropic key ----------------------------------------------------


async def test_a_standard_anthropic_key_synthesizes_with_no_workspace_id(
    keys: Callable[..., None],
) -> None:
    keys(ANTHROPIC_API_KEY=SECRET)
    gateway, client, ledger = _gateway()
    await gateway.structured_completion("unstructured_doc_parsing", "orders", Trivial)
    (call,) = client.calls
    assert str(call["model"]).startswith("anthropic/")
    assert "extra_headers" not in call, "a header was sent with no workspace id set"
    assert ledger.events() == ["ATTEMPT", "SUCCESS"]


async def test_the_workspace_header_is_sent_when_its_variable_is_set(
    keys: Callable[..., None],
) -> None:
    keys(ANTHROPIC_API_KEY=SECRET, ANTHROPIC_WORKSPACE_ID="wrkspc_0123")
    gateway, client, _ = _gateway()
    await gateway.structured_completion("unstructured_doc_parsing", "orders", Trivial)
    assert client.calls[0]["extra_headers"] == {"anthropic-workspace-id": "wrkspc_0123"}


async def test_negative_control_a_required_workspace_header_refuses_a_standard_key(
    keys: Callable[..., None], tmp_path: Path
) -> None:
    def _required(router: dict[str, Any]) -> None:
        anthropic = router["providers"]["anthropic_cloud"]
        anthropic["headers"] = anthropic.pop("optional_headers")

    keys(ANTHROPIC_API_KEY=SECRET)
    gateway, client, _ = _gateway(_router_copy(tmp_path, _required))
    # The unset header is not recognised as a provider fault, so the whole
    # chain is abandoned: one unset variable stops synthesis outright.
    with pytest.raises(UnclassifiedProviderError, match="the chain was abandoned"):
        await gateway.structured_completion("unstructured_doc_parsing", "orders", Trivial)
    assert client.calls == [], "no request should have been made"


# --- Each task routes to any configured provider ---------------------------------

UNLISTED_FOR_ANTHROPIC = ["ddl_code_generation", "data_dictionary_enrichment"]


def test_the_shipped_chains_for_these_tasks_do_not_list_anthropic() -> None:
    """The precondition: without the routing change, these tasks have no path."""
    for task in UNLISTED_FOR_ANTHROPIC:
        route = ROUTER["task_routing"][task]
        assert "anthropic_cloud" not in [route["primary"], *route.get("fallback", [])]


async def _run_with_only_anthropic(task: str) -> tuple[StubProviderClient, RecordingLedger]:
    # The local runtime the chain prefers is not running in a default
    # deployment, so its request fails to connect, as it would there.
    gateway, client, ledger = _gateway(
        outcomes=[*_ollama_unreachable(), _Result()]
    )
    await gateway.structured_completion(task, "describe the columns", Trivial)
    return client, ledger


@pytest.mark.parametrize("task", UNLISTED_FOR_ANTHROPIC)
async def test_only_an_anthropic_key_runs_the_task_on_anthropic(
    task: str, keys: Callable[..., None]
) -> None:
    keys(ANTHROPIC_API_KEY=SECRET)
    assert _gateway()[0].resolve_route(task) == ["local_ollama", "anthropic_cloud"]
    client, ledger = await _run_with_only_anthropic(task)
    assert str(client.calls[-1]["model"]).startswith("anthropic/")
    assert [(r["provider"], r["event"]) for r in ledger.rows][-2:] == [
        ("anthropic_cloud", "ATTEMPT"), ("anthropic_cloud", "SUCCESS"),
    ]


@pytest.mark.parametrize("task", UNLISTED_FOR_ANTHROPIC)
async def test_negative_control_the_declared_chain_alone_reports_no_provider(
    task: str, keys: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    keys(ANTHROPIC_API_KEY=SECRET)
    monkeypatch.setattr(LLMGateway, "_also_able", lambda self, declared: [])
    with pytest.raises(LLMRouterError, match="All providers exhausted"):
        await _run_with_only_anthropic(task)


def test_the_declared_order_stays_the_preference(keys: Callable[..., None]) -> None:
    keys(ANTHROPIC_API_KEY=SECRET, OPENAI_API_KEY=SECRET, MISTRAL_API_KEY=SECRET)
    gateway = _gateway()[0]
    # Listed providers first, in their order; Anthropic, unlisted, after them,
    # although the router defines it first.
    assert gateway.resolve_route("ddl_code_generation") == [
        "local_ollama", "openai_cloud", "mistral_cloud", "anthropic_cloud",
    ]
    # An unconfigured provider is not tried at all.
    assert "gemini_cloud" not in gateway.resolve_route("ddl_code_generation")


def test_an_added_provider_never_widens_a_residency_pin(
    keys: Callable[..., None], tmp_path: Path
) -> None:
    def _eu(router: dict[str, Any]) -> None:
        router["task_routing"]["ddl_code_generation"]["max_egress_class"] = "cloud_eu"

    # OpenAI is listed and Anthropic is not; the pin strips both.
    keys(OPENAI_API_KEY=SECRET, ANTHROPIC_API_KEY=SECRET, MISTRAL_API_KEY=SECRET)
    gateway = _gateway(_router_copy(tmp_path, _eu))[0]
    assert gateway.resolve_route("ddl_code_generation") == ["local_ollama", "mistral_cloud"]

    keys(OPENAI_API_KEY=SECRET, ANTHROPIC_API_KEY=SECRET)
    # Neither configured provider is in the EU, and Ollama is still declared.
    assert gateway.resolve_route("ddl_code_generation") == ["local_ollama"]


def test_a_pin_nothing_satisfies_is_still_a_residency_refusal(
    keys: Callable[..., None], tmp_path: Path
) -> None:
    def _eu(router: dict[str, Any]) -> None:
        router["task_routing"]["socratic_tutoring"].update(
            primary="anthropic_cloud", fallback=[], max_egress_class="cloud_eu")
        router["egress_policy"]["cloud_eu"] = ["cloud_eu"]

    keys(ANTHROPIC_API_KEY=SECRET)
    gateway = _gateway(_router_copy(tmp_path, _eu))[0]
    # Mistral is EU and supported; unconfigured, so it is named, not refused.
    with pytest.raises(NoConfiguredProviderError, match=r"Mistral \(MISTRAL_API_KEY\)"):
        gateway.resolve_route("socratic_tutoring")

    def _nothing(router: dict[str, Any]) -> None:
        _eu(router)
        router["providers"].pop("mistral_cloud")

    gateway = _gateway(_router_copy(tmp_path, _nothing))[0]
    with pytest.raises(EgressResidencyError):
        gateway.resolve_route("socratic_tutoring")


# --- With no configured provider -------------------------------------------------


async def test_with_no_provider_configured_synthesis_names_what_it_supports(
    keys: Callable[..., None],
) -> None:
    keys()
    gateway, client, ledger = _gateway()
    with pytest.raises(NoConfiguredProviderError) as caught:
        await gateway.structured_completion("unstructured_doc_parsing", "orders", Trivial)
    assert client.calls == [] and ledger.rows == [], "nothing may be attempted"
    message = str(caught.value)
    for named in ("Anthropic (ANTHROPIC_API_KEY)", "Google Gemini (GEMINI_API_KEY)",
                  "OpenAI (OPENAI_API_KEY)"):
        assert named in message, message
    job_id = uuid.uuid4()
    shown = user_message(caught.value, job_id)
    assert shown.endswith(f"Reference: job {job_id}.")
    assert shown.startswith("No AI provider is configured for synthesis. It can use Anthropic")
    assert ".env" in shown


def _cloud_keys(*regions: str) -> list[str]:
    return sorted(
        p["api_key_env"] for p in ROUTER["providers"].values()
        if p.get("api_key_env") and p["egress"] != "local" and p.get("region") in regions
    )


def test_every_cloud_provider_declares_a_region() -> None:
    """Without one a provider is never a fall-through, which must be deliberate."""
    for name, provider in ROUTER["providers"].items():
        if provider["egress"] != "local":
            assert provider.get("region") in {"us", "eu", "apac"}, name


@pytest.mark.parametrize("key", _cloud_keys("us", "eu"))
def test_any_single_us_or_eu_key_makes_every_task_available(
    key: str, keys: Callable[..., None]
) -> None:
    keys(**{key: SECRET})
    report = _gateway()[0].readiness()
    assert report and all(entry["ready"] for entry in report.values()), report


# --- A provider an operator adds ---------------------------------------------------


def test_no_apac_provider_ships_and_every_listed_provider_exists() -> None:
    assert _cloud_keys("apac") == []
    assert not [n for n, p in ROUTER["providers"].items() if p["egress"] == "cloud_apac"]
    listed = {name for routes in (ROUTER["task_routing"], ROUTER["airgapped_overrides"])
              for route in routes.values() for name in [route["primary"], *route.get("fallback", [])]}
    assert listed - set(ROUTER["providers"]) == set(), "a chain names a provider that is not defined"


def _ready_tasks(router: Path) -> set[str]:
    return {task for task, entry in _gateway(router)[0].readiness().items() if entry["ready"]}


def test_the_documented_provider_serves_only_the_tasks_that_list_it(
    keys: Callable[..., None], router_with_deepseek: Path
) -> None:
    keys(**{ADDED_KEY: SECRET})
    assert _ready_tasks(router_with_deepseek) == {"unstructured_doc_parsing"}
    # The same key does nothing on the router as shipped.
    assert _ready_tasks(ROUTER_PATH) == set()


def test_negative_control_listed_nowhere_the_documented_provider_serves_nothing(
    keys: Callable[..., None], tmp_path: Path
) -> None:
    def _provider_only(router: dict[str, Any]) -> None:
        router["providers"].update(_documented_addition()["providers"])

    keys(**{ADDED_KEY: SECRET})
    assert _ready_tasks(_router_copy(tmp_path, _provider_only)) == set()


async def test_the_documented_provider_is_asked_as_the_readme_says(
    keys: Callable[..., None], router_with_deepseek: Path
) -> None:
    keys(**{ADDED_KEY: SECRET})
    gateway, client, ledger = _gateway(router_with_deepseek)
    await gateway.structured_completion("unstructured_doc_parsing", "orders", Trivial)
    (call,) = client.calls
    assert (call["model"], call["api_base"], call["api_key"], call["max_tokens"]) == (
        "openai/a-model-deepseek-offers", "https://api.deepseek.com", SECRET, 16000)
    assert [(r["provider"], r["event"]) for r in ledger.rows] == [
        ("deepseek_cloud", "ATTEMPT"), ("deepseek_cloud", "SUCCESS")]


# --- Fall-through is limited to regions the operator allows ----------------------

# The trainer lists Anthropic, OpenAI and Ollama, and the README's example does
# not add DeepSeek to it.
UNLISTING_TASK = "socratic_tutoring"


async def _anthropic_fails(router: Path, **settings: Any) -> tuple[RecordingLedger, BaseException | None]:
    gateway, _, ledger = _gateway(
        router,
        outcomes=[AuthenticationError("key refused"), *_ollama_unreachable(), _Result()],
        **settings,
    )
    try:
        await gateway.structured_completion(UNLISTING_TASK, "explain grain", Trivial)
    except LLMRouterError as exc:
        return ledger, exc
    return ledger, None


def _check_deepseek_never_contacted(ledger: RecordingLedger) -> None:
    """The check, shared by the test and its negative control."""
    reached = {str(r["provider"]) for r in ledger.rows}
    assert "deepseek_cloud" not in reached, f"the task fell through to DeepSeek: {sorted(reached)}"


async def test_an_unlisted_apac_provider_is_not_a_fallthrough_by_default(
    keys: Callable[..., None], router_with_deepseek: Path
) -> None:
    assert UNLISTING_TASK not in _documented_addition()["task_routing"], "fixture sanity"
    keys(ANTHROPIC_API_KEY=SECRET, DEEPSEEK_API_KEY=SECRET)
    ledger, failure = await _anthropic_fails(router_with_deepseek)
    _check_deepseek_never_contacted(ledger)
    assert failure is not None, "with Anthropic failing, nothing allowed was left"


async def test_with_apac_allowed_the_task_falls_through_and_the_ledger_names_it(
    keys: Callable[..., None], router_with_deepseek: Path
) -> None:
    keys(ANTHROPIC_API_KEY=SECRET, DEEPSEEK_API_KEY=SECRET)
    ledger, failure = await _anthropic_fails(router_with_deepseek, fallthrough_regions="us,eu,apac")
    assert failure is None
    # The ledger records which provider actually ran.
    assert [(r["provider"], r["event"]) for r in ledger.rows][-1] == ("deepseek_cloud", "SUCCESS")


async def test_negative_control_without_the_allow_list_check_it_falls_through(
    keys: Callable[..., None], monkeypatch: pytest.MonkeyPatch, router_with_deepseek: Path
) -> None:
    monkeypatch.setattr(LLMGateway, "_fallthrough_allowed", lambda self, provider: True)
    keys(ANTHROPIC_API_KEY=SECRET, DEEPSEEK_API_KEY=SECRET)
    ledger, _ = await _anthropic_fails(router_with_deepseek)
    with pytest.raises(AssertionError, match="the task fell through to DeepSeek"):
        _check_deepseek_never_contacted(ledger)


def test_the_allow_list_reads_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODELBOX_FALLTHROUGH_REGIONS", " US , apac ,")
    assert Settings().fallthrough_region_set == {"us", "apac"}  # type: ignore[call-arg]
    monkeypatch.setenv("MODELBOX_FALLTHROUGH_REGIONS", "us,eu")
    assert Settings().fallthrough_region_set == {"us", "eu"}  # type: ignore[call-arg]


def test_readiness_says_which_tasks_can_run(keys: Callable[..., None]) -> None:
    keys(ANTHROPIC_API_KEY=SECRET)
    report = _gateway()[0].readiness()
    assert all(entry["ready"] for entry in report.values()), report
    assert report["unstructured_doc_parsing"]["model"] == ANTHROPIC_MODEL

    keys()
    report = _gateway()[0].readiness()
    synthesis = report["unstructured_doc_parsing"]
    assert synthesis["ready"] is False and synthesis["providers"] == []
    assert synthesis["model"] is None, "no provider is configured, so no model is asked for"
    assert {"provider": "anthropic_cloud", "label": "Anthropic", "model": ANTHROPIC_MODEL,
            "key": "ANTHROPIC_API_KEY"} in synthesis["supports"]
    # Ollama is still tried for DDL generation, but nothing confirms it runs.
    ddl = report["ddl_code_generation"]
    assert ddl["providers"] == ["local_ollama"] and ddl["ready"] is False


# --- The start-up check -----------------------------------------------------------


def _fragments(value: str, size: int = 8) -> set[str]:
    return {value[i:i + size] for i in range(len(value) - size + 1)}


def _check_no_value_quoted(text: str) -> None:
    """The check, shared by the test and its negative control."""
    leaked = sorted(f for f in _fragments(SECRET) if f in text)
    assert not leaked, f"a key's value appears in the report: {leaked[:3]}"


def test_no_provider_is_named_as_missing_with_the_variables_to_set(
    keys: Callable[..., None],
) -> None:
    keys()
    problems = _gateway()[0].configuration_problems()
    synthesis = next(p for p in problems if "for synthesis" in p)
    assert synthesis.startswith("No AI provider is configured for synthesis. Set one of ")
    assert "ANTHROPIC_API_KEY" in synthesis and ".env" in synthesis


def test_a_padded_key_is_named_and_its_value_is_never_quoted(
    keys: Callable[..., None],
) -> None:
    keys(ANTHROPIC_API_KEY=f" {SECRET} ")
    gateway = _gateway()[0]
    problems = gateway.configuration_problems()
    assert any(p.startswith("ANTHROPIC_API_KEY (Anthropic) has spaces") for p in problems), problems
    _check_no_value_quoted(repr(problems) + repr(gateway.readiness()))

    keys(ANTHROPIC_API_KEY=SECRET)
    assert gateway.configuration_problems() == [], "a clean key must raise nothing"


def test_negative_control_quoting_a_value_is_caught() -> None:
    with pytest.raises(AssertionError, match="a key's value appears in the report"):
        _check_no_value_quoted(f"ANTHROPIC_API_KEY is {SECRET!r}")


def test_a_required_header_and_an_undefined_provider_are_named(
    keys: Callable[..., None], tmp_path: Path
) -> None:
    def _broken(router: dict[str, Any]) -> None:
        router["providers"]["openai_cloud"]["headers"] = {"openai-organization": "OPENAI_ORG"}
        router["task_routing"]["socratic_tutoring"]["fallback"] = ["openai_cloud", "nowhere_cloud"]

    keys(OPENAI_API_KEY=SECRET)
    problems = _gateway(_router_copy(tmp_path, _broken))[0].configuration_problems()
    assert any(p.startswith("OpenAI requires OPENAI_ORG (sent as the openai-organization header)")
               for p in problems), problems
    assert "the trainer names provider 'nowhere_cloud', which the router configuration does not define." in problems


@pytest.fixture
def shipped_gateway(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The process-wide gateway, built from the shipped router for this test.

    Installed directly rather than by pointing a settings object at the
    router: other tests replace `app.main.settings` and clear the settings
    cache, so a path set on one object may not be the one the gateway reads.
    """
    monkeypatch.setattr(llm_gateway, "_gateway", LLMGateway(
        Settings(model_router_config_path=str(ROUTER_PATH)),  # type: ignore[call-arg]
    ))
    yield


async def test_health_carries_the_problems_and_the_readiness(
    keys: Callable[..., None], shipped_gateway: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import create_app
    from app.services import audit_log

    monkeypatch.setattr(audit_log, "_failures", audit_log._WriteFailures())
    keys()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        body = (await c.get("/health")).json()
    assert body["status"] == "ok", "no provider is a supported configuration"
    providers = body["providers"]
    assert any(p.startswith("No AI provider is configured for synthesis") for p in providers["problems"])
    assert providers["tasks"]["unstructured_doc_parsing"]["ready"] is False


async def test_health_names_the_model_each_task_asks_for(
    keys: Callable[..., None], shipped_gateway: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import create_app
    from app.services import audit_log

    monkeypatch.setattr(audit_log, "_failures", audit_log._WriteFailures())
    keys(ANTHROPIC_API_KEY=SECRET)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        tasks = (await c.get("/health")).json()["providers"]["tasks"]
    assert tasks["unstructured_doc_parsing"]["model"] == ANTHROPIC_MODEL
    # The first provider's model, not one model repeated for every task.
    assert tasks["ddl_code_generation"]["model"] == (
        ROUTER["providers"]["local_ollama"]["default_model"]
    )


async def test_startup_names_the_model_each_task_asks_for(
    keys: Callable[..., None], shipped_gateway: None
) -> None:
    keys(ANTHROPIC_API_KEY=SECRET)
    lines = llm_gateway.get_llm_gateway().configured_models()
    assert len(lines) == len(ROUTER["task_routing"]), lines
    assert f"synthesis: {ANTHROPIC_MODEL} (Anthropic)" in lines, lines
    # Nothing is claimed for a task no configured provider can run.
    keys()
    assert not any(line.startswith("synthesis:") for line in
                   llm_gateway.get_llm_gateway().configured_models())


async def test_startup_logs_each_problem(
    keys: Callable[..., None], shipped_gateway: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import main

    async def _nothing(*_: object) -> None:
        return None

    monkeypatch.setattr(main, "_seed_dev_user", _nothing)
    monkeypatch.setattr(main, "dispose_engine", _nothing)
    keys(ANTHROPIC_API_KEY=f"{SECRET} ")

    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    target = logging.getLogger(main.__name__)
    target.addHandler(handler)
    try:
        async with main.lifespan(main.create_app()):
            pass
    finally:
        target.removeHandler(handler)
    logged = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert any("AI provider configuration: ANTHROPIC_API_KEY (Anthropic) has spaces" in m
               for m in logged), logged
    models = [r.getMessage() for r in records if r.getMessage().startswith("AI model for ")]
    assert models == [f"AI model for {line}"
                      for line in llm_gateway.get_llm_gateway().configured_models()]
    assert models, "start-up named no model"
    _check_no_value_quoted(repr(logged))
