"""The decision ledger: decisions, what they govern, their history and evidence.

Sprint 10a Step 2 (owner decisions, H3, 2026-12-16). Additive: five new tables
and ten audit actions; no existing table changes.

* ``decisions``: each decision's current state (question, status, blocking
  flag, hypothesis, confidence, origin, assignee, domain owner). A projection
  of its events, written only by ``app.services.decision_store``.
* ``decision_elements``: the model elements a decision governs, by model id
  and by name and stable id, never by a foreign key to ``entity_columns``.
* ``decision_events``: every change to a decision, append-only. The one place
  a decision's history lives: actor, recorder, credential, channel, the
  attestation status, and the time.
* ``decision_evidence``: what a decision rests on, append-only. A withdrawal
  is an event, never a delete.
* ``separation_exceptions``: every recorded single-operator exception, for a
  decision or a mapping document's approval, append-only.

The three append-only tables are ledgers as ``mapping_decisions`` is: the
application role gets SELECT and INSERT only (``app.db_roles.LATER_LEDGERS``),
and triggers refuse UPDATE, DELETE and TRUNCATE for every role. They reference
what they are about by id with no foreign key, so they never block, and are
never cascaded by, a delete elsewhere. ``mapping_decisions`` itself is not
changed: it is referenced by id, never widened, because a released ledger's
column set is what 0030's adoption check compares.

Two CHECKs carry "the AI proposes, never decides": an ``ai`` actor may only
open, propose and comment (``ck_decision_events_ai_proposes``), and a decided
row must name its decided event (``ck_decisions_human_decides``).

**Downgrade** (owner, H3 decision 2): keeps all five tables, their triggers
and the wider audit CHECK, so a rollback loses nothing; the previous release
never reads them. A re-upgrade adopts each existing table after checking its
columns, and refuses a table of another shape rather than taking it over.

Revision ID: 0032_decision_ledger
Revises: 0031_suggestions
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from app.db_roles import APP_ROLE

revision: str = "0032_decision_ledger"
down_revision: str | None = "0031_suggestions"
branch_labels: str | None = None
depends_on: str | None = None

_BEFORE = (
    "AUTH_LOGIN", "AUTH_LOGIN_FAILED", "API_KEY_CREATED", "API_KEY_REVOKED", "MEMBER_ADDED",
    "MODEL_CREATED", "MODEL_UPDATED", "MODEL_DELETED", "MODEL_APPROVED", "USER_PROVISIONED",
    "USER_DEPROVISIONED", "ARTIFACT_GENERATED", "APPLIANCE_OWNER_DESIGNATED", "FIELD_STATUS_CHANGED",
    "CLASSIFICATION_CHANGED", "MEMBER_ROLE_CHANGED", "MEMBER_REMOVED", "MAPPING_DOCUMENT_CREATED",
    "MAPPING_DOCUMENT_DELETED", "MAPPING_DECIDED", "SUGGESTION_DECIDED",
)
_AFTER = (
    *_BEFORE, "DECISION_OPENED", "DECISION_PROPOSED", "DECISION_COMMENTED", "DECISION_RECORDED",
    "DECISION_ATTESTED", "DECISION_ATTESTATION_REJECTED", "DECISION_SIGNED_OFF", "DECISION_CHANGED",
    "DECISION_SUPERSEDED", "SEPARATION_EXCEPTION_RECORDED",
)

#: Frozen here, not imported: this migration must keep meaning what it meant.
EVENT_KINDS = (
    "opened", "proposed", "commented", "decided", "attested", "attestation_rejected", "signed_off",
    "blocking_changed", "assignee_changed", "elements_changed", "evidence_added", "evidence_withdrawn",
    "change_linked", "superseded",
)
CHANNELS = ("portal", "workshop", "email", "imported_document")
EVIDENCE_KINDS = ("mapping_decision", "audit_event", "model_suggestion", "model_element", "document", "note")
PORTAL_SELF = ("channel <> 'portal' OR actor_kind = 'ai' "
               "OR (actor_user_id IS NOT NULL AND actor_user_id = recorder_user_id)")

# One trigger function for this revision's three ledgers, not 0022's or 0030's:
# the tables and their triggers outlive a downgrade of this revision, and an
# earlier revision's downgrade drops its own function without CASCADE.
_APPEND_ONLY = "modelbox_decision_ledger_append_only"

_DECISIONS_COLUMNS = {
    "decision_id", "workspace_id", "question", "status", "blocking", "hypothesis", "confidence", "origin",
    "assignee_user_id", "domain_owner", "decided_event_id", "superseded_by", "created_by_user_id",
    "created_by_email", "created_at", "updated_at",
}
_ELEMENTS_COLUMNS = {
    "element_id", "decision_id", "model_id", "entity_name", "column_name", "column_stable_id", "relationship_ref",
}
_EVENTS_COLUMNS = {
    "event_id", "workspace_id", "decision_id", "kind", "refers_to_event_id", "actor_kind", "actor_user_id",
    "actor_email", "actor_name", "recorder_user_id", "recorder_email", "credential", "api_key_id", "channel",
    "attestation_status", "recorded_at", "occurred_on", "payload",
}
_EVIDENCE_COLUMNS = {
    "evidence_id", "workspace_id", "decision_id", "kind", "ref_id", "ref_text", "snapshot", "added_by_user_id",
    "added_by_email", "added_at",
}
_EXCEPTIONS_COLUMNS = {
    "exception_id", "workspace_id", "subject_kind", "subject_id", "approval_ref", "approver_user_id",
    "approver_email", "excluded", "eligible_count", "members_snapshot", "recorded_at",
}
LEDGERS = ("decision_events", "decision_evidence", "separation_exceptions")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _uuid_pk(name: str) -> sa.Column:
    return sa.Column(name, sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False)


def _create_decisions() -> None:
    op.create_table(
        "decisions",
        _uuid_pk("decision_id"),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.workspace_id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'open'"), nullable=False),
        sa.Column("blocking", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("origin", sa.String(16), server_default=sa.text("'person'"), nullable=False),
        sa.Column("assignee_user_id", sa.Uuid(), sa.ForeignKey("users.user_id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("domain_owner", sa.String(255), nullable=True),
        sa.Column("decided_event_id", sa.Uuid(), nullable=True),
        sa.Column("superseded_by", sa.Uuid(), sa.ForeignKey("decisions.decision_id"), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_email", sa.String(320), nullable=False),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint("status IN ('open', 'proposed', 'decided', 'superseded')", name="ck_decisions_status"),
        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
                           name="ck_decisions_confidence"),
        sa.CheckConstraint("origin IN ('person', 'ai')", name="ck_decisions_origin"),
        # Decided names its event; open and proposed have none; superseded
        # may have either. No status list here, so an unknown status is
        # refused by ck_decisions_status alone and each CHECK does work the
        # other does not.
        sa.CheckConstraint(
            "status = 'superseded' OR (status = 'decided') = (decided_event_id IS NOT NULL)",
            name="ck_decisions_human_decides"),
        sa.CheckConstraint("(status = 'superseded') = (superseded_by IS NOT NULL)", name="ck_decisions_superseded"),
    )
    op.create_index("ix_decisions_workspace_id", "decisions", ["workspace_id"])


def _create_elements() -> None:
    op.create_table(
        "decision_elements",
        _uuid_pk("element_id"),
        sa.Column("decision_id", sa.Uuid(), sa.ForeignKey("decisions.decision_id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("model_id", sa.Uuid(), sa.ForeignKey("data_models.model_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_name", sa.String(128), nullable=True),
        sa.Column("column_name", sa.String(128), nullable=True),
        sa.Column("column_stable_id", sa.Integer(), nullable=True),
        sa.Column("relationship_ref", sa.String(255), nullable=True),
        # A column belongs to an entity.
        sa.CheckConstraint("column_name IS NULL OR entity_name IS NOT NULL", name="ck_decision_elements_column"),
    )
    op.create_index("ix_decision_elements_decision_id", "decision_elements", ["decision_id"])
    op.create_index("ix_decision_elements_model_id", "decision_elements", ["model_id"])


def _create_events() -> None:
    op.create_table(
        "decision_events",
        _uuid_pk("event_id"),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("refers_to_event_id", sa.Uuid(), nullable=True),
        sa.Column("actor_kind", sa.String(16), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("actor_email", sa.String(320), nullable=True),
        sa.Column("actor_name", sa.String(255), nullable=True),
        sa.Column("recorder_user_id", sa.Uuid(), nullable=False),
        sa.Column("recorder_email", sa.String(320), nullable=False),
        sa.Column("credential", sa.String(16), nullable=False),
        sa.Column("api_key_id", sa.Uuid(), nullable=True),
        sa.Column("channel", sa.String(24), nullable=False),
        sa.Column("attestation_status", sa.String(16), nullable=True),
        _now("recorded_at"),
        sa.Column("occurred_on", sa.Date(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.CheckConstraint(_in("kind", EVENT_KINDS), name="ck_decision_events_kind"),
        sa.CheckConstraint(_in("channel", CHANNELS), name="ck_decision_events_channel"),
        sa.CheckConstraint("credential IN ('bearer', 'api_key')", name="ck_decision_events_credential"),
        sa.CheckConstraint(
            "(actor_kind = 'person' AND actor_user_id IS NOT NULL AND actor_email IS NOT NULL AND actor_name IS NULL) "
            "OR (actor_kind = 'named' AND actor_name IS NOT NULL AND actor_user_id IS NULL AND actor_email IS NULL) "
            "OR (actor_kind = 'ai' AND actor_user_id IS NULL AND actor_email IS NULL AND actor_name IS NULL)",
            name="ck_decision_events_actor"),
        sa.CheckConstraint("actor_kind <> 'ai' OR kind IN ('opened', 'proposed', 'commented')",
                           name="ck_decision_events_ai_proposes"),
        sa.CheckConstraint(
            "(kind IN ('decided', 'attested', 'attestation_rejected')) = (attestation_status IS NOT NULL) "
            "AND (kind <> 'decided' OR attestation_status IN ('recorded', 'attested')) "
            "AND (kind <> 'attested' OR attestation_status = 'attested') "
            "AND (kind <> 'attestation_rejected' OR attestation_status = 'rejected') "
            "AND (kind NOT IN ('attested', 'attestation_rejected') "
            "     OR (actor_kind = 'person' AND refers_to_event_id IS NOT NULL))",
            name="ck_decision_events_attestation"),
        sa.CheckConstraint("(credential = 'api_key') = (api_key_id IS NOT NULL)", name="ck_decision_events_api_key"),
        # Owner decision: 'portal' means the actor entered it themself. The
        # IS NOT NULL is needed: a named actor has no user id, `NULL = x` is
        # NULL, and a CHECK passes on NULL.
        sa.CheckConstraint(PORTAL_SELF, name="ck_decision_events_portal_self"),
    )
    op.create_index("ix_decision_events_decision_id", "decision_events", ["decision_id"])


def _create_evidence() -> None:
    op.create_table(
        "decision_evidence",
        _uuid_pk("evidence_id"),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("ref_id", sa.Uuid(), nullable=True),
        sa.Column("ref_text", sa.Text(), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=True),
        sa.Column("added_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("added_by_email", sa.String(320), nullable=False),
        _now("added_at"),
        sa.CheckConstraint(_in("kind", EVIDENCE_KINDS), name="ck_decision_evidence_kind"),
        # A row reference by id; a document or note by its text.
        sa.CheckConstraint(
            "(kind IN ('document', 'note') AND ref_text IS NOT NULL) "
            "OR (kind NOT IN ('document', 'note') AND ref_id IS NOT NULL)",
            name="ck_decision_evidence_ref"),
        # A mutable row is cited with what was shown; an immutable one by id alone.
        sa.CheckConstraint(
            "(kind IN ('model_suggestion', 'model_element')) = (snapshot IS NOT NULL)",
            name="ck_decision_evidence_snapshot"),
    )
    op.create_index("ix_decision_evidence_decision_id", "decision_evidence", ["decision_id"])


def _create_exceptions() -> None:
    op.create_table(
        "separation_exceptions",
        _uuid_pk("exception_id"),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("subject_kind", sa.String(24), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("approval_ref", sa.Uuid(), nullable=False),
        sa.Column("approver_user_id", sa.Uuid(), nullable=False),
        sa.Column("approver_email", sa.String(320), nullable=False),
        sa.Column("excluded", sa.JSON(), nullable=False),
        sa.Column("eligible_count", sa.Integer(), nullable=False),
        sa.Column("members_snapshot", sa.JSON(), nullable=False),
        _now("recorded_at"),
        sa.CheckConstraint("subject_kind IN ('decision', 'mapping_document')",
                           name="ck_separation_exceptions_subject"),
        # An exception exists only when nobody else was eligible.
        sa.CheckConstraint("eligible_count = 0", name="ck_separation_exceptions_none_eligible"),
    )
    op.create_index("ix_separation_exceptions_subject", "separation_exceptions", ["subject_id"])


def _make_append_only(ledger: str) -> None:
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {ledger} FROM {APP_ROLE}, PUBLIC")
    op.execute(f"CREATE OR REPLACE TRIGGER {ledger}_append_only BEFORE UPDATE OR DELETE ON {ledger} "
               f"FOR EACH ROW EXECUTE FUNCTION {_APPEND_ONLY}()")
    op.execute(f"CREATE OR REPLACE TRIGGER {ledger}_no_truncate BEFORE TRUNCATE ON {ledger} "
               f"FOR EACH STATEMENT EXECUTE FUNCTION {_APPEND_ONLY}()")


def upgrade() -> None:
    # Every table is checked before any is created, so a mismatch on a later
    # one cannot leave the earlier ones half adopted.
    tables = (
        ("decisions", _DECISIONS_COLUMNS, _create_decisions),
        ("decision_elements", _ELEMENTS_COLUMNS, _create_elements),
        ("decision_events", _EVENTS_COLUMNS, _create_events),
        ("decision_evidence", _EVIDENCE_COLUMNS, _create_evidence),
        ("separation_exceptions", _EXCEPTIONS_COLUMNS, _create_exceptions),
    )
    inspector = sa.inspect(op.get_bind())
    kept = set()
    for name, columns, _ in tables:
        if inspector.has_table(name):
            # Kept by a downgrade: adopt it, but only if it is the table this
            # revision defines.
            found = {c["name"] for c in inspector.get_columns(name)}
            if found != columns:
                raise RuntimeError(f"{name} exists with columns {sorted(found)}, not the ones this revision "
                                   f"defines {sorted(columns)}; refusing to adopt it")
            kept.add(name)
    for name, _, create in tables:
        if name not in kept:
            create()

    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {_APPEND_ONLY}() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only: % refused', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END
        $$;
        """
    )
    for ledger in LEDGERS:
        _make_append_only(ledger)

    op.drop_constraint("ck_audit_event_action", "audit_event", type_="check")
    op.create_check_constraint("ck_audit_event_action", "audit_event", _in("action", _AFTER))


def downgrade() -> None:
    # Nothing is dropped: every table, its triggers and the wider audit CHECK
    # are kept (owner, H3 decision 2; see the module docstring).
    pass
