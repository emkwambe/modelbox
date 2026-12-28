"""Decisions as a file, and the workshop agenda, over HTTP with real credentials.

``fixtures/decisions/history.json`` holds seven decisions whose 33 events cover
every kind there is. The rows are loaded from it, last event first, and the
exported history must be the fixture's own bytes. ``*.md`` beside it are whole
expected files, read and approved by a person; a change to either format shows
up there as a diff.

Each check is a function returning what is wrong, so its negative control runs
the same check on a defective export, produced by the real route.

In CI every test here also runs on PostgreSQL, where times carry a zone and
JSON is stored by the server; the expected bytes are the same.
"""

from __future__ import annotations

import datetime
import json
import re
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, get_args

import pytest
import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import decisions as routes
from app.models.metadata_store import (
    DECISION_EVENT_KINDS,
    DataModel,
    Decision,
    DecisionElement,
    DecisionEvent,
    DecisionEvidence,
    SeparationException,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.decision import EventView
from app.services import approval, decision_export
from app.services import decision_store as store
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests.test_claims_guard import DUTIES_LIMITS, _violations

_V1 = "/api/v1"
FIXTURES = Path(__file__).parent / "fixtures" / "decisions"
HISTORY = (FIXTURES / "history.json").read_text(encoding="utf-8")

#: The fixture's open decisions, blocking first, then oldest. d5 is decided and
#: blocking with no sign-off. d2 is the oldest of all, and does not block.
AGENDA = ["d5", "d6", "d2"]
OLDEST_FIRST = ["d1", "d2", "d3", "d4", "d5", "d7", "d6"]


def _id(tag: str) -> str:
    return f"00000000-0000-4000-8000-{tag:0>12}"


def _when(value: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    monkeypatch.setattr(decision_export, "now", lambda: _when("2026-11-12T08:00:00Z"))
    monkeypatch.setattr(decision_export, "__version__", "9.9.9")
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    """The fixture's rows, and a user who is a member of nothing here."""
    data = json.loads(HISTORY)
    ws = Workspace(workspace_id=uuid.UUID(data["workspace"]["workspace_id"]), name=data["workspace"]["name"])
    people = {p["email"].split("@")[0]: User(user_id=uuid.UUID(p["user_id"]), email=p["email"], hashed_password="x")
              for p in data["people"]}
    session.add_all([ws, *people.values()])
    await session.flush()
    session.add_all([
        *[WorkspaceMember(workspace_id=ws.workspace_id, user_id=uuid.UUID(p["user_id"]), role=p["role"])
          for p in data["people"]],
        *[DataModel(model_id=uuid.UUID(m["model_id"]), workspace_id=ws.workspace_id, title=m["title"],
                    target_dialect="postgres") for m in data["models"]]])
    await session.flush()
    by_email = {p["email"].split("@")[0]: uuid.UUID(p["user_id"]) for p in data["people"]}
    for d in reversed(data["decisions"]):  # a replacement before what it replaces
        events = [_event_row(ws, d["decision_id"], e, data["api_key_id"]) for e in d["events"]]
        state = store.project(events)
        session.add(Decision(
            decision_id=uuid.UUID(d["decision_id"]), workspace_id=ws.workspace_id, question=state.question,
            status=state.status, blocking=state.blocking, origin=state.origin, hypothesis=state.hypothesis,
            confidence=state.confidence, assignee_user_id=state.assignee_user_id, domain_owner=state.domain_owner,
            decided_event_id=state.decided_event_id, superseded_by=state.superseded_by,
            created_by_user_id=events[0].recorder_user_id, created_by_email=events[0].recorder_email,
            created_at=events[0].recorded_at, updated_at=events[-1].recorded_at))
        await session.flush()
        for event in reversed(events):  # the order they are stored in must not matter
            session.add(event)
            await session.flush()
        for e in state.elements:
            session.add(DecisionElement(decision_id=uuid.UUID(d["decision_id"]), entity_name=e["entity_name"],
                                        model_id=uuid.UUID(str(e["model_id"])), column_name=e["column_name"],
                                        column_stable_id=e["column_stable_id"]))
        for e in d["evidence"]:
            session.add(DecisionEvidence(
                evidence_id=uuid.UUID(e["evidence_id"]), workspace_id=ws.workspace_id,
                decision_id=uuid.UUID(d["decision_id"]), kind=e["kind"], ref_text=e["ref_text"],
                ref_id=uuid.UUID(e["ref_id"]) if e["ref_id"] else None, snapshot=e["snapshot"],
                added_by_user_id=by_email[e["added_by"]], added_by_email=people[e["added_by"]].email,
                added_at=_when(e["added_at"])))
        for x in d["exceptions"]:
            session.add(SeparationException(
                exception_id=uuid.UUID(x["exception_id"]), workspace_id=ws.workspace_id, subject_kind="decision",
                subject_id=uuid.UUID(d["decision_id"]), approval_ref=uuid.UUID(x["approval_ref"]),
                approver_user_id=uuid.UUID(x["approver_user_id"]), approver_email=x["approver_email"],
                excluded=x["excluded"], eligible_count=x["eligible_count"], members_snapshot=x["members_snapshot"],
                recorded_at=_when(x["recorded_at"])))
        await session.flush()
    outsider = await make_user(session, "outsider@example.com")
    other = await make_workspace(session, "Other", {outsider: "OWNER"})
    await session.commit()
    # Read back from the database, never from the objects just built.
    session.expunge_all()
    return {**people, "outsider": outsider, "ws": ws, "other": other}


def _event_row(ws: Workspace, decision_id: str, e: dict[str, Any], api_key_id: str) -> DecisionEvent:
    ids = ("event_id", "refers_to_event_id", "actor_user_id", "recorder_user_id")
    return DecisionEvent(
        workspace_id=ws.workspace_id, decision_id=uuid.UUID(decision_id),
        api_key_id=uuid.UUID(api_key_id) if e["credential"] == "api_key" else None,
        **{k: v for k, v in e.items() if k not in (*ids, "recorded_at", "occurred_on")},
        **{k: uuid.UUID(e[k]) if e[k] else None for k in ids}, recorded_at=_when(e["recorded_at"]),
        occurred_on=datetime.date.fromisoformat(e["occurred_on"]) if e["occurred_on"] else None)


async def _get(session: AsyncSession, who: Any, path: str, **params: str) -> Any:
    async with real_client(session) as c:
        response = await c.get(f"{_V1}{path}", headers=bearer(who), params=params)
    assert response.status_code == 200, f"{response.status_code} {response.text[:500]}"
    return response


async def _export(session: AsyncSession, w: dict[str, Any], format: str, **params: str) -> Any:
    return await _get(session, w["auditor"], f"/workspaces/{w['ws'].workspace_id}/decisions/export",
                      format=format, **params)


# ---------------------------------------------------------------------------
# The checks, each shared with its negative controls
# ---------------------------------------------------------------------------
def _histories(text: str) -> dict[str, str]:
    """Each decision's ``events`` array as the exact text it is written in."""
    decoder, found = json.JSONDecoder(), {}
    ids = [d["decision_id"] for d in json.loads(text)["decisions"]]
    starts = [m.end() for m in re.finditer(r'^      "events": ', text, re.MULTILINE)]
    assert len(starts) == len(ids), "one history for each decision"
    for decision_id, start in zip(ids, starts, strict=True):
        _, end = decoder.raw_decode(text, start)
        found[decision_id] = text[start:end]
    return found


def _history_problems(body: str) -> list[str]:
    """Decisions whose exported history is not the fixture's, byte for byte."""
    expected, actual = _histories(HISTORY), _histories(body)
    return [d for d in expected if actual.get(d, "").encode() != expected[d].encode()]


def _markdown_history_problems(body: str) -> list[str]:
    """Decisions whose Markdown history does not list the fixture's events in order.

    Independent of the expected files: each event is found by its id, and its
    line must carry its place, time, kind and recorder.
    """
    problems = []
    for d in json.loads(HISTORY)["decisions"]:
        section = body.split(f"- Decision ID: {d['decision_id']}\n")[1].split("\n## ")[0]
        listed = re.findall(r"^- \*\*Event (\d+) of (\d+)\*\* · (\S+) · ([a-z ]+) · (.*)$", section, re.MULTILINE)
        ids = re.findall(r"^  - event ID: (\S+)$", section, re.MULTILINE)
        expected = [(str(n), str(len(d["events"])), e["recorded_at"], e["kind"].replace("_", " "))
                    for n, e in enumerate(d["events"], start=1)]
        if ids != [e["event_id"] for e in d["events"]] or [x[:4] for x in listed] != expected or any(
                e["recorder_email"] not in line[4] for e, line in zip(d["events"], listed, strict=False)):
            problems.append(d["decision_id"])
    return problems


def _agenda_problems(body: str) -> list[str]:
    """What an agenda lists that it should not, omits, or puts out of order."""
    listed = [d["decision_id"] for d in json.loads(body)["decisions"]]
    expected = [_id(tag) for tag in AGENDA]
    problems = [f"settled: {d}" for d in listed if d not in expected]
    problems += [f"missing: {d}" for d in expected if d not in listed]
    if not problems and listed != expected:
        problems.append("out of order")
    return problems


def _defective(monkeypatch: pytest.MonkeyPatch, damage: Callable[[dict[str, Any]], None]) -> None:
    """Make the served export's document pass through ``damage`` before it is written."""
    build = decision_export.build

    async def damaged(*args: Any, **kwargs: Any) -> dict[str, Any]:
        document = await build(*args, **kwargs)
        damage(document)
        return document

    monkeypatch.setattr(decision_export, "build", damaged)


# ---------------------------------------------------------------------------
# The history
# ---------------------------------------------------------------------------
def test_the_fixture_covers_every_kind_of_event_and_every_field() -> None:
    events = [e for d in json.loads(HISTORY)["decisions"] for e in d["events"]]
    assert {e["kind"] for e in events} == set(DECISION_EVENT_KINDS)
    assert {frozenset(e) for e in events} == {frozenset(EventView.model_fields)}


async def test_an_export_matches_the_fixture_s_history_byte_for_byte(session, world) -> None:
    body = (await _export(session, world, "json")).text
    assert _history_problems(body) == []
    assert [d["decision_id"] for d in json.loads(body)["decisions"]] == [_id(t) for t in OLDEST_FIRST]
    for d in json.loads(HISTORY)["decisions"]:  # one decision at a time, the same bytes
        one = (await _get(session, world["auditor"], f"/decisions/{d['decision_id']}/export", format="json")).text
        assert _histories(one) == {d["decision_id"]: _histories(HISTORY)[d["decision_id"]]}
    assert _markdown_history_problems((await _export(session, world, "markdown")).text) == []


def _drop(document: dict[str, Any]) -> None:
    del document["decisions"][2]["events"][3]


def _swap(document: dict[str, Any]) -> None:
    events = document["decisions"][2]["events"]
    events[4], events[5] = events[5], events[4]  # recorded at the same moment


@pytest.mark.parametrize("damage", [_drop, _swap])
async def test_negative_control_an_export_that_drops_or_reorders_an_event_fails(
        session, world, monkeypatch, damage) -> None:
    _defective(monkeypatch, damage)
    assert _history_problems((await _export(session, world, "json")).text) == [_id("d3")]
    assert _markdown_history_problems((await _export(session, world, "markdown")).text) == [_id("d3")]


async def test_negative_control_events_in_stored_order_fail(session, world, monkeypatch) -> None:
    """The exporter's own ordering removed: every history of more than one event is wrong."""
    monkeypatch.setattr(decision_export, "_position", lambda e: -int(e.payload["seq"]))
    monkeypatch.setattr(decision_export.store, "project", lambda events: store.Projection(
        question="q", status="open", origin="person"))
    several = [d["decision_id"] for d in json.loads(HISTORY)["decisions"] if len(d["events"]) > 1]
    assert _history_problems((await _export(session, world, "json")).text) == several


# ---------------------------------------------------------------------------
# The whole files
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("name", "scope"), [("decisions.md", "all"), ("agenda.md", "open")])
async def test_the_markdown_file_is_the_expected_one(session, world, name, scope) -> None:
    response = await _export(session, world, "markdown", scope=scope)
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert response.content == (FIXTURES / name).read_bytes()


async def test_an_export_carries_what_a_reader_needs(session, world) -> None:
    response = await _get(session, world["auditor"], f"/decisions/{_id('d3')}/export", format="json")
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-disposition"] == f'attachment; filename="decision-{_id("d3")}.json"'
    document = response.json()
    assert (document["exported_at"], document["appliance_version"]) == ("2026-11-12T08:00:00Z", "9.9.9")
    [d] = document["decisions"]
    assert (d["question"], d["blocking"], d["domain_owner"], d["assignee_email"]) == (
        "Does revenue include waived card fees?", True, "Finance", "finance@riverbend.example")
    assert [(e["entity_name"], e["column_name"]) for e in d["elements"]] == [
        ("card_fees", "fee_amount"), ("gl_entries", None)]
    assert [(p["proposed_by"]["email"], p["entered_by"], p["accepted"]) for p in d["proposals"]] == [
        ("analyst@riverbend.example", "analyst@riverbend.example", False),
        ("finance@riverbend.example", "analyst@riverbend.example", True)]
    assert [(e["kind"], e["withdrawn"]) for e in d["evidence"]] == [("document", True), ("model_element", False)]
    assert (d["decided"]["decided_by"]["email"], d["decided"]["entered_by"], d["decided"]["occurred_on"],
            d["decided"]["attestation_status"]) == (
        "finance@riverbend.example", "analyst@riverbend.example", "2026-11-04", "attested")
    assert [(s["signed_off_by"]["email"], s["label"]) for s in d["sign_offs"]] == [
        ("owner@riverbend.example", None)]
    assert d["settled_by"] == "sign_off" and d["single_operator_exceptions"] == []


async def test_the_file_names_the_running_version_and_the_time(session, world, monkeypatch) -> None:
    """The two values every other test here pins, unpinned."""
    from app.__version__ import __version__
    monkeypatch.undo()
    before = datetime.datetime.now(datetime.timezone.utc)
    document = await decision_export.build(session, world["ws"], "all")
    assert document["appliance_version"] == __version__
    assert before <= _when(document["exported_at"]) <= datetime.datetime.now(datetime.timezone.utc)


async def test_a_value_that_was_cleared_is_shown_as_cleared(session, world) -> None:
    path = f"/decisions/{_id('d3')}"
    async with real_client(session) as c:
        cleared = await c.put(f"{_V1}{path}/domain-owner", headers=bearer(world["analyst"]), json={"domain_owner": None})
    assert cleared.status_code == 200
    text = (await _get(session, world["auditor"], f"{path}/export")).text
    assert "- Domain owner: not named\n" in text
    assert "domain owner changed · analyst@riverbend.example\n  - domain owner: none\n" in text


# ---------------------------------------------------------------------------
# The agenda
# ---------------------------------------------------------------------------
async def test_an_agenda_lists_only_open_decisions_blocking_first_then_oldest(session, world) -> None:
    body = (await _export(session, world, "json", scope="open")).text
    assert _agenda_problems(body) == []
    listed = json.loads(body)["decisions"]
    assert [d["blocking"] for d in listed] == [True, True, False]
    assert listed[2]["opened_at"] < listed[0]["opened_at"] < listed[1]["opened_at"], (
        "fixture sanity: oldest first alone would give another order")
    # The same export: each entry is the one the full file holds.
    everything = {d["decision_id"]: d for d in json.loads((await _export(session, world, "json")).text)["decisions"]}
    assert listed == [everything[d["decision_id"]] for d in listed]


async def test_negative_control_an_agenda_with_a_settled_decision_fails(session, world, monkeypatch) -> None:
    monkeypatch.setattr(decision_export, "is_open", lambda state, settled_by: state.status != "superseded")
    problems = _agenda_problems((await _export(session, world, "json", scope="open")).text)
    assert problems == [f"settled: {_id(t)}" for t in ("d3", "d7", "d4")]


async def test_negative_control_an_agenda_in_another_order_fails(session, world, monkeypatch) -> None:
    _defective(monkeypatch, lambda document: document["decisions"].sort(key=lambda d: d["opened_at"]))
    assert _agenda_problems((await _export(session, world, "json", scope="open")).text) == ["out of order"]


async def test_the_agenda_and_the_export_label_agree_on_what_blocks(session, world) -> None:
    """Every blocking decision a model's exports call open is on the agenda, and no other."""
    labelled = set()
    for model in json.loads(HISTORY)["models"]:
        open_blocking, _ = await approval.governing_decisions(session, uuid.UUID(model["model_id"]))
        labelled |= {str(d.decision_id) for d in open_blocking}
    agenda = json.loads((await _export(session, world, "json", scope="open")).text)["decisions"]
    assert labelled == {d["decision_id"] for d in agenda if d["blocking"]} == {_id("d5"), _id("d6")}


async def test_a_workspace_with_nothing_open_says_so(session, world) -> None:
    response = await _get(session, world["outsider"], f"/workspaces/{world['other'].workspace_id}/decisions/export",
                          scope="open")
    assert "\nNo open decisions.\n" in response.text and "- Decisions: 0," in response.text


# ---------------------------------------------------------------------------
# Separation of duties
# ---------------------------------------------------------------------------
async def test_every_act_under_an_exception_is_labelled(session, world) -> None:
    """Through the API: a real exception, with the snapshot the store takes."""
    solo = await make_user(session, "solo@example.com")
    alone = await make_workspace(session, "Alone", {solo: "OWNER"})
    await session.commit()
    async with real_client(session) as c:
        async def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
            response = await c.post(f"{_V1}{path}", headers=bearer(solo), json=body)
            assert response.status_code in (200, 201), response.text
            return response.json()

        opened = await post(f"/workspaces/{alone.workspace_id}/decisions", {"question": "Q", "blocking": True})
        path = f"/decisions/{opened['decision_id']}"
        proposal = (await post(f"{path}/proposals", {"hypothesis": "h"}))["events"][-1]["event_id"]
        await post(f"{path}/decide", {"accepts": proposal})
        await post(f"{path}/sign-off", {"single_operator_exception": True})
        await post(f"{path}/unblock", {"single_operator_exception": True})
    [d] = (await _get(session, solo, f"{path}/export", format="json")).json()["decisions"]
    label = "not an independent sign-off"
    assert d["settled_by"] == "single_operator_exception"
    assert [s["label"] for s in d["sign_offs"]] == [label]
    assert [(x["act"], x["label"], x["other_eligible_approvers"]) for x in d["single_operator_exceptions"]] == [
        ("signed_off", label, 0), ("blocking_changed", label, 0)]
    assert d["single_operator_exceptions"][0]["excluded"][0]["email"] == "solo@example.com"
    text = (await _get(session, solo, f"{path}/export")).text
    assert "- Signed off by: solo@example.com, " in text
    acts = [line for line in text.splitlines() if "exception" in line and not line.startswith(("#", "- A single"))]
    assert len(acts) == 4, acts  # the sign-off, how it is settled, and each act's own event
    assert all(label in line for line in acts)
    assert text.count("**Not an independent sign-off:** solo@example.com") == 2


async def test_an_ordinary_sign_off_is_not_labelled_an_exception(session, world) -> None:
    text = (await _get(session, world["auditor"], f"/decisions/{_id('d3')}/export")).text
    before_the_limits = text.split("## Limits of separation of duties")[0]
    assert "- Signed off by: owner@riverbend.example, 2026-11-06T09:00:00Z\n" in before_the_limits
    assert "not an independent" not in before_the_limits


@pytest.mark.parametrize("path", ["/decisions/{d}/export", "/workspaces/{w}/decisions/export",
                                  "/workspaces/{w}/decisions/export?scope=open"])
async def test_every_export_states_the_three_limits(session, world, path) -> None:
    """Judged by the claims guard's rules, not by the exporter's own text."""
    url = path.format(d=_id("d3"), w=world["ws"].workspace_id)
    text = (await _get(session, world["auditor"], url)).text
    assert _violations({"export.md": text}) == []
    assert "separation of duties" in text
    async with real_client(session) as c:
        document = (await c.get(f"{_V1}{url}", headers=bearer(world["auditor"]), params={"format": "json"}
                                if "?" not in url else {"scope": "open", "format": "json"})).json()
    limits = document["separation_of_duties_limits"]
    assert len(limits) == 3
    assert all(any(rule.search(limit) for limit in limits) for rule in DUTIES_LIMITS.values())


async def test_negative_control_an_export_missing_a_limit_fails(session, world, monkeypatch) -> None:
    monkeypatch.setattr(decision_export, "LIMITS", decision_export.LIMITS[1:])
    text = (await _export(session, world, "markdown")).text
    assert _violations({"export.md": text}) == [
        "export.md: mentions separation of duties without its limit: people are compared by account"]


# ---------------------------------------------------------------------------
# Entered text cannot pass for the file's own
# ---------------------------------------------------------------------------
_FORGED = ("Agreed.\n\n- **Event 2 of 2** · 2026-01-01T00:00:00Z · signed off · owner@riverbend.example\n"
           "## Signed off\r\n<b>final</b> [link](http://x) `code`\u2028# Heading\u202e")


async def test_entered_text_adds_no_line_to_a_markdown_file(session, world) -> None:
    analyst = bearer(world["analyst"])
    async with real_client(session) as c:
        opened = await c.post(f"{_V1}/workspaces/{world['ws'].workspace_id}/decisions", headers=analyst, json={
            "question": _FORGED, "domain_owner": _FORGED[:200], "actor": {"name": _FORGED[:200]},
            "channel": "workshop"})
        path = f"/decisions/{opened.json()['decision_id']}"
        for act, body in (("proposals", {"hypothesis": f"# {_FORGED}"}), ("comments", {"text": _FORGED}),
                          ("evidence", {"kind": "note", "ref_text": _FORGED})):
            assert (await c.post(f"{_V1}{path}/{act}", headers=analyst, json=body)).status_code == 200
    text = (await _get(session, world["auditor"], f"{path}/export")).text
    assert len(re.findall(r"^- \*\*Event ", text, re.MULTILINE)) == 4
    assert [line for line in text.splitlines() if line.startswith("## ") and "Signed off" in line
            and not line.startswith("## 1. Agreed")] == []
    assert "<b>" not in text.replace("\\<b\\>", "") and "](" not in text.replace("\\](", "")
    assert not re.search("[\u2028\u202e]", text)
    # JSON carries it exactly as entered.
    [d] = (await _get(session, world["auditor"], f"{path}/export", format="json")).json()["decisions"]
    assert d["question"] == _FORGED and d["events"][2]["payload"]["text"] == _FORGED


async def test_negative_control_unescaped_text_adds_an_event(session, world, monkeypatch) -> None:
    monkeypatch.setattr(decision_export, "_text", str)
    analyst = bearer(world["analyst"])
    async with real_client(session) as c:
        await c.post(f"{_V1}/decisions/{_id('d2')}/comments", headers=analyst, json={"text": _FORGED})
    text = (await _get(session, world["auditor"], f"/decisions/{_id('d2')}/export")).text
    assert len(re.findall(r"^- \*\*Event ", text, re.MULTILINE)) == 3, "two events, and one that never happened"


# ---------------------------------------------------------------------------
# Who may export
# ---------------------------------------------------------------------------
def _urls(w: dict[str, Any]) -> list[str]:
    return [f"{_V1}/decisions/{_id('d3')}/export", f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions/export",
            f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions/export?scope=open"]


async def test_every_member_may_export_and_nobody_else(session, world) -> None:
    async with real_client(session) as c:
        for url in _urls(world):
            for who in ("auditor", "analyst", "finance", "owner"):
                assert (await c.get(url, headers=bearer(world[who]))).status_code == 200, (url, who)
            refused = await c.get(url, headers=bearer(world["outsider"]))
            assert refused.status_code == 403 and "Riverbend" not in refused.text, url
            assert (await c.get(url)).status_code == 401, url


async def test_a_member_who_is_removed_can_no_longer_export(session, world) -> None:
    async with real_client(session) as c:
        url = _urls(world)[1]
        assert (await c.get(url, headers=bearer(world["auditor"]))).status_code == 200
        gone = await session.execute(delete(WorkspaceMember).where(
            WorkspaceMember.workspace_id == world["ws"].workspace_id,
            WorkspaceMember.user_id == world["auditor"].user_id))
        assert gone.rowcount == 1
        await session.commit()
        assert (await c.get(url, headers=bearer(world["auditor"]))).status_code == 403


async def test_a_key_exports_its_own_workspace_only(session, world) -> None:
    async def key(who: str, ws: Any) -> dict[str, str]:
        minted = await c.post(f"{_V1}/auth/api-keys", headers=bearer(world[who]), json={
            "name": "export", "workspace_id": str(ws.workspace_id), "role_cap": "VIEWER"})
        assert minted.status_code == 201, minted.text
        return {"X-API-Key": minted.json()["api_key"]}

    async with real_client(session) as c:
        own, other = await key("owner", world["ws"]), await key("outsider", world["other"])
        for url in _urls(world):
            assert (await c.get(url, headers=own)).status_code == 200, url
            assert (await c.get(url, headers=other)).status_code == 403, url


def _guard(annotated: Any) -> Any:
    return get_args(annotated)[1].dependency


async def test_negative_control_without_the_role_check_an_outsider_exports(session, world) -> None:
    """The routes' own guards replaced by plain lookups, so the refusal above is theirs alone."""
    async def decision(decision_id: uuid.UUID) -> Decision:
        return await session.get_one(Decision, decision_id)

    async def workspace(workspace_id: uuid.UUID) -> Workspace:
        return await session.get_one(Workspace, workspace_id)

    async with real_client(session, {_guard(routes.DecisionViewer): decision,
                                     _guard(routes.WorkspaceViewer): workspace}) as c:
        for url in _urls(world):
            assert (await c.get(url, headers=bearer(world["outsider"]))).status_code == 200, url


@pytest.mark.parametrize("query", ["format=pdf", "scope=settled"])
async def test_an_unknown_format_or_scope_is_refused(session, world, query) -> None:
    async with real_client(session) as c:
        url = f"{_V1}/workspaces/{world['ws'].workspace_id}/decisions/export?{query}"
        assert (await c.get(url, headers=bearer(world["auditor"]))).status_code == 422
