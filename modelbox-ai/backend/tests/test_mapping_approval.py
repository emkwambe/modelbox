"""Approving a mapping document, under separation of duties, over HTTP with real credentials.

A complete document is approved by an APPROVER who did not shape it: nobody
who created it or made a content decision on it (accepted, edited, authored,
declared unmapped, changed or removed an entry) may, an OWNER included, unless
nobody else is eligible and the single-operator exception is asked for. The
approval covers the document's version and a fingerprint of each model's
schema content (tables, columns, types, keys and constraints), and lapses
when any of the three moves; the export says which, and the mapping says what
changed, when and by whom, as far as the records do. A model's retitle alone
does not lapse it.

Negative controls, each seen to fail the assertion it guards:

* the separation check replaced: the document's own creator approves it;
* the completeness check replaced: an incomplete document is approved;
* model version numbers compared instead of schema fingerprints: a retitle
  of the source model lapses the approval;
* the single-operator line dropped: a single-operator approval reads as an
  independent one;
* the row lock removed (PostgreSQL): two concurrent approvals both land.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import AuditEvent, MappingDecision, MappingDocument
from app.schemas.data_model import SynthesizedModel
from app.services import mapping as rules
from app.services import mapping_lapse, separation
from app.services import mapping_store as store
from app.services.export_label import DUTIES_NOTE
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests._test_db import DATABASE_ENV

_V1 = "/api/v1"
TARGET_DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2));"
SOURCE_DDL = b"CREATE TABLE src_orders (order_id INT PRIMARY KEY, amount NUMERIC(10,2));"


def _pick(entity: str, column: str) -> dict[str, str]:
    return {"entity": entity, "column": column}


#: Every target column of ``orders``, accounted for.
PLAN: list[dict[str, Any]] = [
    {"target": _pick("orders", "order_id"), "kind": "mapped", "sources": [_pick("src_orders", "order_id")]},
    {"target": _pick("orders", "total"), "kind": "mapped", "sources": [_pick("src_orders", "amount")]},
]


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    author = await make_user(session, "author@example.com")
    editor = await make_user(session, "editor@example.com")
    rejecter = await make_user(session, "rejecter@example.com")
    approver = await make_user(session, "approver@example.com")
    admin = await make_user(session, "admin@example.com")
    member = await make_user(session, "member@example.com")
    solo = await make_user(session, "solo@example.com")
    ws = await make_workspace(session, "W", {author: "OWNER", editor: "APPROVER", rejecter: "APPROVER",
                                             approver: "APPROVER", admin: "ADMIN", member: "MEMBER"})
    alone = await make_workspace(session, "Alone", {solo: "OWNER"})
    await session.commit()
    return {"author": author, "editor": editor, "rejecter": rejecter, "approver": approver, "admin": admin,
            "member": member, "solo": solo, "ws": ws, "alone": alone}


async def _ok(response: Any, *codes: int) -> Any:
    assert response.status_code in codes, f"{response.request.url}: {response.status_code} {response.text[:500]}"
    return response.json() if response.content else None


async def _import(c: AsyncClient, w: dict[str, Any], who: str, workspace: str, raw: bytes) -> str:
    body = await _ok(await c.post(
        f"{_V1}/import/ddl", params={"workspace_id": str(w[workspace].workspace_id)},
        files={"file": ("model.sql", raw, "application/sql")}, data={"dialect": "postgres"},
        headers=bearer(w[who])), 201)
    return str(body["model_id"])


async def _complete(c: AsyncClient, w: dict[str, Any], who: str = "author", workspace: str = "ws",
                    title: str = "Orders") -> dict[str, str]:
    """A document ``who`` created and completed: every target column mapped."""
    source = await _import(c, w, who, workspace, SOURCE_DDL)
    target = await _import(c, w, who, workspace, TARGET_DDL)
    created = await _ok(await c.post(f"{_V1}/model/{target}/mappings", headers=bearer(w[who]), json={
        "source_model_id": source, "title": title, "source_system": "Shop", "target_system": "EDW"}), 201)
    document = created["document"]["document_id"]
    report: dict[str, Any] = {}
    for entry in PLAN:
        report = await _ok(await c.post(f"{_V1}/mappings/{document}/entries", headers=bearer(w[who]),
                                        json=entry), 201)
    assert report["completeness"]["complete"], "precondition: the document is complete"
    return {"document": document, "source": source, "target": target}


async def _approve(c: AsyncClient, w: dict[str, Any], who: str, document: str, **body: Any) -> Any:
    return await c.post(f"{_V1}/mappings/{document}/approve", headers=bearer(w[who]), json=body or None)


async def _export(c: AsyncClient, w: dict[str, Any], document: str, fmt: str = "json",
                  who: str = "member") -> dict[str, Any]:
    return await _ok(await c.get(f"{_V1}/mappings/{document}/export", params={"format": fmt},
                                 headers=bearer(w[who])), 200)


async def _count(session: AsyncSession, sql: str, **params: Any) -> int:
    return int((await session.execute(text(sql), params)).scalar_one())


def _id(session: AsyncSession, value: str) -> str:
    """A UUID as the database stores it: SQLite keeps it as 32 hex digits."""
    return uuid.UUID(value).hex if session.bind.dialect.name == "sqlite" else value


async def _approvals(session: AsyncSession, document: str) -> int:
    return await _count(session, "SELECT count(*) FROM mapping_decisions WHERE document_id = :d "
                                  "AND decision = 'document_approved'", d=_id(session, document))


async def _document_version(session: AsyncSession, document: str) -> int:
    return await _count(session, "SELECT version FROM mapping_documents WHERE document_id = :d",
                        d=_id(session, document))


async def _model_version(session: AsyncSession, model: str) -> int:
    return await _count(session, "SELECT version_number FROM data_models WHERE model_id = :m",
                        m=_id(session, model))


# ---------------------------------------------------------------------------
# An approver who did not shape it
# ---------------------------------------------------------------------------
async def test_an_approver_who_did_not_shape_it_approves_and_the_export_reads_final(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        before = await _export(c, w, ids["document"])
        assert before["approval"]["label"] == "draft: mapping document not approved at version 3"
        version = await _document_version(session, ids["document"])
        report = await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        after = await _export(c, w, ids["document"])
        markdown = await _export(c, w, ids["document"], "markdown")
    document = report["document"]
    assert (document["status"], document["approved_by_email"], document["single_operator_exception"],
            document["approval_lapsed"]) == ("approved", "approver@example.com", False, [])
    # Approval records the versions it covers and does not move the document's own.
    assert await _document_version(session, ids["document"]) == version
    rows = (await session.execute(text(
        "SELECT decided_by_email, evidence FROM mapping_decisions WHERE decision = 'document_approved'"))).all()
    assert len(rows) == 1 and rows[0][0] == "approver@example.com"
    evidence = rows[0][1] if isinstance(rows[0][1], dict) else json.loads(rows[0][1])
    covers = evidence["covers"]
    assert covers["document"] == version and covers["source"] != covers["target"]
    assert all(len(covers[k]) == 64 and int(covers[k], 16) >= 0 for k in ("source", "target")), "schema digests"
    assert (evidence["sequence"], evidence["model_versions"]) == (1, {"source": 1, "target": 1})
    assert evidence["single_operator_exception"] is False
    audit = (await session.execute(text(
        "SELECT detail FROM audit_event WHERE action = 'MAPPING_DECIDED'"))).scalars().all()
    details = [d if isinstance(d, dict) else json.loads(d) for d in audit]
    assert details[-1]["decision"] == "document_approved"
    assert (after["approval"]["label"], after["approval"]["lines"]) == ("final", ["Approval: final", DUTIES_NOTE])
    assert json.loads(after["content"])["document"]["status"] == "approved"
    assert "Approval: final" in markdown["content"]


async def test_whoever_shaped_it_is_refused_an_owner_included(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        report = await _ok(await c.get(f"{_V1}/mappings/{ids['document']}", headers=bearer(w["author"])), 200)
        key = next(r["entry"]["mapping_key"] for r in report["rows"] if r["target"]["column"] == "total")
        await _ok(await c.put(f"{_V1}/mappings/{ids['document']}/entries/{key}", headers=bearer(w["editor"]),
                              json={"kind": "mapped", "sources": [_pick("src_orders", "amount")],
                                    "fields": {"transformation_type": "TRANSFORMATION", "logic": "amount"}}), 200)
        creator = await _approve(c, w, "author", ids["document"])
        editor = await _approve(c, w, "editor", ids["document"])
        # Three eligible approvers remain (rejecter, approver, admin), so the
        # exception is not open to the creator.
        exception = await _approve(c, w, "author", ids["document"], single_operator_exception=True)
        # The role ladder is not separation of duties, and below APPROVER is refused by role.
        member = await _approve(c, w, "member", ids["document"])
    assert creator.status_code == 403
    assert "you cannot approve a mapping document you shaped (created the document; made a content " \
           "decision (authored)): 3 other eligible approvers can" in creator.text
    assert editor.status_code == 403 and "made a content decision (changed)" in editor.text
    assert exception.status_code == 409 and "3 other eligible approvers can approve this" in exception.text
    assert member.status_code == 403
    assert await _approvals(session, ids["document"]) == 0


async def test_negative_control_without_the_separation_check_the_creator_approves(session, world,
                                                                                   monkeypatch) -> None:
    async def allow(*args: Any, **kwargs: Any) -> separation.Settlement:
        return separation.Settlement(exception=False)

    monkeypatch.setattr(separation, "check_mapping_approval", allow)
    async with real_client(session) as c:
        ids = await _complete(c, world)
        await _ok(await _approve(c, world, "author", ids["document"]), 200)
    assert await _approvals(session, ids["document"]) == 1


async def test_rejecting_a_proposal_shapes_nothing(session, world) -> None:
    w = world
    async with real_client(session) as c:
        source = await _import(c, w, "author", "ws", SOURCE_DDL)
        target = await _import(c, w, "author", "ws", TARGET_DDL)
        created = await _ok(await c.post(f"{_V1}/model/{target}/mappings", headers=bearer(w["author"]), json={
            "source_model_id": source, "title": "Orders"}), 201)
        document = created["document"]["document_id"]
        proposed = await _ok(await c.post(f"{_V1}/mappings/{document}/proposals", headers=bearer(w["author"])), 200)
        pending = [p["proposal_id"] for r in proposed["rows"] for p in r["proposals"]]
        assert pending, "precondition: the proposer offered something to reject"
        for proposal in pending:
            await _ok(await c.post(f"{_V1}/mappings/{document}/proposals/{proposal}/reject",
                                   headers=bearer(w["rejecter"])), 200)
        for entry in PLAN:
            await _ok(await c.post(f"{_V1}/mappings/{document}/entries", headers=bearer(w["author"]), json=entry),
                      201)
        approved = await _ok(await _approve(c, w, "rejecter", document), 200)
    assert approved["document"]["approved_by_email"] == "rejecter@example.com"


async def test_an_api_key_cannot_approve_and_the_same_person_signed_in_can(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        minted = await _ok(await c.post(f"{_V1}/auth/api-keys", headers=bearer(w["admin"]), json={
            "name": "automation", "workspace_id": str(w["ws"].workspace_id), "role_cap": "ADMIN"}), 201)
        keyed = await c.post(f"{_V1}/mappings/{ids['document']}/approve", headers={"X-API-Key": minted["api_key"]})
        assert keyed.status_code == 403
        assert await _approvals(session, ids["document"]) == 0
        await _ok(await _approve(c, w, "admin", ids["document"]), 200)
    assert await _approvals(session, ids["document"]) == 1


# ---------------------------------------------------------------------------
# What the document's state allows
# ---------------------------------------------------------------------------
async def _incomplete(c: AsyncClient, w: dict[str, Any]) -> str:
    """A document with one target column (``total``) silent."""
    source = await _import(c, w, "author", "ws", SOURCE_DDL)
    target = await _import(c, w, "author", "ws", TARGET_DDL)
    created = await _ok(await c.post(f"{_V1}/model/{target}/mappings", headers=bearer(w["author"]), json={
        "source_model_id": source, "title": "Orders"}), 201)
    document = created["document"]["document_id"]
    await _ok(await c.post(f"{_V1}/mappings/{document}/entries", headers=bearer(w["author"]), json=PLAN[0]), 201)
    return str(document)


async def test_an_incomplete_document_is_refused(session, world) -> None:
    async with real_client(session) as c:
        document = await _incomplete(c, world)
        refused = await _approve(c, world, "approver", document)
    assert refused.status_code == 409
    assert "not complete (0 pending, 1 silent, 0 in drift)" in refused.text
    assert await _approvals(session, document) == 0


async def test_negative_control_without_the_completeness_check_it_is_approved(session, world,
                                                                               monkeypatch) -> None:
    monkeypatch.setattr(rules.Report, "complete", property(lambda self: True))
    async with real_client(session) as c:
        document = await _incomplete(c, world)
        await _ok(await _approve(c, world, "approver", document), 200)
    assert await _approvals(session, document) == 1


async def test_a_second_approval_of_the_same_state_is_refused(session, world) -> None:
    async with real_client(session) as c:
        ids = await _complete(c, world)
        await _ok(await _approve(c, world, "approver", ids["document"]), 200)
        again = await _approve(c, world, "rejecter", ids["document"])
    assert again.status_code == 409 and "already approved at version 3 by approver@example.com" in again.text
    assert await _approvals(session, ids["document"]) == 1


async def test_an_open_blocking_decision_on_the_target_keeps_it_draft(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        await _ok(await c.post(f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions", headers=bearer(w["author"]),
                               json={"question": "What is an order?", "blocking": True,
                                     "elements": [{"model_id": ids["target"]}]}), 201)
        exported = await _export(c, w, ids["document"])
    assert exported["approval"]["label"] == "draft: open decisions 1"
    assert "Open blocking decision: What is an order? (open)" in exported["approval"]["lines"]


# ---------------------------------------------------------------------------
# An approval lapses when the document or either model moves
# ---------------------------------------------------------------------------
async def test_a_content_change_lapses_the_approval_and_a_new_approval_restores_it(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        version = await _document_version(session, ids["document"])
        report = await _ok(await c.get(f"{_V1}/mappings/{ids['document']}", headers=bearer(w["author"])), 200)
        key = next(r["entry"]["mapping_key"] for r in report["rows"] if r["target"]["column"] == "total")
        changed = await _ok(await c.put(
            f"{_V1}/mappings/{ids['document']}/entries/{key}", headers=bearer(w["author"]),
            json={"kind": "mapped", "sources": [_pick("src_orders", "amount")],
                  "fields": {"transformation_type": "TRANSFORMATION", "logic": "amount"}}), 200)
        lapsed = await _export(c, w, ids["document"])
        restored = await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        final = await _export(c, w, ids["document"])
    moved = f"document moved from version {version} to {version + 1}"
    assert (changed["document"]["status"], changed["document"]["approval_lapsed"]) == ("draft", [moved])
    assert changed["document"]["approved_by_email"] is None
    assert lapsed["approval"]["label"] == f"draft: mapping document approval lapsed ({moved})"
    assert lapsed["approval"]["lapsed"] == [moved]
    assert restored["document"]["status"] == "approved"
    assert final["approval"]["label"] == "final"


async def test_a_column_change_in_the_source_model_lapses_the_approval(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        model = await _ok(await c.get(f"{_V1}/model/{ids['source']}", headers=bearer(w["author"])), 200)
        entities = model["entities"]
        entities[0]["columns"].append({"name": "currency", "data_type": "CHAR(3)", "is_nullable": True})
        await _ok(await c.put(f"{_V1}/model/{ids['source']}/graph", headers=bearer(w["author"]),
                              json={"entities": entities, "relationships": model["relationships"]}), 200)
        exported = await _export(c, w, ids["document"])
    assert exported["approval"]["label"] == "draft: mapping document approval lapsed (source model schema changed)"
    assert exported["approval"]["lapsed"] == ["source model schema changed"]
    document = json.loads(exported["content"])["document"]
    assert (document["status"], document["approved_by"]) == ("draft", None)


async def _source_retitled(session: AsyncSession, w: dict[str, Any]) -> tuple[dict[str, Any], int, int]:
    """Approve, retitle the source model, export. Returns the export and the
    source model's version before and after."""
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        before = await _model_version(session, ids["source"])
        await _ok(await c.patch(f"{_V1}/model/{ids['source']}", headers=bearer(w["author"]),
                                json={"title": "Source orders, renamed"}), 200)
        after = await _model_version(session, ids["source"])
        return await _export(c, w, ids["document"]), before, after


