"""Two acts on one decision at the same time are taken one after the other.

Every act in :mod:`app.services.decision_store` locks the decision's row before
it looks at anything, so what it judges is what the other act left behind.

* The acts are found by their signature, not listed here: a new one that does
  not start with the lock fails.
* On PostgreSQL, two sessions race. The second waits for the first, then sees
  what the first did: a second answer to a question already decided is refused,
  and two comments take two places in the history.

Negative controls: an act that looks before it locks is named; and with the
lock replaced by a plain read, both answers land and both comments take the
same place.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import Decision, DecisionEvent
from app.services import decision_store as store
from app.services import separation
from tests._real_auth import make_user, make_workspace, sqlite_session
from tests._test_db import DATABASE_ENV

Act = Callable[..., Awaitable[Any]]


class _Locked(Exception):
    """Raised in place of taking the lock."""


def _acts() -> dict[str, Act]:
    """Every public function of the store that changes a decision that exists."""
    found = {}
    for name, function in inspect.getmembers(store, inspect.iscoroutinefunction):
        parameters = list(inspect.signature(function).parameters)
        if not name.startswith("_") and parameters[:3] == ["session", "decision", "recorder"]:
            found[name] = function
    return found


async def _locks_first(act: Act) -> bool:
    """Whether the act reaches for the lock before it reads anything it was given."""
    required = [p for p in inspect.signature(act).parameters.values()
                if p.default is p.empty and p.kind is p.POSITIONAL_OR_KEYWORD]
    try:
        # Nothing here can be read: only the lock may be reached.
        await act(*[None] * len(required))
    except _Locked:
        return True
    except (AttributeError, TypeError):
        return False
    return False


async def _locked(*_: Any) -> Decision:
    raise _Locked


def test_the_acts_are_found() -> None:
    """Fixture sanity: a search that finds nothing would pass everything below."""
    assert {"propose", "comment", "decide", "attest", "reject_attestation", "sign_off", "unblock", "supersede",
            "add_evidence", "withdraw_evidence", "change_domain_owner", "link_change"} <= set(_acts())


@pytest.mark.parametrize("name", sorted(_acts()))
async def test_every_act_takes_the_lock_before_it_looks(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(separation, "lock", _locked)
    assert await _locks_first(_acts()[name]), f"{name} reads the decision before it locks it"


async def test_negative_control_an_act_that_looks_first_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    async def looks_first(session: AsyncSession, decision: Decision, recorder: store.Recorder) -> None:
        store.check_live(decision)
        await separation.lock(session, decision)

    monkeypatch.setattr(separation, "lock", _locked)
    assert not await _locks_first(looks_first)


# ---------------------------------------------------------------------------
# The race (PostgreSQL: SQLite has no row locks)
# ---------------------------------------------------------------------------
_POSTGRES = pytest.mark.skipif(not os.environ.get(DATABASE_ENV),
                               reason="row locks need PostgreSQL; the CI job 'Backend Pytest (Postgres)' runs this")


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


async def _race(session: AsyncSession, act: Callable[[AsyncSession, Decision, store.Recorder, uuid.UUID],
                                                     Awaitable[Any]]) -> tuple[str | None, bool, list[DecisionEvent]]:
    """Two members do ``act`` to one proposed decision, the first holding its
    transaction open while the second starts. Returns the second's refusal, if
    any, whether it waited, and the history afterwards."""
    one, two = await make_user(session, "one@example.com"), await make_user(session, "two@example.com")
    workspace = await make_workspace(session, "W", {one: "MEMBER", two: "MEMBER"})
    first_by, second_by = (store.Recorder(u.user_id, u.email) for u in (one, two))
    decision = await store.open_decision(session, workspace.workspace_id, "What is an order?", first_by)
    proposal = await store.propose(session, decision, first_by, "one row per order")
    await session.commit()
    decision_id, accepts = decision.decision_id, proposal.event_id

    maker = session.info["maker"]
    refusal = None
    async with maker() as a, maker() as b:
        first, second = await a.get(Decision, decision_id), await b.get(Decision, decision_id)
        assert first is not None and second is not None
        await act(a, first, first_by, accepts)
        task = asyncio.create_task(act(b, second, second_by, accepts))  # type: ignore[arg-type]
        await asyncio.sleep(0.5)
        waited = not task.done()
        await a.commit()
        try:
            await task
            await b.commit()
        except store.Refused as exc:
            refusal = str(exc)
            await b.rollback()
    async with maker() as check:
        events = list((await check.execute(select(DecisionEvent).where(
            DecisionEvent.decision_id == decision_id))).scalars())
    return refusal, waited, events


async def _decide(s: AsyncSession, decision: Decision, who: store.Recorder, accepts: uuid.UUID) -> None:
    await store.decide(s, decision, who, accepts)


async def _comment(s: AsyncSession, decision: Decision, who: store.Recorder, _: uuid.UUID) -> None:
    await store.comment(s, decision, who, "seen")


async def _read_only(s: AsyncSession, decision: Decision) -> Decision:
    await s.flush()
    return decision


def _places(events: list[DecisionEvent]) -> list[int]:
    return sorted(e.payload[store.SEQ] for e in events)


@_POSTGRES
async def test_two_answers_at_once_leave_one_decision(session: AsyncSession) -> None:
    refusal, waited, events = await _race(session, _decide)
    assert waited, "the second answer waited for the first's row lock"
    assert refusal is not None and "this decision is decided" in refusal
    assert [e.kind for e in events].count("decided") == 1


@_POSTGRES
async def test_two_comments_at_once_take_two_places(session: AsyncSession) -> None:
    refusal, waited, events = await _race(session, _comment)
    assert (refusal, waited) == (None, True)
    assert _places(events) == [1, 2, 3, 4]


@_POSTGRES
async def test_negative_control_without_the_lock_both_answers_land(session: AsyncSession,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(separation, "lock", _read_only)
    refusal, _, events = await _race(session, _decide)
    assert refusal is None
    assert [e.kind for e in events].count("decided") == 2


@_POSTGRES
async def test_negative_control_without_the_lock_two_comments_share_a_place(session: AsyncSession,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(separation, "lock", _read_only)
    _, _, events = await _race(session, _comment)
    assert _places(events) == [1, 2, 3, 3]
