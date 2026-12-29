"""The overview says what the workspace's own records say, and changes when they do.

A workspace is taken from empty to an approved mapping, a lapse, an open
blocking decision, its settlement, a drift report and a final export, over HTTP
with real credentials. At each point the overview is read and compared with
what the records' own routes answer: the decision list, the mapping's report,
the export's label. So a count that the overview worked out for itself, or one
written into it, disagrees somewhere on the way.

Negative controls: a count written in, which disagrees with the routes, and
two comparisons in the other order, which bring the drift back.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_llm_gateway
from app.core.config import Settings
from app.models.metadata_store import AuditEvent, DataModel, EgressAudit
from app.schemas.overview import ApproveStep, DecideStep, MapStep
from app.services import llm_gateway, workspace_overview
from app.services.llm_gateway import LLMGateway
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

_V1 = "/api/v1"
SCHEMAS = Path(__file__).resolve().parents[2] / "evidence" / "schemas"
SOURCE = "CREATE TABLE src_orders (order_id INT PRIMARY KEY, amount NUMERIC(10,2));"
TARGET = "CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2), note VARCHAR(20));"
#: ``total`` is wider, ``note`` is gone and ``paid_on`` is new.
DEPLOYED = "CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(12,2), paid_on DATE);"
QUESTION = "Does an order total include tax?"


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


class World:
    """The people and one workspace, and the calls they make."""

    def __init__(self, client: Any, people: dict[str, Any], ws: str) -> None:
        self.client, self.people, self.ws = client, people, ws

    async def call(self, method: str, path: str, who: str = "maker", **sent: Any) -> Any:
        response = await self.client.request(method, f"{_V1}{path}", headers=bearer(self.people[who]), **sent)
        assert response.is_success, f"{method} {path} by {who}: {response.status_code} {response.text[:300]}"
        return response.json() if response.content else None

    async def overview(self) -> dict[str, Any]:
        return dict(await self.call("GET", f"/workspaces/{self.ws}/overview", "viewer"))

    async def imported(self, ddl: str, title: str, dialect: str = "postgres", name: str = "m.sql") -> str:
        made = await self.call("POST", "/import/ddl", params={"workspace_id": self.ws},
                               data={"dialect": dialect, "title": title},
                               files={"file": (name, ddl.encode(), "application/sql")})
        return str(made["model_id"])

    async def compared(self, model: str, deployed: str) -> dict[str, int]:
        made = await self.call("POST", f"/model/{model}/drift", data={"dialect": "postgres", "format": "json"},
                               files={"file": ("deployed.sql", deployed.encode(), "application/sql")})
        return {k.replace("-", "_"): v for k, v in made["summary"].items()
                if k in ("breaking", "non-breaking", "informational")}

    async def widened(self, model: str, column: str) -> None:
        graph = await self.call("GET", f"/model/{model}")
        next(c for c in graph["entities"][0]["columns"] if c["name"] == column)["data_type"] = "INT"
        await self.call("PUT", f"/model/{model}/graph",
                        json={"entities": graph["entities"], "relationships": graph["relationships"]})


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> AsyncIterator[World]:
    people = {name: await make_user(session, f"{name}@example.com") for name in ("maker", "approver", "viewer", "outsider")}
    ws = await make_workspace(session, "Example engagement", {
        people["maker"]: "MEMBER", people["approver"]: "APPROVER", people["viewer"]: "VIEWER"})
    await session.commit()
    async with real_client(session) as client:
        yield World(client, people, str(ws.workspace_id))


def _items(seen: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [item for item in seen["attention"] if item["kind"] == kind]


async def _mapped(w: World, source: str, target: str, *, approve: bool = True) -> str:
    """A mapping of every column of ``target`` but ``note``, declared unmapped."""
    made = await w.call("POST", f"/model/{target}/mappings", json={"source_model_id": source, "title": "Shop to warehouse"})
    document = str(made["document"]["document_id"])
    for column, taken in (("order_id", "order_id"), ("total", "amount")):
        await w.call("POST", f"/mappings/{document}/entries", json={
            "target": {"entity": "orders", "column": column}, "kind": "mapped",
            "sources": [{"entity": "src_orders", "column": taken}]})
    await w.call("POST", f"/mappings/{document}/entries", json={
        "target": {"entity": "orders", "column": "note"}, "kind": "not_yet_mapped",
        "fields": {"rule_description": "Nothing holds it."}})
    if approve:
        await w.call("POST", f"/mappings/{document}/approve", "approver", json={})
    return document


async def _agrees(w: World, seen: dict[str, Any]) -> None:
    """Each number against the answer of the records' own routes."""
    decisions = (await w.call("GET", f"/workspaces/{w.ws}/decisions"))["decisions"]
    standing = [d for d in decisions if d["status"] != "superseded"]
    assert seen["decisions"] == {"open": sum(d["is_open"] for d in standing),
                                 "settled": sum(not d["is_open"] for d in standing)}
    documents = await w.call("GET", f"/workspaces/{w.ws}/mappings")
    reports = [(await w.call("GET", f"/mappings/{d['document_id']}"))["completeness"] for d in documents]
    assert seen["mappings"] == {"documents": len(documents), **{
        k: sum(r[k] for r in reports)
        for k in ("total", "mapped", "explicitly_unmapped", "pending", "silent", "in_drift")}}
    assert seen["approvals"] == {
        "approved": sum(d["status"] == "approved" for d in documents),
        "lapsed": sum(bool(d["approval_lapsed"]) for d in documents),
        "draft": sum(d["status"] == "draft" and not d["approval_lapsed"] for d in documents)}
    for row in seen["models"]:
        exported = (await w.call("GET", f"/model/{row['model_id']}/export", params={"format": "dbt"}))["approval"]
        assert row["export_final"] is exported["final"] and row["version"] == exported["version"]
        if not exported["final"]:
            assert f"draft: {row['export_reason']}" == exported["label"]
    assert seen["exports"] == {"final": sum(r["export_final"] for r in seen["models"]),
                               "draft": sum(not r["export_final"] for r in seen["models"])}


