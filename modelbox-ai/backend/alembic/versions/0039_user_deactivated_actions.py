"""Closing an account on the server, and opening it again, are audit events.

Adds two audit actions, ``USER_DEACTIVATED`` and ``USER_REACTIVATED``, by widening
``ck_audit_event_action``.
No table and no row changes.

**Downgrade** changes nothing. The wider CHECK stays, for the reasons 0035 gives:
narrowing it would fail once an event of a new action exists, and none can ever be
removed.

Revision ID: 0039_user_deactivated_actions
Revises: 0038_user_created_action
"""

from __future__ import annotations

from alembic import op

revision: str = "0039_user_deactivated_actions"
down_revision: str | None = "0038_user_created_action"
branch_labels: str | None = None
depends_on: str | None = None

#: Frozen here, not imported: this migration must keep meaning what it meant.
ACTIONS = (
    "AUTH_LOGIN", "AUTH_LOGIN_FAILED", "API_KEY_CREATED", "API_KEY_REVOKED", "MEMBER_ADDED",
    "MODEL_CREATED", "MODEL_UPDATED", "MODEL_DELETED", "MODEL_APPROVED", "USER_PROVISIONED",
    "USER_DEPROVISIONED", "ARTIFACT_GENERATED", "APPLIANCE_OWNER_DESIGNATED", "FIELD_STATUS_CHANGED",
    "CLASSIFICATION_CHANGED", "MEMBER_ROLE_CHANGED", "MEMBER_REMOVED", "MAPPING_DOCUMENT_CREATED",
    "MAPPING_DOCUMENT_DELETED", "MAPPING_DECIDED", "SUGGESTION_DECIDED", "DECISION_OPENED",
    "DECISION_PROPOSED", "DECISION_COMMENTED", "DECISION_RECORDED", "DECISION_ATTESTED",
    "DECISION_ATTESTATION_REJECTED", "DECISION_SIGNED_OFF", "DECISION_CHANGED", "DECISION_SUPERSEDED",
    "SEPARATION_EXCEPTION_RECORDED", "RECORDS_EXPORTED", "PROMPT_REFUSED", "PASSWORD_RESET", "USER_CREATED",
    "USER_DEACTIVATED", "USER_REACTIVATED",
)


def upgrade() -> None:
    op.drop_constraint("ck_audit_event_action", "audit_event", type_="check")
    op.create_check_constraint("ck_audit_event_action", "audit_event",
                               "action IN (" + ", ".join(f"'{a}'" for a in ACTIONS) + ")")


def downgrade() -> None:
    """Nothing to undo: the wider CHECK stays, and so does every event."""
