"""What renaming a mapped model does to the mapping's approval, by test.

A mapping document's approval covers the document's version and a fingerprint
of each model's schema content; a model's title is not schema content. So a
retitle of either model is expected to leave an approved mapping approved
(its document view says ``approved`` with nothing lapsed) and its export
final, while it still makes a new model version, which lapses the model's
own approval.

Each case has a negative control that compares model version numbers instead
of fingerprints: the retitle then lapses the mapping, naming the model, which
shows the tests can see a lapse when there is one.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import mapping_store as store
from tests import test_mapping_approval as approval_tests
from tests._real_auth import bearer, real_client
from tests.test_mapping_approval import (
    _V1,
    _approve,
    _complete,
    _export,
    _id,
    _model_version,
    _ok,
)

# The same database and people as the approval tests (pytest fixtures).
session = approval_tests.session
world = approval_tests.world

NEW_TITLE = "Renamed by a retitle"


async def _retitle(session: AsyncSession, w: dict[str, Any], side: str) -> dict[str, Any]:
    """Approve a complete mapping, then retitle its ``side`` model
    (``source`` or ``target``). Returns what was observed before and after."""
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)
        before = {
            "document": (await _ok(await c.get(f"{_V1}/mappings/{ids['document']}",
                                               headers=bearer(w["member"])), 200))["document"],
            "export": await _export(c, w, ids["document"]),
            "model_version": await _model_version(session, ids[side]),
        }
        await _ok(await c.patch(f"{_V1}/model/{ids[side]}", headers=bearer(w["author"]),
                                json={"title": NEW_TITLE}), 200)
        after = {
            "document": (await _ok(await c.get(f"{_V1}/mappings/{ids['document']}",
                                               headers=bearer(w["member"])), 200))["document"],
            "export": await _export(c, w, ids["document"]),
            "model_version": await _model_version(session, ids[side]),
            "title": (await session.execute(text("SELECT title FROM data_models WHERE model_id = :m"),
                                            {"m": _id(session, ids[side])})).scalar_one(),
        }
    # Preconditions: approved and final before; the retitle really happened
    # and made a new model version (which lapses that model's own approval).
    assert (before["document"]["status"], before["export"]["approval"]["label"]) == ("approved", "final")
    assert after["title"] == NEW_TITLE
    assert after["model_version"] == before["model_version"] + 1
    return {"before": before, "after": after}


def _still_approved(observed: dict[str, Any]) -> None:
    document, approval = observed["after"]["document"], observed["after"]["export"]["approval"]
    assert (document["status"], document["approved_by_email"], document["approval_lapsed"]) == (
        "approved", "approver@example.com", [])
    assert (approval["label"], approval["final"], approval["lapsed"]) == ("final", True, [])
    assert json.loads(observed["after"]["export"]["content"])["document"]["status"] == "approved"


def _lapsed_naming(observed: dict[str, Any], side: str) -> None:
    document, approval = observed["after"]["document"], observed["after"]["export"]["approval"]
    reason = f"{side} model schema changed"
    assert (document["status"], document["approval_lapsed"]) == ("draft", [reason])
    assert approval["label"] == f"draft: mapping document approval lapsed ({reason})"


def _compare_versions(monkeypatch: Any) -> None:
    def version_number(row: Any, model: Any) -> str | None:
        return None if row is None else str(row.version_number)

    monkeypatch.setattr(store, "model_state", version_number)


async def test_a_target_retitle_leaves_the_mapping_approved_and_final(session, world) -> None:
    _still_approved(await _retitle(session, world, "target"))


async def test_negative_control_comparing_versions_a_target_retitle_lapses_the_mapping(session, world,
                                                                                      monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed_naming(await _retitle(session, world, "target"), "target")


async def test_a_source_retitle_leaves_the_mapping_approved_and_final(session, world) -> None:
    _still_approved(await _retitle(session, world, "source"))


async def test_negative_control_comparing_versions_a_source_retitle_lapses_the_mapping(session, world,
                                                                                      monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed_naming(await _retitle(session, world, "source"), "source")


async def test_what_a_target_retitle_changes_in_the_mapping_export(session, world) -> None:
    """Observation, not design: the export heading names the target model by
    its current title, so the approved export's text changes with a retitle,
    while the source title is the snapshot taken when the document was made."""
    observed = await _retitle(session, world, "target")
    before = json.loads(observed["before"]["export"]["content"])["document"]
    after = json.loads(observed["after"]["export"]["content"])["document"]
    changed = sorted(k for k in after if after[k] != before.get(k))
    assert changed == ["target_title"] and after["target_title"] == NEW_TITLE
