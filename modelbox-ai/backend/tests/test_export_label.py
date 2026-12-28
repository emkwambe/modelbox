"""The approval label on every export, over HTTP with real credentials.

An export is final only when the model is approved at its current version and
no blocking decision governing it is open; otherwise it is draft, and names
why. Every export route is driven here, and every file in every response is
checked: a file that can carry the label carries all of it; a CSV data file
carries none of it; an Avro schema carries the label but not the questions;
and the response carries it whatever the files can.

Negative controls, each seen to fail the assertion it guards:

* the open-decision check emptied: an export with an open blocking decision
  reads final;
* the single-operator list emptied: the export no longer says a decision was
  settled by an exception, and reads as if independently signed off;
* the version bump on a dialect change removed: an approval made before the
  change still reads final after it;
* the same bump removed for a retitle: an approved model renamed in its ODCS
  contract still reads final;
* the rendered dialect dropped: a final DDL export in two dialects reads the
  same;
* one of the three limits of separation of duties cut from the label's last
  line: every labelled file lacks it.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
import yaml
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import models as models_endpoint
from app.services import approval as approval_service
from app.services import export_label
from app.services.export_label import DUTIES_NOTE, DecisionLine, ExportApproval
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests.test_claims_guard import DUTIES_LIMITS

_V1 = "/api/v1"
TARGET_DDL = b"CREATE TABLE orders (order_id INT PRIMARY KEY, total NUMERIC(10,2), placed_on DATE);"
SOURCE_DDL = b"CREATE TABLE src_orders (order_id INT PRIMARY KEY, amount NUMERIC(10,2));"


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    proposer = await make_user(session, "proposer@example.com")
    second = await make_user(session, "second@example.com")
    member = await make_user(session, "member@example.com")
    solo = await make_user(session, "solo@example.com")
    ws = await make_workspace(session, "W", {proposer: "ADMIN", second: "APPROVER", member: "MEMBER"})
    alone = await make_workspace(session, "Alone", {solo: "OWNER"})
    await session.commit()
    return {"proposer": proposer, "second": second, "member": member, "solo": solo, "ws": ws, "alone": alone}


async def _ok(response: Any, *codes: int) -> Any:
    assert response.status_code in codes, f"{response.request.url}: {response.status_code} {response.text[:500]}"
    return response


async def _import(c: AsyncClient, w: dict[str, Any], who: str, workspace: str, raw: bytes = TARGET_DDL) -> str:
    body = (await _ok(await c.post(
        f"{_V1}/import/ddl", params={"workspace_id": str(w[workspace].workspace_id)},
        files={"file": ("model.sql", raw, "application/sql")}, data={"dialect": "postgres"},
        headers=bearer(w[who])), 201)).json()
    return str(body["model_id"])


async def _decision(c: AsyncClient, w: dict[str, Any], who: str, workspace: str, model: str, question: str, *,
                    decide: bool = False) -> str:
    h = bearer(w[who])
    opened = (await _ok(await c.post(f"{_V1}/workspaces/{w[workspace].workspace_id}/decisions", headers=h, json={
        "question": question, "blocking": True, "elements": [{"model_id": model}]}), 201)).json()
    did = opened["decision_id"]
    proposed = (await _ok(await c.post(f"{_V1}/decisions/{did}/proposals", headers=h,
                                       json={"hypothesis": "one row per order"}), 200)).json()
    if decide:
        await _ok(await c.post(f"{_V1}/decisions/{did}/decide", headers=h,
                               json={"accepts": proposed["events"][-1]["event_id"]}), 200)
    return str(did)


async def _approve(c: AsyncClient, w: dict[str, Any], who: str, model: str) -> None:
    await _ok(await c.post(f"{_V1}/model/{model}/approve", headers=bearer(w[who])), 204)


#: Every export route and format: (kind for the label, method, path suffix, params or body).
EXPORTS: list[tuple[str, str, str, dict[str, Any]]] = [
    ("ddl", "get", "export", {"format": "ddl", "dialect": "postgres"}),
    ("dbt", "get", "export", {"format": "dbt", "dialect": "postgres"}),
    ("cube", "get", "export", {"format": "cube"}),
    ("odcs", "get", "export/contract", {"format": "opendatacontract"}),
    ("avro", "get", "export/contract", {"format": "avro"}),
    ("protobuf", "get", "export/contract", {"format": "protobuf"}),
    ("cube", "get", "export/semantic", {"engine": "cube"}),
    ("lookml", "get", "export/semantic", {"engine": "lookml"}),
    ("metricflow", "get", "export/semantic", {"engine": "metricflow"}),
    ("dictionary", "get", "export/dictionary", {"format": "markdown"}),
    ("dictionary", "get", "export/dictionary", {"format": "html"}),
    ("dictionary", "get", "export/dictionary", {"format": "json"}),
    ("dictionary", "get", "export/dictionary", {"format": "csv"}),
    ("seed", "post", "export/synthetic-data", {"format": "sql_insert", "row_count_per_entity": 2,
                                               "dialect": "postgres"}),
    ("seed", "post", "export/synthetic-data", {"format": "csv", "row_count_per_entity": 2, "dialect": "postgres"}),
]


async def _export_all(c: AsyncClient, w: dict[str, Any], who: str, model: str) -> list[tuple[str, dict[str, Any]]]:
    """Every export of ``model``, each checked against its own approval label."""
    out = []
    for kind, method, suffix, args in EXPORTS:
        url = f"{_V1}/model/{model}/{suffix}"
        if method == "get":
            response = await c.get(url, params=args, headers=bearer(w[who]))
        else:
            response = await c.post(url, json=args, headers=bearer(w[who]))
        body = (await _ok(response, 200)).json()
        # Rendered in a dialect: DDL, dbt and seeds. Cube, contracts, semantic
        # layers and dictionaries have none.
        assert body["approval"]["dialect"] == args.get("dialect"), (kind, args)
        _check_carried(kind, body["files"], body["approval"])
        out.append((kind, body))
    zipped = await _ok(await c.get(f"{_V1}/model/{model}/export/zip", params={"format": "dbt", "dialect": "postgres"},
                                   headers=bearer(w[who])), 200)
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
        files = {name: archive.read(name).decode() for name in archive.namelist()}
    approval = out[0][1]["approval"]
    assert zipped.headers["X-ModelBox-Approval"] == approval["label"]
    _check_carried("dbt", files, approval)
    return out


def _check_carried(kind: str, files: dict[str, str], approval: dict[str, Any]) -> None:
    """Each file carries the whole label, or exactly what its format allows."""
    lines = approval["lines"]
    assert lines[0] == f"Approval: {approval['label']}"
    for path, content in files.items():
        if path.endswith(".csv"):
            assert "Approval:" not in content, f"{path}: CSV is data"
        elif path.endswith(".avsc"):
            doc = json.loads(content)["doc"]
            assert doc == f"ModelBox approval: {approval['label']}. {lines[-1]}", path
            assert all(d["title"] not in doc for d in approval["open_blocking_decisions"]), path
        elif kind == "dbt" and path.endswith(".sql"):
            assert "Approval:" not in content, f"{path}: dbt renders comments through Jinja"
        elif path.endswith(".md") and kind != "dictionary":
            continue  # notes and gaps files
        elif kind == "odcs":
            contract = yaml.safe_load(content)
            assert contract["status"] == "draft"
            custom = {p["property"]: p["value"] for p in contract["customProperties"]}
            assert custom == {"modelboxApproval": approval["label"], "modelboxApprovalLines": lines}
        elif path.endswith(".json"):
            assert json.loads(content)["approval"] == approval, path
        else:
            for line in lines:
                assert line in content, f"{path} lacks {line!r}"


async def _labels(c: AsyncClient, w: dict[str, Any], who: str, model: str) -> set[str]:
    return {body["approval"]["label"] for _, body in await _export_all(c, w, who, model)}


#: Every final label ``_export_all`` produces with no single-operator exception.
FINALS = {"final", "final; rendered for postgres"}


def _final(body: dict[str, Any], label: str = "final") -> str:
    """The final label this response should carry: ``label``, naming its dialect if it has one."""
    dialect = body["approval"]["dialect"]
    return f"{label}; rendered for {dialect}" if dialect else label


async def _version(session: AsyncSession, model: str) -> int:
    return int((await session.execute(text("SELECT version_number FROM data_models WHERE model_id = :m"),
                                      {"m": uuid.UUID(model).hex if _is_sqlite(session) else model})).scalar_one())


def _is_sqlite(session: AsyncSession) -> bool:
    return session.bind.dialect.name == "sqlite"


# ---------------------------------------------------------------------------
# Draft while a blocking decision is open
# ---------------------------------------------------------------------------
async def _open_decision_export(session: AsyncSession, w: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """An approved model with one open blocking decision, exported every way."""
    async with real_client(session) as c:
        model = await _import(c, w, "member", "ws")
        await _decision(c, w, "proposer", "ws", model, "What is\nan order?")
        await _approve(c, w, "second", model)
        return await _export_all(c, w, "member", model)


async def test_an_open_blocking_decision_makes_every_export_draft_and_is_named(session, world) -> None:
    exports = await _open_decision_export(session, world)
    assert len(exports) == len(EXPORTS)
    for kind, body in exports:
        approval = body["approval"]
        assert (approval["label"], approval["final"], approval["approved"]) == ("draft: open decisions 1", False,
                                                                                 True), kind
        # The question, flattened to one line, with its state and no settlement.
        assert approval["open_blocking_decisions"][0]["title"] == "What is an order?"
        assert approval["open_blocking_decisions"][0]["settled_by"] is None
        assert "Open blocking decision: What is an order? (proposed)" in approval["lines"]


async def test_negative_control_without_the_open_decision_check_it_reads_final(session, world,
                                                                               monkeypatch) -> None:
    real = approval_service.governing_decisions

    async def no_open(*args: Any, **kwargs: Any) -> Any:
        _, single = await real(*args, **kwargs)
        return (), single

    monkeypatch.setattr(approval_service, "governing_decisions", no_open)
    exports = await _open_decision_export(session, world)
    assert {body["approval"]["label"] for _, body in exports} == FINALS


# ---------------------------------------------------------------------------
# Final needs both: no open blocking decision, and model approval at the
# current version. Either one alone still reads draft.
# ---------------------------------------------------------------------------
async def test_a_sign_off_clears_the_decision_and_model_approval_makes_it_final(session, world) -> None:
    w = world
    async with real_client(session) as c:
        model = await _import(c, w, "member", "ws")
        did = await _decision(c, w, "proposer", "ws", model, "What is an order?", decide=True)
        version = await _version(session, model)
        before = await _export_all(c, w, "member", model)
        assert {b["approval"]["label"] for _, b in before} == {
            f"draft: open decisions 1; not approved at version {version}"}
        assert "Open blocking decision: What is an order? (decided, awaiting sign-off)" in before[0][1]["approval"][
            "lines"]
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["second"])), 200)
        signed = await _export_all(c, w, "member", model)
        for _, body in signed:
            assert body["approval"]["label"] == f"draft: not approved at version {version}"
            assert not any("What is an order?" in line for line in body["approval"]["lines"])
        await _approve(c, w, "second", model)
        final = await _export_all(c, w, "member", model)
    for _, body in final:
        assert body["approval"]["label"] == _final(body)
        assert body["approval"]["lines"] == [f"Approval: {_final(body)}", DUTIES_NOTE]
    assert {body["approval"]["label"] for _, body in final} == FINALS


# ---------------------------------------------------------------------------
# Every label states the three limits of separation of duties, on one line
# ---------------------------------------------------------------------------
def _missing_limits(exports: list[tuple[str, dict[str, Any]]]) -> set[str]:
    """The limits, by the claims guard's own rules, that some file's label lacks."""
    missing = set()
    for kind, body in exports:
        # ``_check_carried`` has compared each file with these lines.
        [line] = [x for x in body["approval"]["lines"] if "separation of duties" in x.lower()]
        assert "\n" not in line and "(PL-032)" in line, kind
        missing |= {limit for limit, rule in DUTIES_LIMITS.items() if not rule.search(line)}
    return missing


async def test_every_label_draft_or_final_states_the_three_limits(session, world) -> None:
    async with real_client(session) as c:
        model = await _import(c, world, "member", "ws")
        draft = await _export_all(c, world, "member", model)
        await _approve(c, world, "second", model)
        final = await _export_all(c, world, "member", model)
    assert {b["approval"]["final"] for _, b in draft} == {False} and {b["approval"]["final"] for _, b in final} == {True}
    assert _missing_limits(draft) == _missing_limits(final) == set()


async def test_negative_control_a_label_missing_a_limit_is_found(session, world, monkeypatch) -> None:
    monkeypatch.setattr(export_label, "DUTIES_NOTE", DUTIES_NOTE.replace("people are compared by account; ", ""))
    assert _missing_limits(await _open_decision_export(session, world)) == {"people are compared by account"}


# ---------------------------------------------------------------------------
# A single-operator exception is labelled as one
# ---------------------------------------------------------------------------
async def _single_operator_export(session: AsyncSession, w: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The only approver signs off their own decision under the exception,
    approves the model, and exports it every way."""
    async with real_client(session) as c:
        model = await _import(c, w, "solo", "alone")
        did = await _decision(c, w, "solo", "alone", model, "What is a month?", decide=True)
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["solo"]),
                               json={"single_operator_exception": True}), 200)
        await _approve(c, w, "solo", model)
        return await _export_all(c, w, "solo", model)


