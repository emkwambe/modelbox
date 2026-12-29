"""Why a mapping's approval lapsed: which column changed, what about it, and when.

An approval records what it covered: the document's version, a fingerprint of
each model's schema, and the schema content behind each fingerprint. Whether it
still holds is :func:`app.services.mapping_store.standing_of`'s to say; this
module only explains a lapse that function has already found, so nothing here
can lapse an approval or restore one.

**When** is answered only from records. A decision on the document has its own
time. A change to a model is dated by the audit event of the save that made it,
which carries the saved schema's fingerprint: the date is that of the first
save since the schema last matched the approval. If a save in between left no
such event (one made by an earlier release, or an event that could not be
written), the date is not known and is left out.
"""

from __future__ import annotations

import datetime
import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import AuditEvent, DataModel, MappingDecision
from app.schemas.data_model import SynthesizedModel
from app.services import mapping_store as store
from app.services.attestation import read_model

Side = Literal["document", "source", "target"]

#: Each part of a column an approval covers, as a reader would name it.
_COLUMN_WORDS = {
    "data_type": "type", "is_nullable": "nullability", "is_primary_key": "primary key", "is_unique": "uniqueness",
    "is_foreign_key": "foreign key", "references": "reference", "default_value": "default",
    "check_expression": "check", "identity": "identity", "computed_expression": "computed expression",
    "computed_persisted": "computed column storage",
}
_ENTITY_WORDS = {"entity_type": "kind of table", "primary_key": "primary key",
                 "unique_constraints": "unique constraints", "check_constraints": "check constraints"}
_DECISION_WORDS = {
    "accepted": "was mapped, from a proposal", "edited": "was mapped, from an edited proposal",
    "authored": "was mapped", "declared_unmapped": "was declared unmapped", "changed": "changed mapping",
    "removed": "lost its mapping", "rejected": "had a proposal rejected",
}

#: Why such a lapse names the model and not the column.
ONLY_A_FINGERPRINT = (
    ". Which column is not known: this approval was given on v1.14.2 or earlier, which kept a fingerprint "
    "of each model and not its content"
)


@dataclass(frozen=True)
class Change:
    """One thing that differs from what was approved."""

    side: Side
    #: What changed, as a reader names it: ``orders.total``.
    element: str
    #: The rest of the sentence: ``changed type (NUMERIC(10, 2) to INT)``.
    what: str
    entity: str | None = None
    column: str | None = None


@dataclass(frozen=True)
class Lapse:
    approved_by: str
    approved_at: datetime.datetime
    changes: tuple[Change, ...]
    #: What moved without a record of its detail, in ``Standing.lapsed``'s words,
    #: and why there is no such record when that is known.
    unexplained: tuple[str, ...]
    #: When the mapping returned to draft, and who made that change, if known.
    returned_at: datetime.datetime | None
    returned_by: str | None


