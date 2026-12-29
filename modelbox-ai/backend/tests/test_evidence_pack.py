"""The evidence pack (``evidence/``): every demonstration holds, and can fail.

The scenario ``evidence/run_evidence.sh`` runs on a fresh appliance is run here
against the application in process: the same steps, over the same API, with real
credentials and sessions made as the application makes them. The Evidence Pack
job in CI runs it on the appliance itself.

Negative controls: for each step, an application that answers one thing wrongly
must stop the scenario at that step; and an index with a question that has no
artifact, a missing artifact, or an artifact nobody indexed is refused.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.api.v1.endpoints.jobs import get_job_enqueuer
from app.core.config import get_settings
from app.models.metadata_store import EgressAudit, WorkspaceMember
from app.services.job_service import JobService
from app.services.llm_gateway import LLMGateway
from tests._real_auth import bearer, make_user, sqlite_session

EVIDENCE = Path(__file__).resolve().parents[2] / "evidence"
sys.path.insert(0, str(EVIDENCE))
import run as evidence_run
import scenario

#: Given a request and its true reply, the reply the scenario is shown.
Lie = Callable[[str, str, str, scenario.Reply], scenario.Reply]


class InProcess:
    """The application behind the scenario's interface. The scenario is
    synchronous, so it runs in a thread and each request in the test's loop."""

    def __init__(self, client: AsyncClient, session: AsyncSession, headers: dict[str, dict[str, str]],
                 workspace_id: str) -> None:
        self.client, self.session, self.headers, self.workspace_id = client, session, headers, workspace_id
        self.loop = asyncio.get_running_loop()
        self.lie: Lie = lambda method, path, person, reply: reply
        self.controls = {name: value for name, value in scenario.AI_OFF.items()}
        self.extra_rows = 0

    def request(self, method: str, path: str, person: str | None, *, params: dict[str, str] | None = None,
                body: Any = None, form: dict[str, str] | None = None, file: Path | None = None) -> scenario.Reply:
        # The web interface forwards /api/health to the backend's /health.
        call = self.client.request(
            method, "/health" if path == "/api/health" else path, params=params, json=body, data=form,
            files={"file": (file.name, file.read_bytes(), "application/sql")} if file else None,
            headers=self.headers[person] if person else {})
        reply = asyncio.run_coroutine_threadsafe(call, self.loop).result(timeout=60)
        return self.lie(method, path, person or "", scenario.Reply(reply.status_code, reply.text))

    def configuration(self) -> dict[str, dict[str, Any]]:
        return {s: {"controls": self.controls, "provider_keys_set": []} for s in scenario.SERVICES}

    def images(self) -> dict[str, str]:
        return {"modelbox-backend": "in process, no image"}

    def ledger_rows(self) -> int:
        async def count() -> int:
            async with self.session.info["maker"]() as fresh:
                return (await fresh.execute(select(func.count()).select_from(EgressAudit))).scalar_one()

        return asyncio.run_coroutine_threadsafe(count(), self.loop).result(timeout=60) + self.extra_rows


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    """A database, with the settings of an appliance that has AI off."""
    for name, value in scenario.AI_OFF.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("MODEL_ROUTER_CONFIG_PATH", str(EVIDENCE.parent / "config" / "model_router.yaml"))
    get_settings.cache_clear()
    # app.main reads its settings once, when it is first imported, which an
    # earlier test may have done. An appliance starts with them.
    monkeypatch.setattr("app.main.settings", get_settings())
    async for s in sqlite_session(monkeypatch):
        yield s
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def api(session: AsyncSession) -> AsyncIterator[InProcess]:
    from app.main import create_app

    owner = await cli.create_owner(session, evidence_run.PEOPLE["modeler"], "a-long-enough-password", "Merger")
    workspace = (await session.execute(select(WorkspaceMember.workspace_id))).scalar_one()
    approver = await make_user(session, evidence_run.PEOPLE["approver"])
    session.add(WorkspaceMember(workspace_id=workspace, user_id=approver.user_id, role="APPROVER"))
    await session.commit()
    running: set[asyncio.Task[None]] = set()

    async def work(job_id: str) -> None:
        """The worker's part, on the same database, with the real gateway."""
        async with session.info["maker"]() as own:
            await JobService.process_job(own, LLMGateway(get_settings()), uuid.UUID(job_id))
            await own.commit()

    # Not real_client: each request gets its own session, as in production.
    app = create_app()
    app.dependency_overrides[get_job_enqueuer] = lambda: lambda job_id: running.add(asyncio.create_task(work(job_id)))
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield InProcess(client, session, {"modeler": bearer(owner), "approver": bearer(approver)}, str(workspace))
    await asyncio.gather(*running)


