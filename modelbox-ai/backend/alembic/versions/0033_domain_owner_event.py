"""A decision's domain owner can change: the ``domain_owner_changed`` event.

Until this revision a decision's domain owner was set when it was opened and
never again, so a decision opened without one could only gain one by being
superseded, which turns a correction of who owns the question into a new
decision. This revision adds one event kind, ``domain_owner_changed``, by
widening ``ck_decision_events_kind``. Additive: no table, column, grant or
trigger changes, and the audit vocabulary is unchanged (the event is audited as
``DECISION_CHANGED``, like reassigning).

An AI actor still cannot use the new kind: ``ck_decision_events_ai_proposes``
lists the kinds an AI may use, and this is not one of them.

**Downgrade** keeps the wider CHECK. Narrowing it would fail once any row of
the new kind exists, and ``decision_events`` is append-only, so such a row can
never be removed; the previous release never writes the kind and reads the
table only as history. A re-upgrade drops and recreates the same CHECK, so it
is idempotent.

Revision ID: 0033_domain_owner_event
Revises: 0032_decision_ledger
"""

from __future__ import annotations

from alembic import op

revision: str = "0033_domain_owner_event"
down_revision: str | None = "0032_decision_ledger"
branch_labels: str | None = None
depends_on: str | None = None

#: Frozen here, not imported: this migration must keep meaning what it meant.
EVENT_KINDS = (
    "opened", "proposed", "commented", "decided", "attested", "attestation_rejected", "signed_off",
    "blocking_changed", "assignee_changed", "elements_changed", "evidence_added", "evidence_withdrawn",
    "change_linked", "superseded", "domain_owner_changed",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.drop_constraint("ck_decision_events_kind", "decision_events", type_="check")
    op.create_check_constraint("ck_decision_events_kind", "decision_events", _in("kind", EVENT_KINDS))


def downgrade() -> None:
    # The wider CHECK stays, always: once a row of the new kind exists, a
    # narrower CHECK cannot be put back, and that row can never be deleted from
    # an append-only table. Keeping it either way means a downgrade does not
    # depend on what the database happens to hold.
    pass