# ---------------------------------------------------------------------------
# From empty to final
# ---------------------------------------------------------------------------
async def test_an_empty_workspace_is_all_noughts_and_needs_nothing(world: World) -> None:
    seen = await world.overview()
    assert (seen["title"], seen["example_data"], seen["attention"], seen["models"]) == (
        "Example engagement", False, [], [])
    steps = [v for step in ("imports", "decisions", "mappings", "approvals", "exports") for v in seen[step].values()]
    assert set(steps) == {0} and seen["egress"] == {"days": 7, "requests": 0, "unattributed": 0}


async def test_the_overview_follows_the_records_from_import_to_final(world: World) -> None:
    w = world
    source, target = await w.imported(SOURCE, "Shop"), await w.imported(TARGET, "Warehouse")
    document = await _mapped(w, source, target, approve=False)
    seen = await w.overview()
    await _agrees(w, seen)
    assert seen["imports"] == {"imported": 2, "reconciled": 2, "not_imported": 0}
    assert (seen["mappings"]["mapped"], seen["mappings"]["explicitly_unmapped"], seen["approvals"]["draft"]) == (2, 1, 1)
    assert sorted((r["title"], r["dialect"], r["import_status"], r["tables"]) for r in seen["models"]) == [
        ("Shop", "postgres", "reconciled", 1), ("Warehouse", "postgres", "reconciled", 1)]
    assert seen["attention"] == [], "a draft nobody has approved is work to do and not an alarm"

    await w.call("POST", f"/mappings/{document}/approve", "approver", json={})
    seen = await w.overview()
    await _agrees(w, seen)
    assert seen["approvals"] == {"approved": 1, "lapsed": 0, "draft": 0} and seen["attention"] == []

    # The source changes: the approval lapses, and the item says what changed.
    await w.widened(source, "amount")
    seen = await w.overview()
    await _agrees(w, seen)
    (item,) = _items(seen, "mapping_lapsed")
    assert (item["title"], item["subject_id"], item["state"]) == ("Shop to warehouse", document, "approval lapsed")
    assert item["reason"].startswith("src_orders.amount changed type (")
    assert item["reason"].endswith("to INT). The approval covered the old schema, so it no longer holds.")
    assert item["since"] is not None

    # A blocking question on the warehouse, from no answer to its sign-off.
    decision = (await w.call("POST", f"/workspaces/{w.ws}/decisions", json={
        "question": QUESTION, "blocking": True, "elements": [{"model_id": target}]}))["decision_id"]
    await w.call("POST", f"/workspaces/{w.ws}/decisions", json={"question": "What is a note?", "blocking": False})
    await w.call("POST", f"/model/{target}/approve", "approver")
    (item,) = _items(await w.overview(), "blocking_decision")
    assert (item["title"], item["state"], item["proposed_answer"], item["evidence_count"]) == (
        QUESTION, "no answer yet", None, 0)
    path = f"/decisions/{decision}"
    proposed = await w.call("POST", f"{path}/proposals", json={"hypothesis": "Yes: every total is gross"})
    cited = await w.call("POST", f"{path}/evidence", json={"kind": "document", "ref_text": "Order policy, section 2"})
    await w.call("POST", f"{path}/evidence", json={"kind": "note", "ref_text": "Asked in the workshop"})
    (item,) = _items(await w.overview(), "blocking_decision")
    assert (item["state"], item["proposed_answer"], item["evidence_count"]) == (
        "answer proposed", "Yes: every total is gross", 2)
    # Withdrawn evidence is not counted.
    withdrawn = cited["evidence"][0]["evidence_id"]
    await w.call("POST", f"{path}/evidence/{withdrawn}/withdraw")
    accepts = next(e["event_id"] for e in proposed["events"] if e["kind"] == "proposed")
    await w.call("POST", f"{path}/decide", json={"accepts": accepts})
    seen = await w.overview()
    await _agrees(w, seen)
    (item,) = _items(seen, "blocking_decision")
    assert (item["state"], item["evidence_count"], item["reason"]) == (
        "awaiting sign-off", 1, "It awaits sign-off by someone who did not shape it.")
    assert seen["decisions"] == {"open": 2, "settled": 0} and seen["exports"] == {"final": 0, "draft": 2}
    row = next(r for r in seen["models"] if r["model_id"] == target)
    assert row["export_reason"] == "open decisions 1", "approved, so the open decision is all that holds it back"

    await w.call("POST", f"{path}/sign-off", "approver", json={})
    seen = await w.overview()
    await _agrees(w, seen)
    assert _items(seen, "blocking_decision") == [] and seen["decisions"] == {"open": 1, "settled": 1}
    assert seen["exports"] == {"final": 1, "draft": 1}
    row = next(r for r in seen["models"] if r["model_id"] == target)
    assert row["export_reason"] == "approved at version 1, no blocking decision open"