async def saved_schema(session: AsyncSession, model_id: uuid.UUID) -> str | None:
    """The saved schema's fingerprint, for the audit event of the save."""
    model = await read_model(session, model_id)
    return store.schema_fingerprint(model) if model is not None else None


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------
def _joined(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _column_part(name: str, then: Any, now: Any) -> str:
    word = _COLUMN_WORDS.get(name, name)
    if name == "data_type":
        return f"{word} ({then} to {now})"
    if name == "is_nullable":
        return f"{word} ({'nullable' if then else 'NOT NULL'} to {'nullable' if now else 'NOT NULL'})"
    return word


def _changed(then: Mapping[str, Any], now: Mapping[str, Any], names: Sequence[str]) -> list[str]:
    return [name for name in names if then.get(name) != now.get(name)]


def schema_changes(side: Side, then: Mapping[str, Any], now: Mapping[str, Any]) -> list[Change]:
    """How ``now`` differs from ``then``, both :func:`mapping_store.schema_content`.

    Columns come first: they are what a mapping names. A renamed column is one
    removed and one added, as in a drift report.
    """
    columns: list[Change] = []
    tables: list[Change] = []
    old = {e["entity_name"]: e for e in then["entities"]}
    new = {e["entity_name"]: e for e in now["entities"]}
    for name in sorted(old.keys() | new.keys()):
        if name not in new or name not in old:
            tables.append(Change(side, name, "was removed" if name not in new else "was added", name))
            continue
        before = {c["name"]: c for c in old[name]["columns"]}
        after = {c["name"]: c for c in new[name]["columns"]}
        for column in sorted(before.keys() | after.keys()):
            element = f"{name}.{column}"
            if column not in after or column not in before:
                what = "was removed" if column not in after else "was added"
                columns.append(Change(side, element, what, name, column))
                continue
            parts = [_column_part(f, before[column].get(f), after[column].get(f))
                     for f in _changed(before[column], after[column], list(_COLUMN_WORDS))]
            if parts:
                columns.append(Change(side, element, f"changed {_joined(parts)}", name, column))
        parts = [_ENTITY_WORDS[f] for f in _changed(old[name], new[name], list(_ENTITY_WORDS))]
        if parts:
            tables.append(Change(side, name, f"changed {_joined(parts)}", name))
    return columns + tables + _relationship_changes(side, then["relationships"], now["relationships"])


def _relationship_changes(side: Side, then: Sequence[Mapping[str, Any]],
                          now: Sequence[Mapping[str, Any]]) -> list[Change]:
    def by_content(rows: Sequence[Mapping[str, Any]]) -> dict[str, tuple[str, str]]:
        return {json.dumps(r, sort_keys=True): (r["from_ref"], r["to_ref"]) for r in rows}

    old, new = by_content(then), by_content(now)
    gone = {pair for content, pair in old.items() if content not in new}
    came = {pair for content, pair in new.items() if content not in old}
    return [Change(side, f"the relationship from {pair[0]} to {pair[1]}",
                   "changed" if pair in gone and pair in came else "was removed" if pair in gone else "was added",
                   pair[0])
            for pair in sorted(gone | came)]


def _document_changes(after: Sequence[MappingDecision]) -> list[Change]:
    changes: list[Change] = []
    for row in after:
        target = row.evidence.get("target") or {}
        entity, column = target.get("entity"), target.get("column")
        change = Change("document", f"{entity}.{column}", _DECISION_WORDS.get(row.decision, row.decision),
                        entity, column)
        if entity and column and change not in changes:
            changes.append(change)
    return changes


# ---------------------------------------------------------------------------
# When
# ---------------------------------------------------------------------------
_When = tuple[datetime.datetime, str | None]


def _aware(value: datetime.datetime) -> datetime.datetime:
    """SQLite returns a naive time, which is UTC."""
    return value if value.tzinfo else value.replace(tzinfo=datetime.UTC)


def _decisions_since(rows: Sequence[MappingDecision], approval: MappingDecision) -> list[MappingDecision]:
    """The decisions made after ``approval``, by the document version each one
    made. One recorded before that was kept is placed by its time."""
    covered = approval.evidence["covers"]["document"]
    found = []
    for row in rows:
        if row.decision == "document_approved":
            continue
        version = row.evidence.get("document_version")
        later = version > covered if version is not None else row.decided_at > approval.decided_at
        if later:
            found.append(row)
    return sorted(found, key=lambda r: (r.evidence.get("document_version") or 0, _aware(r.decided_at)))


async def _left_approved_schema(session: AsyncSession, model: DataModel, approved: str,
                                since_version: int) -> _When | None:
    """The save that took ``model`` away from the ``approved`` fingerprint, or
    None when the records do not say."""
    events = (await session.execute(select(AuditEvent).where(
        AuditEvent.action == "MODEL_UPDATED", AuditEvent.outcome == "SUCCESS", AuditEvent.resource_type == "model",
        AuditEvent.resource_id == str(model.model_id)).order_by(AuditEvent.occurred_at))).scalars()
    # The last event of a version: a save whose transaction then failed left an
    # event too, and the save that made the version came after it.
    by_version = {(e.detail or {}).get("version"): e for e in events}
    left: AuditEvent | None = None
    known = True
    for version in range(since_version + 1, model.version_number + 1):
        event = by_version.get(version)
        detail = (event.detail or {}) if event is not None else {}
        if event is not None and "graph" not in detail.get("fields", ["graph"]):
            continue  # a title or a dialect: the schema is as it was
        saved = detail.get("schema")
        if event is None or saved is None:
            known = False
        elif saved == approved:
            left, known = None, True
        elif left is None:
            left = event
    return (_aware(left.occurred_at), left.actor_email) if known and left is not None else None


# ---------------------------------------------------------------------------
# The explanation
# ---------------------------------------------------------------------------
async def explain(session: AsyncSession, loaded: store.Loaded, standing: store.Standing) -> Lapse | None:
    """Why ``standing``'s approval no longer holds, or None while it does or
    when there has never been one."""
    approval = standing.approval
    if approval is None or not standing.lapsed:
        return None
    then, now = approval.evidence["covers"], store.covered(loaded)
    schemas = approval.evidence.get("schemas") or {}
    versions = approval.evidence.get("model_versions") or {}
    changes: list[Change] = []
    unexplained: list[str] = []
    times: list[_When | None] = []

    if now["document"] != then["document"]:
        after = _decisions_since(await store.decisions(session, loaded.document.document_id), approval)
        found = _document_changes(after)
        changes += found
        if not found:
            unexplained.append(f"document moved from version {then['document']} to {now['document']}")
        times.append((_aware(after[0].decided_at), after[0].decided_by_email) if after else None)

    sides: tuple[tuple[Side, SynthesizedModel | None, DataModel | None], ...] = (
        ("target", loaded.target, loaded.target_row), ("source", loaded.source, loaded.source_row))
    for side, model, row in sides:
        if now[side] == then[side]:
            continue
        if model is None or row is None or now[side] is None:
            unexplained.append(f"{side} model deleted")
            times.append(None)
            continue
        found = schema_changes(side, schemas[side], store.schema_content(model)) if schemas.get(side) else []
        changes += found
        if not schemas.get(side):
            unexplained.append(f"{side} model schema changed{ONLY_A_FINGERPRINT}")
        elif not found:
            unexplained.append(f"{side} model schema changed")
        since = versions.get(side)
        times.append(await _left_approved_schema(session, row, str(then[side]), since) if since else None)

    # The earliest of them returned it to draft; one unknown could be earlier.
    known = [t for t in times if t is not None]
    first = min(known, key=lambda t: t[0]) if known and len(known) == len(times) else None
    return Lapse(approved_by=approval.decided_by_email, approved_at=_aware(approval.decided_at),
                 changes=tuple(changes), unexplained=tuple(unexplained),
                 returned_at=first[0] if first else None, returned_by=first[1] if first else None)