async def test_a_retitle_of_the_source_model_does_not_lapse_the_approval(session, world) -> None:
    exported, before, after = await _source_retitled(session, world)
    assert after == before + 1, "the retitle is a new model version: model approval lapses, as decided"
    assert exported["approval"]["label"] == "final"
    assert exported["approval"]["lapsed"] == []


async def test_negative_control_comparing_version_numbers_a_retitle_lapses_it(session, world,
                                                                             monkeypatch) -> None:
    def version_number(row: Any, model: Any) -> str | None:
        return None if row is None else str(row.version_number)

    monkeypatch.setattr(store, "model_state", version_number)
    exported, _, _ = await _source_retitled(session, world)
    assert exported["approval"]["label"] == "draft: mapping document approval lapsed (source model schema changed)"


def test_the_fingerprint_reads_schema_content_only() -> None:
    """A schema digest moves with a type, key or constraint, and not with a
    description or the order the columns were saved in."""
    def model(columns: list[dict[str, Any]]) -> SynthesizedModel:
        return SynthesizedModel.model_validate({"paradigm": "3NF", "entities": [
            {"entity_name": "t", "columns": columns}], "relationships": []})

    a = {"name": "a", "data_type": "INT", "is_primary_key": True}
    b = {"name": "b", "data_type": "TEXT"}
    base = store.schema_fingerprint(model([a, b]))
    assert store.schema_fingerprint(model([b, a])) == base
    assert store.schema_fingerprint(model([a, {**b, "description": "words"}])) == base
    assert store.schema_fingerprint(model([a, {**b, "data_type": "VARCHAR(10)"}])) != base
    assert store.schema_fingerprint(model([a, {**b, "is_unique": True}])) != base
    assert store.schema_fingerprint(model([a, {**b, "check_expression": "b <> ''"}])) != base


