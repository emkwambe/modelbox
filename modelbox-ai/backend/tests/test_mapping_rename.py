"""What renaming, and other changes that are not schema content, do to an approved mapping.

A mapping document's approval covers the document's version and a fingerprint
of each model's schema content (tables, columns, types, keys and
constraints). A model's title, target dialect and descriptions are not schema
content. So each change below makes a new model version, which lapses that
model's own approval, and leaves an approved mapping approved (its document
view says ``approved`` with nothing lapsed) and its export final:

* a retitle of the target model, and of the source model;
* a description-only save of the source model's graph;
* a retitle and a dialect change in one PATCH;
* and after the source model is deleted, which does lapse the mapping, a
  retitle of the target adds nothing to the lapse.

Each has a negative control that compares model version numbers instead of
fingerprints: the change then lapses the mapping, naming the model, which
shows the tests can see a lapse when there is one.

An approved export names both models by the titles they had when it was
approved, and notes a model retitled since. Its negative control reads the
titles live.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from httpx import AsyncClient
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

Change = Callable[[AsyncClient, dict[str, Any], dict[str, str]], Awaitable[None]]


async def _title(session: AsyncSession, model: str) -> str:
    return str((await session.execute(text("SELECT title FROM data_models WHERE model_id = :m"),
                                      {"m": _id(session, model)})).scalar_one())


async def _observe(session: AsyncSession, w: dict[str, Any], side: str, change: Change) -> dict[str, Any]:
    """Approve a complete mapping, apply ``change`` (which acts on the
    ``side`` model), and return the document view and JSON export before and
    after, with that model's version before and after."""
    async with real_client(session) as c:
        ids = await _complete(c, w)
        await _ok(await _approve(c, w, "approver", ids["document"]), 200)

        async def snapshot() -> dict[str, Any]:
            report = await _ok(await c.get(f"{_V1}/mappings/{ids['document']}", headers=bearer(w["member"])), 200)
            exported = await _export(c, w, ids["document"])
            return {"document": report["document"], "export": exported,
                    "content": json.loads(exported["content"])["document"]}

        before = {**await snapshot(), "model_version": await _model_version(session, ids[side])}
        await change(c, w, ids)
        after = await snapshot()
    assert (before["document"]["status"], before["export"]["approval"]["label"]) == ("approved", "final"), \
        "precondition: approved and final before the change"
    return {"ids": ids, "before": before, "after": after}


def _still_approved(observed: dict[str, Any]) -> None:
    document, approval = observed["after"]["document"], observed["after"]["export"]["approval"]
    assert (document["status"], document["approved_by_email"], document["approval_lapsed"]) == (
        "approved", "approver@example.com", [])
    assert (approval["label"], approval["final"], approval["lapsed"]) == ("final", True, [])
    assert observed["after"]["content"]["status"] == "approved"


def _lapsed(observed: dict[str, Any], *reasons: str) -> None:
    document, approval = observed["after"]["document"], observed["after"]["export"]["approval"]
    assert (document["status"], document["approval_lapsed"]) == ("draft", list(reasons))
    assert approval["label"] == f"draft: mapping document approval lapsed ({', '.join(reasons)})"


def _compare_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    def version_number(row: Any, model: Any) -> str | None:
        return None if row is None else str(row.version_number)

    monkeypatch.setattr(store, "model_state", version_number)


# ---------------------------------------------------------------------------
# A retitle of either model
# ---------------------------------------------------------------------------
async def _retitle(session: AsyncSession, w: dict[str, Any], side: str) -> dict[str, Any]:
    async def change(c: AsyncClient, w: dict[str, Any], ids: dict[str, str]) -> None:
        await _ok(await c.patch(f"{_V1}/model/{ids[side]}", headers=bearer(w["author"]),
                                json={"title": NEW_TITLE}), 200)

    observed = await _observe(session, w, side, change)
    # The retitle happened and made a new model version.
    assert await _title(session, observed["ids"][side]) == NEW_TITLE
    assert await _model_version(session, observed["ids"][side]) == observed["before"]["model_version"] + 1
    return observed


async def test_a_target_retitle_leaves_the_mapping_approved_and_final(session, world) -> None:
    _still_approved(await _retitle(session, world, "target"))