SINGLE = "Settled by single-operator exception, not an independent sign-off: What is a month?"


async def test_a_single_operator_exception_is_labelled_in_every_export(session, world) -> None:
    for kind, body in await _single_operator_export(session, world):
        approval = body["approval"]
        assert approval["label"] == _final(body, "final (single-operator exceptions: 1)"), kind
        assert SINGLE in approval["lines"], kind
        assert approval["single_operator_decisions"][0]["settled_by"] == "single_operator_exception"


async def test_negative_control_without_the_single_operator_list_it_reads_independently_signed(
        session, world, monkeypatch) -> None:
    real = approval_service.governing_decisions

    async def no_single(*args: Any, **kwargs: Any) -> Any:
        open_blocking, _ = await real(*args, **kwargs)
        return open_blocking, ()

    monkeypatch.setattr(approval_service, "governing_decisions", no_single)
    for _, body in await _single_operator_export(session, world):
        assert body["approval"]["label"] == _final(body)
        assert SINGLE not in body["approval"]["lines"]


# ---------------------------------------------------------------------------
# A dialect change is a new version
# ---------------------------------------------------------------------------
async def _dialect_change(session: AsyncSession, w: dict[str, Any]) -> tuple[set[str], int, int]:
    """Approve, change the dialect, export. Returns the labels and the versions before and after."""
    async with real_client(session) as c:
        model = await _import(c, w, "member", "ws")
        await _approve(c, w, "second", model)
        assert await _labels(c, w, "member", model) == FINALS, "precondition: approved and final"
        before = await _version(session, model)
        await _ok(await c.patch(f"{_V1}/model/{model}", headers=bearer(w["member"]),
                                json={"target_dialect": "snowflake"}), 200)
        after = await _version(session, model)
        return await _labels(c, w, "member", model), before, after