@pytest.mark.parametrize(("step", "written"), [
    ("decision_step", (DecideStep(open=0, settled=0), [])),
    ("mapping_step", (MapStep(documents=1, total=3, mapped=3, explicitly_unmapped=0, pending=0, silent=0, in_drift=0),
                      ApproveStep(approved=0, lapsed=0, draft=1), [])),
])
async def test_negative_control_a_count_written_in_disagrees(world: World, monkeypatch: pytest.MonkeyPatch, step: str,
                                                             written: Any) -> None:
    source, target = await world.imported(SOURCE, "Shop"), await world.imported(TARGET, "Warehouse")
    await _mapped(world, source, target, approve=False)
    await world.call("POST", f"/workspaces/{world.ws}/decisions", json={"question": QUESTION, "blocking": True})
    await _agrees(world, await world.overview())

    async def fixed(*_: object) -> Any:
        return written

    monkeypatch.setattr(workspace_overview, step, fixed)
    with pytest.raises(AssertionError):
        await _agrees(world, await world.overview())


async def test_an_import_that_did_not_reconcile_and_a_model_from_no_file_are_told_apart(session: AsyncSession,
                                                                                              world: World) -> None:
    session.add(DataModel(workspace_id=uuid.UUID(world.ws), title="Drawn", target_dialect="postgres"))
    await session.commit()
    await world.imported(TARGET, "Warehouse")
    await world.imported(TARGET + "\nCREATE TABLE copy_of AS SELECT * FROM orders;", "Partial")
    seen = await world.overview()
    assert seen["imports"] == {"imported": 2, "reconciled": 1, "not_imported": 1}
    assert {r["title"]: r["import_status"] for r in seen["models"]} == {
        "Warehouse": "reconciled", "Partial": "unreconciled", "Drawn": None}


