"""The operator guide's list of hosts is the one the product asks for.

Each provider is given a made-up key and asked for a draft, through the real
gateway, the kit's router file and the real client library, in a process where
every name look-up is recorded and fails. So nothing leaves, and what is recorded
is where a request would have gone. The list that a firewall is opened by is then
held to it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ROUTER = ROOT / "config" / "model_router.yaml"
GUIDE = ROOT / "docs" / "OPERATOR_GUIDE.md"

#: Run on its own: it replaces the look-up of names for the whole process.
ASK = '''
import asyncio, json, socket, sys
asked = []
def refuse(host, *args, **kwargs):
    asked.append(host.decode() if isinstance(host, bytes) else host)
    raise socket.gaierror(socket.EAI_NONAME, "no look-ups here")
socket.getaddrinfo = refuse

from pydantic import BaseModel
from app.core.config import Settings
from app.services import llm_gateway

class Answer(BaseModel):
    text: str

class Ledger:
    async def record_attempt(self, attempt):
        pass
    async def record_outcome(self, attempt, **outcome):
        pass

async def main():
    gateway = llm_gateway.LLMGateway(Settings(model_router_config_path=sys.argv[1], allow_provider_calls=True),
                                     ledger=Ledger())
    try:
        await gateway.structured_completion("schema_reasoning_and_erd", "One table.", Answer)
    except Exception as exc:
        print(type(exc).__name__, str(exc)[:300], file=sys.stderr)

asyncio.run(main())
print("HOSTS " + json.dumps(sorted({h for h in asked if h})))
'''


def _listed() -> dict[str, str]:
    """The guide's table: each provider's key variable, and its host."""
    section = GUIDE.read_text(encoding="utf-8").split("## Hosts to allow", 1)[1].split("\n## ", 1)[0]
    return dict(re.findall(r"^\| [^|]+ \| `([A-Z_]+_API_KEY)` \| `([a-z0-9.-]+)` \|", section, re.MULTILINE))


def _keys() -> dict[str, str]:
    providers = yaml.safe_load(ROUTER.read_text(encoding="utf-8"))["providers"]
    return {p["api_key_env"]: name for name, p in providers.items() if p["egress"].startswith("cloud")}


def _kit_router() -> str:
    spec = importlib.util.spec_from_file_location("build_kit", ROOT / "scripts" / "build_kit.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text: str = module.kit_router(ROUTER.read_text(encoding="utf-8"))
    return text


def _hosts(variable: str, tmp_path: Path) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k not in _keys()} | {variable: "made-up-for-a-test"}
    script, router = tmp_path / "ask.py", tmp_path / "router.yaml"
    script.write_text(ASK, encoding="utf-8")
    router.write_text(_kit_router(), encoding="utf-8")
    # The image sets the second, so that the library asks nobody for its price list.
    env |= {"PYTHONPATH": str(ROOT / "backend"), "LITELLM_LOCAL_MODEL_COST_MAP": "True"}
    done = subprocess.run([sys.executable, str(script), str(router)], cwd=ROOT / "backend", capture_output=True,
                          text=True, check=False, timeout=110, env=env)
    found = re.search(r"^HOSTS (.*)$", done.stdout, re.MULTILINE)
    assert found, done.stderr[-1500:]
    hosts = json.loads(found[1])
    assert hosts, f"nothing was asked for, so this says nothing: {done.stderr[-600:]}"
    return hosts


def test_the_guide_lists_every_cloud_provider() -> None:
    assert set(_listed()) == set(_keys())


@pytest.mark.parametrize("variable", sorted(_keys()))
def test_a_provider_is_asked_at_the_host_that_the_guide_lists(variable: str, tmp_path: Path) -> None:
    assert _hosts(variable, tmp_path) == [_listed()[variable]]