async def test_changing_the_dialect_makes_a_new_version_and_the_export_draft_again(session, world) -> None:
    labels, before, after = await _dialect_change(session, world)
    assert after == before + 1
    assert labels == {f"draft: not approved at version {after}"}
    rows = (await session.execute(text(
        "SELECT detail FROM audit_event WHERE action = 'MODEL_UPDATED'"))).scalars().all()
    details = [r if isinstance(r, dict) else json.loads(r) for r in rows]
    assert details[-1]["version"] == after and details[-1]["fields"] == ["target_dialect"]


async def test_negative_control_without_the_bump_the_old_approval_still_reads_final(session, world,
                                                                                  monkeypatch) -> None:
    monkeypatch.setattr(models_endpoint, "_new_version", lambda model: None)
    labels, before, after = await _dialect_change(session, world)
    assert (labels, after) == (FINALS, before)


async def test_the_same_dialect_again_is_not_a_change(session, world) -> None:
    async with real_client(session) as c:
        model = await _import(c, world, "member", "ws")
        before = await _version(session, model)
        await _ok(await c.patch(f"{_V1}/model/{model}", headers=bearer(world["member"]),
                                json={"target_dialect": "postgres"}), 200)
    assert await _version(session, model) == before


# ---------------------------------------------------------------------------
# A retitle is a new version: the title names the ODCS contract and heads the
# dictionary, so an approved export's name cannot change without re-approval
# ---------------------------------------------------------------------------
async def _retitle(session: AsyncSession, w: dict[str, Any]) -> tuple[set[str], int, int, str]:
    """Approve, retitle, export. Returns the labels, the versions before and
    after, and the ODCS contract as exported after the retitle."""
    async with real_client(session) as c:
        model = await _import(c, w, "member", "ws")
        await _approve(c, w, "second", model)
        assert await _labels(c, w, "member", model) == FINALS, "precondition: approved and final"
        before = await _version(session, model)
        await _ok(await c.patch(f"{_V1}/model/{model}", headers=bearer(w["member"]),
                                json={"title": "Orders, renamed"}), 200)
        after = await _version(session, model)
        contract = (await _ok(await c.get(f"{_V1}/model/{model}/export/contract",
                                          params={"format": "opendatacontract"},
                                          headers=bearer(w["member"])), 200)).json()
        return await _labels(c, w, "member", model), before, after, next(iter(contract["files"].values()))