# ---------------------------------------------------------------------------
# What lapsed it, and when
# ---------------------------------------------------------------------------
async def _retype(c: AsyncClient, w: dict[str, Any], who: str, model: str, entity: str, column: str,
                  data_type: str) -> str:
    """Save ``model`` with one column's type changed. Returns the type it had."""
    graph = await _ok(await c.get(f"{_V1}/model/{model}", headers=bearer(w[who])), 200)
    found = next(col for e in graph["entities"] if e["entity_name"] == entity
                 for col in e["columns"] if col["name"] == column)
    was, found["data_type"] = found["data_type"], data_type
    await _ok(await c.put(f"{_V1}/model/{model}/graph", headers=bearer(w[who]),
                          json={"entities": graph["entities"], "relationships": graph["relationships"]}), 200)
    return str(was)


async def _lapse(c: AsyncClient, w: dict[str, Any], document: str) -> dict[str, Any] | None:
    report = await _ok(await c.get(f"{_V1}/mappings/{document}", headers=bearer(w["member"])), 200)
    assert (report["lapse"] is None) == (not report["document"]["approval_lapsed"])
    return report["lapse"]


async def _saves(session: AsyncSession, model: str) -> list[AuditEvent]:
    """The audit events of ``model``'s saves, in the order of the versions they
    made. Not by time: SQLite keeps whole seconds, so saves can share one."""
    events = (await session.execute(select(AuditEvent).where(
        AuditEvent.action == "MODEL_UPDATED", AuditEvent.resource_id == model))).scalars()
    return sorted(events, key=lambda e: e.detail["version"])