async def test_every_demonstration_holds_and_the_index_matches_its_artifacts(api: InProcess, tmp_path: Path) -> None:
    run = await asyncio.to_thread(scenario.run_scenario, api, tmp_path)
    assert {step for step, _ in run.checks} == {name for name, _ in scenario.STEPS}
    assert scenario.index_problems((tmp_path / "EVIDENCE_INDEX.md").read_text(encoding="utf-8"), tmp_path) == []
    # Six questions, and an artifact folder for each of the seven steps.
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == [
        "01-import", "02-decision", "03-mapping", "04-approval", "05-drift", "06-exports", "07-egress"]
    assert "| modelbox-backend | in process, no image |" in (tmp_path / "IMAGES.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# The published-images mode: only by digest, and only what was asked for
# ---------------------------------------------------------------------------
_BACKEND = "ghcr.io/example/modelbox-backend@sha256:" + "a" * 64
_FRONTEND = "ghcr.io/example/modelbox-frontend@sha256:" + "b" * 64


def _run_script(out: Path, **images: str) -> subprocess.CompletedProcess[str]:
    """The script, told to write to a folder that is not empty, so that it stops
    there at the latest and starts nothing."""
    out.mkdir(exist_ok=True)
    (out / "kept.md").write_text("Someone's file.", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("EVIDENCE_")}
    return subprocess.run(["sh", (EVIDENCE / "run_evidence.sh").as_posix(), out.as_posix()], capture_output=True,
                          text=True, check=False, env={**env, **images}, timeout=60)


@pytest.mark.parametrize("backend", ["ghcr.io/example/modelbox-backend:1.15.0", _BACKEND[:-1], _BACKEND + "0",
                                     "", "sha256:" + "a" * 64])
def test_a_published_image_not_named_by_its_digest_is_refused(tmp_path: Path, backend: str) -> None:
    refused = _run_script(tmp_path / "out", EVIDENCE_BACKEND_IMAGE=backend, EVIDENCE_FRONTEND_IMAGE=_FRONTEND)
    assert refused.returncode == 2
    assert "EVIDENCE_BACKEND_IMAGE must name an image by its digest" in refused.stderr


def test_negative_control_two_digests_or_no_image_pass_that_check(tmp_path: Path) -> None:
    for images in ({"EVIDENCE_BACKEND_IMAGE": _BACKEND, "EVIDENCE_FRONTEND_IMAGE": _FRONTEND}, {}):
        stopped = _run_script(tmp_path / "out", **images)
        assert stopped.returncode == 2, "fixture sanity: it stopped before it started anything"
        assert "digest" not in stopped.stderr


def test_a_service_that_runs_another_image_than_the_one_asked_for_is_found() -> None:
    asked = evidence_run.asked_images({"EVIDENCE_BACKEND_IMAGE": _BACKEND, "EVIDENCE_FRONTEND_IMAGE": _FRONTEND})
    assert set(asked) == {"modelbox-ui", "modelbox-backend", "modelbox-worker", "modelbox-migrate"}
    running = {service: [image, "another/name@sha256:" + "c" * 64] for service, image in asked.items()}
    assert evidence_run.wrong_images(running, asked) == []
    running["modelbox-worker"] = [_BACKEND.replace("a" * 64, "d" * 64)]
    del running["modelbox-ui"]
    assert evidence_run.wrong_images(running, asked) == ["modelbox-ui", "modelbox-worker"]
    # A build has no digest to hold it to.
    assert evidence_run.asked_images({}) == {}


# ---------------------------------------------------------------------------
# Negative controls: one wrong answer, and the scenario stops at that step
# ---------------------------------------------------------------------------
def _replace(path_part: str, old: str, new: str) -> Lie:
    def lie(method: str, path: str, person: str, reply: scenario.Reply) -> scenario.Reply:
        return scenario.Reply(reply.status, reply.text.replace(old, new)) if path_part in path else reply
    return lie


def _own_act_allowed(path_part: str) -> Lie:
    def lie(method: str, path: str, person: str, reply: scenario.Reply) -> scenario.Reply:
        return scenario.Reply(200, "{}") if path.endswith(path_part) and person == "modeler" else reply
    return lie


def _a_drift_is_missing(method: str, path: str, person: str, reply: scenario.Reply) -> scenario.Reply:
    if not path.endswith("/drift"):
        return reply
    body = reply.json()
    for name in [n for n in body["files"] if n.endswith(".json")]:
        report = json.loads(body["files"][name])
        report["drifts"].pop()
        body["files"][name] = json.dumps(report)
    return scenario.Reply(reply.status, json.dumps(body))


WRONG: dict[str, tuple[str, Lie]] = {
    "an import that does not reconcile": ("step 1", _replace("import-report", '"reconciled"', '"unreconciled"')),
    "an unreadable statement the report does not name": ("step 1", _replace("import-report", "teller_drawer", "?")),
    "an author who may sign off": ("step 2", _own_act_allowed("/sign-off")),
    "a history without its evidence": ("step 2", _replace("/export", "evidence_added", "commented")),
    "an export that hides an open decision": (
        "step 2", _replace("/export", "draft: open decisions 1", "final; rendered for postgres")),
    "a silent column reported as mapped": ("step 3", _replace("/export", "1 silent", "0 silent")),
    "an author who may approve": ("step 4", _own_act_allowed("/approve")),
    "an approval that does not lapse": (
        "step 4", _replace("/export", '"final":false,"approved":false', '"final":true,"approved":true')),
    "a missing drift": ("step 5", _a_drift_is_missing),
    "a stale approval shown as final": ("step 6", _replace("/export", "draft: not approved at version", "final")),
    "a ledger with a request in it": ("step 7", _replace("/egress/events", '"total":0', '"total":1')),
    "an AI request that fails for another reason": ("step 7", _replace("/jobs/", "turned off", "unavailable")),
    "an appliance that is not air-gapped": ("step 7", _replace("/health", '"airgapped":true', '"airgapped":false')),
}


@pytest.mark.parametrize("wrong", WRONG)
async def test_negative_control_a_wrong_answer_stops_the_scenario_at_its_step(
    api: InProcess, tmp_path: Path, wrong: str
) -> None:
    step, api.lie = WRONG[wrong]
    if wrong == "an approval that does not lapse":
        # Only after the change: before the first approval a draft is right.
        changed, lie = [], api.lie

        def after_the_change(method: str, path: str, person: str, reply: scenario.Reply) -> scenario.Reply:
            changed.extend([path] if path.endswith("/graph") else [])
            return lie(method, path, person, reply) if changed else reply

        api.lie = after_the_change
    with pytest.raises(scenario.EvidenceError, match=f"^{step}, "):
        await asyncio.to_thread(_step_7 if step == "step 7" else scenario.run_scenario, api, tmp_path)
    assert not (tmp_path / "EVIDENCE_INDEX.md").exists(), "a failed run must not leave an index"


def _step_7(api: InProcess, out: Path) -> None:
    """The last step alone: it uses nothing the earlier ones made."""
    scenario.step_7_egress(scenario.Run(api, out, "step 7, egress"))


async def test_negative_control_an_ai_control_left_on_or_an_unseen_ledger_row_stops_step_7(
    api: InProcess, tmp_path: Path
) -> None:
    await asyncio.to_thread(_step_7, api, tmp_path)  # alone, and true, it passes
    api.extra_rows = 1  # a row of no workspace, which the API can count but not show
    with pytest.raises(scenario.EvidenceError, match="^step 7, egress: the egress ledger holds no request"):
        await asyncio.to_thread(_step_7, api, tmp_path)
    api.controls = {**scenario.AI_OFF, "MODELBOX_ALLOW_PROVIDER_CALLS": "1"}
    with pytest.raises(scenario.EvidenceError, match="^step 7, egress: modelbox-backend has AI switched off by both"):
        await asyncio.to_thread(_step_7, api, tmp_path)


def _artifacts(tmp_path: Path) -> str:
    """An index of one question, and the artifact it names."""
    (tmp_path / "01-import").mkdir()
    (tmp_path / "01-import" / "report.md").write_text("A report.", encoding="utf-8")
    return "| 1 | A question? | [the report](01-import/report.md) | PL-018 | A limit. |\n"


def test_an_index_row_needs_an_artifact_an_entry_and_a_limit(tmp_path: Path) -> None:
    index = _artifacts(tmp_path)
    assert scenario.index_problems(index, tmp_path) == []
    for part in ("[the report](01-import/report.md)", "PL-018", "A limit."):
        problems = scenario.index_problems(index.replace(part, ""), tmp_path)
        assert "question 1 lacks an artifact, a Proof Log entry or a limit" in problems, part
    assert scenario.index_problems("", tmp_path)[0] == "the index asks no question"


def test_a_missing_empty_or_unlisted_artifact_is_found(tmp_path: Path) -> None:
    index = _artifacts(tmp_path)
    (tmp_path / "extra.md").write_text("Not in the index.", encoding="utf-8")
    (tmp_path / "01-import" / "report.md").write_text("", encoding="utf-8")
    assert scenario.index_problems(index + "[gone](02-decision/)", tmp_path) == [
        "01-import/report.md is linked, and is missing or empty", "02-decision/ is linked, and is missing or empty",
        "extra.md is not in the index"]


# ---------------------------------------------------------------------------
# The files a reader gets
# ---------------------------------------------------------------------------
def test_every_schema_says_in_its_first_lines_that_it_is_invented() -> None:
    schemas = sorted((EVIDENCE / "schemas").glob("*.sql"))
    assert len(schemas) == 4
    for path in schemas:
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:3])
        assert "an INVENTED schema" in head and "no real institution" in head, path.name


def test_a_secret_in_an_artifact_is_found(tmp_path: Path) -> None:
    _artifacts(tmp_path)
    assert evidence_run.leaked(tmp_path, {"not-in-any-file"}) == []
    assert evidence_run.leaked(tmp_path, {"A report"}) == ["01-import/report.md"]


def test_the_script_is_posix_shell_and_refuses_before_it_starts_anything() -> None:
    script = (EVIDENCE / "run_evidence.sh").read_text(encoding="utf-8")
    checked = subprocess.run(["sh", "-n", (EVIDENCE / "run_evidence.sh").as_posix()], capture_output=True, text=True,
                             check=False)
    assert checked.returncode == 0, checked.stderr
    body = script.split("set -eu", 1)[1]
    # Every refusal comes before the file is written and before anything starts.
    assert body.rindex('refuse "') < body.index("init-env.sh") < body.index("compose up")
    assert "MODELBOX_ALLOW_PROVIDER_CALLS=0\n" in body and "AIRGAPPED=${EVIDENCE_AIRGAPPED:-true}\n" in body