async def test_a_retitle_makes_a_new_version_and_the_export_draft_again(session, world) -> None:
    labels, before, after, contract = await _retitle(session, world)
    assert "Orders, renamed" in contract, "the title is in the export: the reason a retitle is a change"
    assert after == before + 1
    assert labels == {f"draft: not approved at version {after}"}
    rows = (await session.execute(text(
        "SELECT detail FROM audit_event WHERE action = 'MODEL_UPDATED'"))).scalars().all()
    details = [r if isinstance(r, dict) else json.loads(r) for r in rows]
    assert details[-1]["version"] == after and details[-1]["fields"] == ["title"]


async def test_negative_control_without_the_bump_a_retitled_model_still_reads_final(session, world,
                                                                                   monkeypatch) -> None:
    monkeypatch.setattr(models_endpoint, "_new_version", lambda model: None)
    labels, before, after, contract = await _retitle(session, world)
    assert "Orders, renamed" in contract
    assert (labels, after) == (FINALS, before)


async def test_the_same_title_again_is_not_a_change_and_both_at_once_are_one(session, world) -> None:
    async with real_client(session) as c:
        model = await _import(c, world, "member", "ws")
        await _ok(await c.patch(f"{_V1}/model/{model}", headers=bearer(world["member"]), json={"title": "Same"}), 200)
        before = await _version(session, model)
        await _ok(await c.patch(f"{_V1}/model/{model}", headers=bearer(world["member"]), json={"title": "Same"}), 200)
        assert await _version(session, model) == before
        await _ok(await c.patch(f"{_V1}/model/{model}", headers=bearer(world["member"]),
                                json={"title": "New", "target_dialect": "snowflake"}), 200)
    assert await _version(session, model) == before + 1