# ---------------------------------------------------------------------------
# Drift
# ---------------------------------------------------------------------------
async def test_drift_is_counted_by_class_with_the_version_it_was_found_at(world: World) -> None:
    w = world
    target = await w.imported(TARGET, "Warehouse")
    counts = await w.compared(target, DEPLOYED)
    assert counts["breaking"] and counts["non_breaking"], "precondition: the two schemas differ in more than one way"
    (item,) = _items(await w.overview(), "drift")
    assert (item["title"], item["subject_id"], item["drift"]) == ("Warehouse", target, counts)
    assert item["reason"].startswith(f"{sum(counts.values())} differences from a deployed schema")
    assert "when version 1 was compared." in item["reason"]

    await w.widened(target, "note")
    (item,) = _items(await w.overview(), "drift")
    assert "when version 1 was compared; it is now at version 2." in item["reason"]


async def _comparisons(session: AsyncSession) -> list[AuditEvent]:
    return list((await session.execute(select(AuditEvent).where(
        AuditEvent.action == "ARTIFACT_GENERATED"))).scalars())


async def test_a_later_clean_comparison_clears_the_drift(session: AsyncSession, world: World) -> None:
    target = await world.imported(TARGET, "Warehouse")
    await world.compared(target, DEPLOYED)
    (first,) = await _comparisons(session)
    assert set((await world.compared(target, TARGET)).values()) == {0}
    (second,) = [e for e in await _comparisons(session) if e.audit_id != first.audit_id]
    now, hour = datetime.datetime.now(datetime.UTC), datetime.timedelta(hours=1)

    # Set apart by hand: SQLite's clock has whole seconds, and both fell in one.
    first.occurred_at, second.occurred_at = now - hour, now
    await session.commit()
    assert _items(await world.overview(), "drift") == []

    # Negative control: were the clean one the older, the drift would stand.
    first.occurred_at, second.occurred_at = now, now - hour
    await session.commit()
    assert len(_items(await world.overview(), "drift")) == 1


# ---------------------------------------------------------------------------
# The ledger's week
# ---------------------------------------------------------------------------
def _row(ws: uuid.UUID | None, event: str, age: datetime.timedelta) -> EgressAudit:
    return EgressAudit(attempt_id=uuid.uuid4(), event=event, task="t", provider="p", egress_class="cloud",
                       workspace_id=ws, prompt_sha256="0" * 64, prompt_chars=1,
                       occurred_at=datetime.datetime.now(datetime.UTC) - age)


async def test_the_ledgers_week_counts_attempts_here_and_those_of_nobody(session: AsyncSession, world: World) -> None:
    here, elsewhere, day = uuid.UUID(world.ws), uuid.uuid4(), datetime.timedelta(days=1)
    session.add_all([
        _row(here, "ATTEMPT", day), _row(here, "SUCCESS", day), _row(here, "ATTEMPT", 6 * day),
        _row(here, "FAILURE", 6 * day), _row(None, "ATTEMPT", day),
        # Not counted: too old, and another workspace's.
        _row(here, "ATTEMPT", 8 * day), _row(None, "ATTEMPT", 8 * day), _row(elsewhere, "ATTEMPT", day)])
    await session.commit()
    assert (await world.overview())["egress"] == {"days": 7, "requests": 2, "unattributed": 1}


