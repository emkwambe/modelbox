"""The install kit is the appliance of this repository, from published images.

`scripts/build_kit.py` changes three files and copies the rest. Each difference
is asserted here against the file it is made from, so that a setting added to the
appliance's compose file reaches the kit, and nothing else is different. The kit
itself is installed and run in `tests/blackbox/test_printed_guide.py`.
"""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import io
import re
import tarfile
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from app.core.config import Settings
from app.services.llm_gateway import LLMGateway

APP = Path(__file__).resolve().parents[2]
BACKEND = "registry.test/modelbox-backend@sha256:" + "a" * 64
FRONTEND = "registry.test/modelbox-frontend@sha256:" + "b" * 64
COMPOSE, ROUTER = "docker/docker-compose.appliance.yml", "config/model_router.yaml"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_kit", APP / "scripts" / "build_kit.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_kit = _load()


@pytest.fixture(scope="module")
def kit() -> dict[str, bytes]:
    return build_kit.kit_files(APP, "9.8.7", BACKEND, FRONTEND)


def _ours(path: str) -> str:
    return (APP / path).read_text(encoding="utf-8")


def test_the_compose_file_differs_from_the_appliances_only_as_stated(kit: dict[str, bytes]) -> None:
    made, ours = yaml.safe_load(kit[COMPOSE]), yaml.safe_load(_ours(COMPOSE))
    images = {"modelbox-ui": FRONTEND, "modelbox-backend": BACKEND, "modelbox-worker": BACKEND,
              "modelbox-migrate": BACKEND}
    for name, image in images.items():
        assert "build" in ours["services"][name], f"fixture sanity: {name} is built here"
        del ours["services"][name]["build"]
        ours["services"][name]["image"] = image
    del ours["services"]["ollama-engine"], ours["volumes"]["ollama_storage"]
    assert ours["services"]["modelbox-ui"]["ports"] == ["${UI_PORT:-3000}:3000"], "fixture sanity: open to others here"
    ours["services"]["modelbox-ui"]["ports"] = ["127.0.0.1:${UI_PORT:-3000}:3000"]
    tls = made["services"].pop("modelbox-tls")

    def without_the_windows_script(value: object) -> object:
        return yaml.safe_load(yaml.safe_dump(value, width=1000).replace("scripts/init-env.ps1 or ", ""))

    assert made == without_the_windows_script(ours)
    assert tls["profiles"] == ["tls"], "HTTPS is off until it is turned on"
    assert [p for s in made["services"].values() for p in s.get("ports", [])] == ["127.0.0.1:${UI_PORT:-3000}:3000"]


def test_every_image_is_named_by_its_digest(kit: dict[str, bytes]) -> None:
    images = [s["image"] for s in yaml.safe_load(kit[COMPOSE])["services"].values()]
    assert len(images) == 7
    assert [i for i in images if not re.fullmatch(r"\S+@sha256:[0-9a-f]{64}", i)] == []
    assert kit["IMAGES"].decode() == f"modelbox-backend {BACKEND}\nmodelbox-frontend {FRONTEND}\n"


@pytest.mark.parametrize("image", ["registry.test/modelbox-backend:9.8.7", "registry.test/modelbox-backend",
                                   "registry.test/modelbox-backend@sha256:abc"])
def test_an_image_without_a_digest_is_refused(image: str) -> None:
    with pytest.raises(build_kit.CannotBuild, match="by digest"):
        build_kit.kit_files(APP, "9.8.7", image, FRONTEND)


def test_the_router_file_differs_by_one_setting(kit: dict[str, bytes]) -> None:
    made, ours = yaml.safe_load(kit[ROUTER]), yaml.safe_load(_ours(ROUTER))
    assert made["providers"]["local_ollama"].pop("api_key_env") == "LOCAL_OLLAMA_KEY"
    assert made == ours
    text = kit[ROUTER].decode()
    assert "Never set LOCAL_OLLAMA_KEY" in text[:text.index('api_key_env: "LOCAL_OLLAMA_KEY"')]


def _configured(kit: dict[str, bytes], tmp_path: Path) -> set[str]:
    router = tmp_path / "router.yaml"
    router.write_bytes(kit[ROUTER])
    gateway = LLMGateway(Settings(model_router_config_path=str(router)))  # type: ignore[call-arg]
    return {name for name in gateway.providers if gateway.is_configured(name)}


def test_only_a_provider_whose_key_is_set_is_configured(
    kit: dict[str, bytes], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    keys = {name: p["api_key_env"] for name, p in yaml.safe_load(kit[ROUTER])["providers"].items()}
    assert "local_ollama" in keys and len(keys) >= 5, "fixture sanity"
    for variable in keys.values():
        monkeypatch.setenv(variable, "")  # as an empty line in .env sets it
    assert _configured(kit, tmp_path) == set()
    for name, variable in keys.items():
        with monkeypatch.context() as patch:
            patch.setenv(variable, "a-key")
            assert _configured(kit, tmp_path) == {n for n, v in keys.items() if v == variable}, name


def test_negative_control_the_shipped_router_file_leaves_the_local_one_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for provider in yaml.safe_load(_ours(ROUTER))["providers"].values():
        if "api_key_env" in provider:
            monkeypatch.setenv(provider["api_key_env"], "")
    assert _configured({ROUTER: _ours(ROUTER).encode()}, tmp_path) == {"local_ollama"}


def test_the_same_inputs_give_the_same_archive(kit: dict[str, bytes]) -> None:
    made = build_kit.archive("modelbox-9.8.7", kit)
    assert made == build_kit.archive("modelbox-9.8.7", dict(reversed(kit.items())))
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(made))) as tar:
        entries = {e.name: e for e in tar.getmembers()}
        assert set(entries) == {f"modelbox-9.8.7/{path}" for path in kit}
        for path, content in kit.items():
            held = tar.extractfile(f"modelbox-9.8.7/{path}")
            assert held is not None and held.read() == content
    assert {path for path in kit if b"\r" in kit[path]} == set(), "a script with these would not run"


def test_the_sums_cover_every_file(kit: dict[str, bytes]) -> None:
    sums = dict(reversed(line.split("  ", 1)) for line in kit["SHA256SUMS"].decode().splitlines())
    assert sums == {path: hashlib.sha256(content).hexdigest() for path, content in kit.items() if path != "SHA256SUMS"}


def test_it_holds_every_file_that_the_guides_commands_name(kit: dict[str, bytes]) -> None:
    blocks = "".join(re.findall(r"```bash\n(.*?)```", kit["docs/OPERATOR_GUIDE.md"].decode(), re.DOTALL))
    named = set(re.findall(r"(?<![\w/\"$])((?:scripts|docker|config)/[\w./-]+\w)", blocks))
    assert {"scripts/init-env.sh", "scripts/backup.sh", "scripts/diagnostics.sh", COMPOSE, ROUTER} <= named
    assert named - set(kit) == set()
    assert any(path.startswith("tls/") for path in kit), "Docker would make the folder as root"


def test_the_notes_say_never_to_set_the_local_models_variable(kit: dict[str, bytes]) -> None:
    for path in ("README.txt", "docs/OPERATOR_GUIDE.md"):
        text = " ".join(kit[path].decode().replace("`", "").replace("*", "").split())
        assert "ever set LOCAL_OLLAMA_KEY" in text and "offers no local model" in text, path


def test_a_router_file_it_does_not_know_is_refused() -> None:
    with pytest.raises(build_kit.CannotBuild):
        build_kit.kit_router("providers: {}\n")