async def test_negative_control_comparing_versions_a_target_retitle_lapses_the_mapping(session, world,
                                                                                      monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed(await _retitle(session, world, "target"), "target model schema changed")


async def test_a_source_retitle_leaves_the_mapping_approved_and_final(session, world) -> None:
    _still_approved(await _retitle(session, world, "source"))


async def test_negative_control_comparing_versions_a_source_retitle_lapses_the_mapping(session, world,
                                                                                      monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed(await _retitle(session, world, "source"), "source model schema changed")


# ---------------------------------------------------------------------------
# A description-only graph save
# ---------------------------------------------------------------------------
DESCRIPTION = "The order's identifier in the shop."


async def _describe(session: AsyncSession, w: dict[str, Any]) -> dict[str, Any]:
    """Save the source model's graph with one column description added and nothing else changed."""
    async def change(c: AsyncClient, w: dict[str, Any], ids: dict[str, str]) -> None:
        model = await _ok(await c.get(f"{_V1}/model/{ids['source']}", headers=bearer(w["author"])), 200)
        model["entities"][0]["columns"][0]["description"] = DESCRIPTION
        await _ok(await c.put(f"{_V1}/model/{ids['source']}/graph", headers=bearer(w["author"]),
                              json={"entities": model["entities"], "relationships": model["relationships"]}), 200)
        saved = await _ok(await c.get(f"{_V1}/model/{ids['source']}", headers=bearer(w["author"])), 200)
        assert saved["entities"][0]["columns"][0]["description"] == DESCRIPTION, "the description was saved"

    observed = await _observe(session, w, "source", change)
    assert await _model_version(session, observed["ids"]["source"]) == observed["before"]["model_version"] + 1
    return observed


async def test_a_description_only_graph_save_leaves_the_mapping_approved(session, world) -> None:
    _still_approved(await _describe(session, world))


async def test_negative_control_comparing_versions_a_description_save_lapses_the_mapping(session, world,
                                                                                        monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed(await _describe(session, world), "source model schema changed")


# ---------------------------------------------------------------------------
# A retitle and a dialect change in one PATCH
# ---------------------------------------------------------------------------
async def _retitle_and_dialect(session: AsyncSession, w: dict[str, Any]) -> dict[str, Any]:
    async def change(c: AsyncClient, w: dict[str, Any], ids: dict[str, str]) -> None:
        await _ok(await c.patch(f"{_V1}/model/{ids['target']}", headers=bearer(w["author"]),
                                json={"title": NEW_TITLE, "target_dialect": "snowflake"}), 200)

    observed = await _observe(session, w, "target", change)
    target = observed["ids"]["target"]
    assert await _title(session, target) == NEW_TITLE
    dialect = (await session.execute(text("SELECT target_dialect FROM data_models WHERE model_id = :m"),
                                     {"m": _id(session, target)})).scalar_one()
    assert dialect == "snowflake"
    assert await _model_version(session, target) == observed["before"]["model_version"] + 1, "one new version"
    return observed


async def test_a_retitle_and_dialect_change_together_leave_the_mapping_approved(session, world) -> None:
    _still_approved(await _retitle_and_dialect(session, world))


async def test_negative_control_comparing_versions_the_combined_change_lapses_the_mapping(session, world,
                                                                                         monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed(await _retitle_and_dialect(session, world), "target model schema changed")


# ---------------------------------------------------------------------------
# A retitle after the source model is deleted
# ---------------------------------------------------------------------------
async def _retitle_after_source_deleted(session: AsyncSession, w: dict[str, Any]) -> dict[str, Any]:
    async def change(c: AsyncClient, w: dict[str, Any], ids: dict[str, str]) -> None:
        await _ok(await c.delete(f"{_V1}/model/{ids['source']}", headers=bearer(w["author"])), 204)
        await _ok(await c.patch(f"{_V1}/model/{ids['target']}", headers=bearer(w["author"]),
                                json={"title": NEW_TITLE}), 200)

    observed = await _observe(session, w, "target", change)
    # The source model's row is gone. (PostgreSQL also sets the document's
    # source_model_id to NULL; the SQLite test database does not enforce
    # foreign keys, so there the id stays, pointing at nothing. The lapse
    # does not depend on it: it looks the model up and finds none.)
    gone = (await session.execute(text("SELECT count(*) FROM data_models WHERE model_id = :m"),
                                  {"m": _id(session, observed["ids"]["source"])})).scalar_one()
    assert gone == 0, "the source model is gone"
    assert await _title(session, observed["ids"]["target"]) == NEW_TITLE
    return observed


async def test_after_the_source_is_deleted_only_the_deletion_lapses_the_mapping(session, world) -> None:
    observed = await _retitle_after_source_deleted(session, world)
    _lapsed(observed, "source model deleted")


async def test_negative_control_comparing_versions_the_retitle_is_named_too(session, world, monkeypatch) -> None:
    _compare_versions(monkeypatch)
    _lapsed(await _retitle_after_source_deleted(session, world), "target model schema changed",
            "source model deleted")


# ---------------------------------------------------------------------------
# An approved export keeps the titles it was approved with
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("side", ["target", "source"])
async def test_an_approved_export_keeps_the_approved_titles_and_notes_a_retitle(session, world, side) -> None:
    observed = await _retitle(session, world, side)
    _still_approved(observed)
    before, after = observed["before"]["content"], observed["after"]["content"]
    approved = before[f"{side}_title"]
    assert approved != NEW_TITLE, "precondition: the model had another title when approved"
    other = "source" if side == "target" else "target"
    assert (after[f"{side}_title"], after[f"{other}_title"]) == (approved, before[f"{other}_title"])
    assert after["since_retitled"] == {side: NEW_TITLE}
    # Every format states the heading line; Markdown shows it as written.
    async with real_client(session) as c:
        exported = await _export(c, world, observed["ids"]["document"], "markdown")
    assert f"{approved} ({side} model since retitled to {NEW_TITLE})" in exported["content"]


async def test_negative_control_reading_the_titles_live_names_the_new_title(session, world, monkeypatch) -> None:
    monkeypatch.setattr(store, "approved_titles", lambda standing: None)
    observed = await _retitle(session, world, "target")
    after = observed["after"]["content"]
    assert (after["target_title"], after["since_retitled"]) == (NEW_TITLE, {})