# ---------------------------------------------------------------------------
# AI assistance
# ---------------------------------------------------------------------------
def _gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str = "not-a-real-key", **settings: Any) -> LLMGateway:
    monkeypatch.setenv("FIRST_KEY", key)
    monkeypatch.setattr(llm_gateway, "transport_disabled", lambda: False)
    router = tmp_path / "router.yaml"
    providers = {name: {"label": name, "type": "anthropic", "default_model": "m", "egress": "cloud", "region": region,
                        "api_key_env": f"{name.upper()}_KEY"}
                 for name, region in (("first", "us"), ("second", "eu"), ("third", "apac"))}
    router.write_text(yaml.safe_dump({
        "settings": {"num_retries": 0},
        "providers": {**providers, "local": {"label": "local", "type": "ollama", "default_model": "m", "egress": "local"}},
        "egress_policy": {"cloud": ["cloud", "local"], "local": ["local"]},
        "task_routing": {"unstructured_doc_parsing": {"primary": "first", "fallback": ["local"],
                                                      "max_egress_class": "cloud"}},
    }), encoding="utf-8")
    return LLMGateway(Settings(model_router_config_path=str(router), **settings))  # type: ignore[call-arg]


@pytest.mark.parametrize(("key", "settings", "expected"), [
    ("k", {"allow_provider_calls": True},
     {"on": True, "reason": None, "local_only": False, "regions": ["eu", "us"]}),
    ("k", {"allow_provider_calls": True, "fallthrough_regions": "apac"},
     {"on": True, "reason": None, "local_only": False, "regions": ["apac", "us"]}),
    ("k", {"allow_provider_calls": False},
     {"on": False, "reason": "Calls to AI providers are turned off on this appliance.", "local_only": False,
      "regions": ["eu", "us"]}),
    (" ", {"allow_provider_calls": True},
     {"on": False, "reason": "No AI provider is configured on this appliance.", "local_only": False,
      "regions": ["eu", "us"]}),
    ("k", {"allow_provider_calls": False, "airgapped": True},
     {"on": True, "reason": None, "local_only": True, "regions": []}),
])
async def test_ai_assistance_is_what_the_gateways_own_rules_allow(session: AsyncSession, world: World, tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch, key: str,
                                                                  settings: dict[str, Any],
                                                                  expected: dict[str, Any]) -> None:
    gateway = _gateway(tmp_path, monkeypatch, key, **settings)
    async with real_client(session, {get_llm_gateway: lambda: gateway}) as client:
        seen = await World(client, world.people, world.ws).overview()
    assert seen["ai"] == expected


# ---------------------------------------------------------------------------
# Example data, and who may read it
# ---------------------------------------------------------------------------
def test_the_example_schemas_are_the_evidence_packs() -> None:
    held = {f.name for f in SCHEMAS.glob("*.sql")}
    # The pack compares against one of the others and refuses the last; neither is kept as a model.
    assert held == {"example_core_cu_deployed.sql", "example_legacy_cu_unreadable.sql"} | workspace_overview.EXAMPLE_FILES


async def test_a_workspace_with_the_packs_example_says_so_and_another_does_not(world: World) -> None:
    await world.imported(TARGET, "Warehouse")
    assert (await world.overview())["example_data"] is False
    await world.imported((SCHEMAS / "example_core_cu.sql").read_text(encoding="utf-8"), "Example Core CU (invented)",
                         "tsql", "example_core_cu.sql")
    assert (await world.overview())["example_data"] is True


async def test_only_a_member_reads_it_and_only_their_own_workspace(world: World) -> None:
    await world.imported(TARGET, "Warehouse")
    path = f"{_V1}/workspaces/{world.ws}/overview"
    outside = await world.client.get(path, headers=bearer(world.people["outsider"]))
    nobody = await world.client.get(path)
    assert outside.status_code == 403 and nobody.status_code in (401, 403)
    assert "Warehouse" not in outside.text + nobody.text