def _same_moment(stated: str, event: AuditEvent) -> bool:
    return datetime.datetime.fromisoformat(stated).replace(tzinfo=None) == event.occurred_at.replace(tzinfo=None)


async def test_a_lapse_names_the_column_what_changed_and_the_save_that_did_it(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        assert await _lapse(c, w, ids["document"]) is None, "never approved is not a lapse"
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        assert await _lapse(c, w, ids["document"]) is None
        was = await _retype(c, w, "editor", ids["source"], "src_orders", "amount", "INT")
        # A retitle and another save after it: neither is what returned it to draft.
        await _ok(await c.patch(f"{_V1}/model/{ids['source']}", headers=bearer(w["admin"]),
                                json={"title": "Renamed"}), 200)
        await _retype(c, w, "admin", ids["source"], "src_orders", "amount", "BIGINT")
        lapse = await _lapse(c, w, ids["document"])
    saves = await _saves(session, ids["source"])
    assert len(saves) == 3, "precondition: three saves, and the first is the one to name"
    assert lapse is not None
    assert lapse["changes"] == [{
        "side": "source", "element": "src_orders.amount", "what": f"changed type ({was} to BIGINT)",
        "model_id": ids["source"], "entity": "src_orders", "column": "amount"}]
    assert (lapse["approved_by_email"], lapse["unexplained"]) == ("approver@example.com", [])
    # Two people, so that the name tells the saves apart where their times cannot.
    assert [e.actor_email for e in saves] == ["editor@example.com", "admin@example.com", "admin@example.com"]
    assert _same_moment(lapse["returned_to_draft_at"], saves[0])
    assert lapse["returned_to_draft_by"] == "editor@example.com"


async def test_a_change_undone_restores_the_approval_and_the_next_one_is_dated_from_there(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        was = await _retype(c, w, "editor", ids["target"], "orders", "total", "INT")
        await _retype(c, w, "editor", ids["target"], "orders", "total", was)
        assert await _lapse(c, w, ids["document"]) is None
        await _retype(c, w, "admin", ids["target"], "orders", "total", "BIGINT")
        lapse = await _lapse(c, w, ids["document"])
    assert lapse is not None and lapse["changes"][0]["element"] == "orders.total"
    assert _same_moment(lapse["returned_to_draft_at"], (await _saves(session, ids["target"]))[2])
    assert lapse["returned_to_draft_by"] == "admin@example.com"


async def test_a_change_to_the_mapping_itself_names_its_column_and_its_decision(session, world) -> None:
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        report = await _ok(await c.get(f"{_V1}/mappings/{ids['document']}", headers=bearer(w["author"])), 200)
        key = next(r["entry"]["mapping_key"] for r in report["rows"] if r["target"]["column"] == "total")
        await _ok(await c.delete(f"{_V1}/mappings/{ids['document']}/entries/{key}", headers=bearer(w["editor"])), 200)
        lapse = await _lapse(c, w, ids["document"])
    assert lapse is not None
    assert lapse["changes"] == [{"side": "document", "element": "orders.total", "what": "lost its mapping",
                                 "model_id": None, "entity": "orders", "column": "total"}]
    assert lapse["returned_to_draft_at"] is not None and lapse["returned_to_draft_by"] == "editor@example.com"


async def test_what_the_records_do_not_say_is_not_said(session, world) -> None:
    """A save whose event carries no schema digest leaves the date unknown, and
    an approval that kept no schema content leaves the change unnamed: both are
    what an earlier release wrote. Each is dated or named with the record."""
    w = world
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        await _retype(c, w, "editor", ids["source"], "src_orders", "amount", "INT")
        assert (await _lapse(c, w, ids["document"]) or {})["returned_to_draft_at"], "precondition: dated"

        save = (await _saves(session, ids["source"]))[0]
        save.detail = {k: v for k, v in (save.detail or {}).items() if k != "schema"}
        await session.commit()
        undated = await _lapse(c, w, ids["document"])

        approval = (await session.execute(select(MappingDecision).where(
            MappingDecision.decision == "document_approved"))).scalar_one()
        approval.evidence = {k: v for k, v in approval.evidence.items() if k != "schemas"}
        await session.commit()
        unnamed = await _lapse(c, w, ids["document"])
    assert undated is not None and unnamed is not None
    assert (undated["returned_to_draft_at"], undated["returned_to_draft_by"]) == (None, None)
    assert undated["changes"][0]["element"] == "src_orders.amount"
    # It names the model, and says why it cannot name the column.
    why = ("source model schema changed. Which column is not known: this approval was given on v1.14.2 or earlier, "
           "which kept a fingerprint of each model and not its content")
    assert (unnamed["changes"], unnamed["unexplained"]) == ([], [why])


def test_every_part_of_a_schema_an_approval_covers_has_words_for_its_change() -> None:
    """A field added to the fingerprint and not to the words would lapse an
    approval and then name nothing."""
    assert {"name", *mapping_lapse._COLUMN_WORDS} == set(store._COLUMN_FIELDS)
    assert {"entity_name", *mapping_lapse._ENTITY_WORDS} == set(store._ENTITY_FIELDS)

    column = {name: None for name in store._COLUMN_FIELDS} | {"name": "a"}
    entity = {name: None for name in store._ENTITY_FIELDS} | {"entity_name": "t"}
    then = {"entities": [{**entity, "columns": [column]}], "relationships": []}
    assert mapping_lapse.schema_changes("source", then, then) == []
    for name in mapping_lapse._COLUMN_WORDS:
        now = {"entities": [{**entity, "columns": [{**column, name: "x"}]}], "relationships": []}
        (change,) = mapping_lapse.schema_changes("source", then, now)
        assert (change.element, change.what.startswith("changed ")) == ("t.a", True), name
    for name in mapping_lapse._ENTITY_WORDS:
        now = {"entities": [{**entity, name: "x", "columns": [column]}], "relationships": []}
        (change,) = mapping_lapse.schema_changes("source", then, now)
        assert (change.element, change.column) == ("t", None), name


def test_columns_tables_and_relationships_added_and_removed_are_named() -> None:
    def content(tables: dict[str, list[str]], links: list[tuple[str, str, str]]) -> dict[str, Any]:
        return {"entities": [{"entity_name": t, "columns": [{"name": c} for c in cols]} for t, cols in tables.items()],
                "relationships": [{"from_ref": a, "to_ref": b, "cardinality": n} for a, b, n in links]}

    then = content({"a": ["x", "y"], "gone": ["z"]}, [("a", "gone", "1:N"), ("a", "a", "1:N")])
    now = content({"a": ["x", "w"], "came": ["z"]}, [("a", "came", "1:N"), ("a", "a", "1:1")])
    assert [(c.element, c.what) for c in mapping_lapse.schema_changes("target", then, now)] == [
        ("a.w", "was added"), ("a.y", "was removed"), ("came", "was added"), ("gone", "was removed"),
        ("the relationship from a to a", "changed"), ("the relationship from a to came", "was added"),
        ("the relationship from a to gone", "was removed")]


# ---------------------------------------------------------------------------
# The single-operator path
# ---------------------------------------------------------------------------
SINGLE = "Settled by single-operator exception, not an independent sign-off: approval of mapping document Orders"


async def _single_operator(session: AsyncSession, w: dict[str, Any]) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """The only member creates, completes and approves a document. Returns the
    refusal without the exception, the approval with it, and the export."""
    async with real_client(session) as c:
        ids = await _complete(c, w, "solo", "alone")
        refused = await _approve(c, w, "solo", ids["document"])
        granted = await _ok(await _approve(c, w, "solo", ids["document"], single_operator_exception=True), 200)
        exported = await _export(c, w, ids["document"], who="solo")
        return refused, granted, exported


async def test_the_only_approver_approves_under_a_recorded_exception_and_the_export_says_so(session, world) -> None:
    refused, granted, exported = await _single_operator(session, world)
    assert refused.status_code == 403 and "0 other eligible approvers can" in refused.text
    assert granted["document"]["single_operator_exception"] is True
    rows = (await session.execute(text(
        "SELECT subject_kind, approval_ref, eligible_count FROM separation_exceptions"))).all()
    approval_id = (await session.execute(text(
        "SELECT decision_id FROM mapping_decisions WHERE decision = 'document_approved'"))).scalar_one()
    assert [(r[0], str(r[1]), r[2]) for r in rows] == [("mapping_document", str(approval_id), 0)]
    assert await _count(session, "SELECT count(*) FROM audit_event "
                                 "WHERE action = 'SEPARATION_EXCEPTION_RECORDED'") == 1
    approval = exported["approval"]
    assert approval["label"] == "final (single-operator exceptions: 1)"
    assert SINGLE in approval["lines"]
    assert approval["single_operator_decisions"][0]["settled_by"] == "single_operator_exception"


async def test_negative_control_without_the_single_operator_line_it_reads_independent(session, world,
                                                                                      monkeypatch) -> None:
    monkeypatch.setattr(store.Standing, "single_operator", property(lambda self: False))
    _, _, exported = await _single_operator(session, world)
    assert exported["approval"]["label"] == "final"
    assert SINGLE not in exported["approval"]["lines"]


# ---------------------------------------------------------------------------
# Concurrency (PostgreSQL: SQLite has no row locks)
# ---------------------------------------------------------------------------
_POSTGRES = pytest.mark.skipif(not os.environ.get(DATABASE_ENV),
                               reason="row locks need PostgreSQL; the CI job 'Backend Pytest (Postgres)' runs this")


async def _approve_in(s: AsyncSession, document_id: uuid.UUID, who: Any) -> None:
    document = await s.get(MappingDocument, document_id)
    assert document is not None
    document = await store.lock(s, document)
    await store.approve(s, await store.load(s, document), store.Actor(who.user_id, who.email))


async def _race(session: AsyncSession, w: dict[str, Any]) -> tuple[BaseException | None, int]:
    """Two approvers approve one document from two sessions; the first holds
    its transaction open while the second starts. Returns the second's error,
    if any, and how many approvals were committed."""
    async with real_client(session) as c:
        ids = await _complete(c, w)
    await session.commit()
    document_id = uuid.UUID(ids["document"])
    maker = session.info["maker"]
    async with maker() as a, maker() as b:
        await _approve_in(a, document_id, w["approver"])
        task = asyncio.create_task(_approve_in(b, document_id, w["rejecter"]))
        await asyncio.sleep(0.5)
        waited = not task.done()
        await a.commit()
        error: BaseException | None = None
        try:
            await task
            await b.commit()
        except store.Refused as exc:
            error = exc
            await b.rollback()
    async with maker() as check:
        count = await _approvals(check, ids["document"])
    if error is not None:
        assert waited, "the second approval waited for the first's row lock"
    return error, count


@_POSTGRES
async def test_two_concurrent_approvals_record_exactly_one(session, world) -> None:
    error, count = await _race(session, world)
    assert count == 1
    assert error is not None and "already approved at version 3 by approver@example.com" in str(error)


@_POSTGRES
async def test_negative_control_without_the_lock_both_approvals_land(session, world, monkeypatch) -> None:
    async def read_only(s: AsyncSession, document: MappingDocument) -> MappingDocument:
        await s.flush()
        return document

    monkeypatch.setattr(store, "lock", read_only)
    error, count = await _race(session, world)
    assert (error, count) == (None, 2)