# ---------------------------------------------------------------------------
# A final label names the dialect it was rendered in
# ---------------------------------------------------------------------------
async def _final_in_two_dialects(session: AsyncSession, w: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """An approved model's DDL in two dialects, its dbt zip, and its Cube schema."""
    async with real_client(session) as c:
        model = await _import(c, w, "member", "ws")
        await _approve(c, w, "second", model)
        out = {}
        for dialect in ("postgres", "snowflake"):
            out[dialect] = (await _ok(await c.get(f"{_V1}/model/{model}/export", headers=bearer(w["member"]),
                                                  params={"format": "ddl", "dialect": dialect}), 200)).json()
        out["cube"] = (await _ok(await c.get(f"{_V1}/model/{model}/export", headers=bearer(w["member"]),
                                             params={"format": "cube", "dialect": "snowflake"}), 200)).json()
        zipped = await _ok(await c.get(f"{_V1}/model/{model}/export/zip", headers=bearer(w["member"]),
                                       params={"format": "dbt", "dialect": "snowflake"}), 200)
        out["zip"] = {"approval": {"label": zipped.headers["X-ModelBox-Approval"]}}
        return out


async def test_a_final_label_names_the_dialect_it_was_rendered_in(session, world) -> None:
    out = await _final_in_two_dialects(session, world)
    for dialect in ("postgres", "snowflake"):
        label = f"final; rendered for {dialect}"
        assert out[dialect]["approval"]["label"] == label
        assert f"-- Approval: {label}\n" in out[dialect]["files"][f"model_{dialect}.sql"]
    assert out["zip"]["approval"]["label"] == "final; rendered for snowflake"
    # A Cube schema is not rendered in a dialect, whatever the request says.
    assert (out["cube"]["approval"]["label"], out["cube"]["approval"]["dialect"]) == ("final", None)


async def test_negative_control_without_the_rendered_dialect_both_dialects_read_alike(session, world,
                                                                                    monkeypatch) -> None:
    monkeypatch.setattr(models_endpoint, "_rendered_dialect", lambda export_format, dialect: None)
    out = await _final_in_two_dialects(session, world)
    assert out["postgres"]["approval"]["label"] == out["snowflake"]["approval"]["label"] == "final"


def test_a_draft_label_and_a_hostile_dialect() -> None:
    """Only a final label names the dialect, and a dialect a seed export passes
    through unchecked is flattened to one line."""
    assert ExportApproval(approved=False, version=3, dialect="postgres").label == "draft: not approved at version 3"
    final = ExportApproval(approved=True, version=3, dialect="post\ngres {{ x }}")
    assert final.label == "final; rendered for post gres {{ x }}"
    labelled = export_label.apply({"seed.sql": "INSERT INTO t VALUES (1);\n"}, "seed", final)["seed.sql"]
    assert labelled.splitlines()[0] == "-- Approval: final; rendered for post gres { { x } }"


# ---------------------------------------------------------------------------
# The mapping export
# ---------------------------------------------------------------------------
async def test_a_mapping_export_is_draft_and_names_its_target_s_open_decisions(session, world) -> None:
    w = world
    async with real_client(session) as c:
        source = await _import(c, w, "member", "ws", SOURCE_DDL)
        target = await _import(c, w, "member", "ws")
        await _decision(c, w, "proposer", "ws", target, "What is an order?")
        created = (await _ok(await c.post(f"{_V1}/model/{target}/mappings", headers=bearer(w["member"]), json={
            "source_model_id": source, "title": "Orders", "source_system": "Shop", "target_system": "EDW"}),
            201)).json()
        document = created["document"]["document_id"]
        for fmt in ("csv", "markdown", "html", "json"):
            body = (await _ok(await c.get(f"{_V1}/mappings/{document}/export", params={"format": fmt},
                                          headers=bearer(w["member"])), 200)).json()
            approval = body["approval"]
            assert approval["label"] == "draft: open decisions 1; mapping document not approved at version 1", fmt
            assert approval["lines"][-1] == approval["note"] == DUTIES_NOTE
            if fmt == "json":
                assert json.loads(body["content"])["approval"] == approval
            else:
                for line in approval["lines"]:
                    assert line in body["content"], (fmt, line)


# ---------------------------------------------------------------------------
# Determinism, and the label's own text
# ---------------------------------------------------------------------------
async def test_two_exports_of_one_state_are_byte_identical(session, world) -> None:
    async with real_client(session) as c:
        model = await _import(c, world, "member", "ws")
        await _decision(c, world, "proposer", "ws", model, "What is an order?")
        await _decision(c, world, "proposer", "ws", model, "What is a customer?")
        first = await _export_all(c, world, "member", model)
        second = await _export_all(c, world, "member", model)
    assert [(k, b["files"], b["approval"]) for k, b in first] == [(k, b["files"], b["approval"]) for k, b in second]
    assert first[0][1]["approval"]["label"] == "draft: open decisions 2; not approved at version 1"


def test_without_a_label_every_export_is_unchanged() -> None:
    files = {"a.sql": "-- Export gaps (1)\nCREATE TABLE t (x INT);\n", "b.csv": "x\n1\n"}
    for kind in ("ddl", "dbt", "odcs", "seed"):
        assert export_label.apply(files, kind, None) == files


def test_a_question_cannot_escape_a_comment_or_reach_jinja() -> None:
    hostile = DecisionLine(uuid.UUID(int=1), export_label.flatten("Is it {{ x }}\n*/ DROP TABLE t; --?"),
                           "open", None)
    state = ExportApproval(approved=True, version=2, open_blocking=(hostile,))
    files = {"models/staging/stg_t.sql": "select 1\n", "models/staging/schema.yml": "version: 2\n",
             "model.sql": "-- Export gaps (1): x\nCREATE TABLE t (x INT);\n"}
    dbt = export_label.apply(files, "dbt", state)
    assert dbt["models/staging/stg_t.sql"] == "select 1\n", "a dbt model is never labelled"
    ddl = export_label.apply(files, "ddl", state)["model.sql"].splitlines()
    assert ddl[0] == "-- Export gaps (1): x", "the gaps header stays first"
    assert all(line.startswith("--") for line in ddl[:-1]) and ddl[-1] == "CREATE TABLE t (x INT);"
    # SQL is read through Jinja even in comments (sqlfluff's default templater):
    # no delimiter survives into a comment, while the response keeps the question.
    assert not any(d in "\n".join(ddl) for d in ("{{", "}}", "{%", "%}", "{#", "#}"))
    assert "{{ x }}" in state.as_dict()["open_blocking_decisions"][0]["title"]
    assert export_label.no_jinja("{{{ a }}}") == "{ { { a } } }"


def test_negative_control_without_breaking_jinja_a_comment_carries_it(monkeypatch) -> None:
    monkeypatch.setattr(export_label, "no_jinja", lambda line: line)
    hostile = DecisionLine(uuid.UUID(int=1), "Is it {{ x }}?", "open", None)
    state = ExportApproval(approved=True, version=2, open_blocking=(hostile,))
    labelled = export_label.apply({"model.sql": "CREATE TABLE t (x INT);\n"}, "ddl", state)["model.sql"]
    assert "{{ x }}" in labelled
