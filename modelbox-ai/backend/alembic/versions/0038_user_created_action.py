"""An account created on the server is an audit event.

Adds one audit action, ``USER_CREATED``, by widening ``ck_audit_event_action``.
No table and no row changes.

**Downgrade** changes nothing. The wider CHECK stays, for the reasons 0035 gives:
narrowing it would fail once an event of the new action exists, and none can ever
be removed.

Revision ID: 0038_user_created_action
Revises: 0037_password_reset
"""

from __future__ import annotations

from alembic import op

revision: str = "0038_user_created_action"
down_revision: str | None = "0037_password_reset"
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
)


def upgrade() -> None:
    op.drop_constraint("ck_audit_event_action", "audit_event", type_="check")
    op.create_check_constraint("ck_audit_event_action", "audit_event",
                               "action IN (" + ", ".join(f"'{a}'" for a in ACTIONS) + ")")


def downgrade() -> None:
    """Nothing to undo: the wider CHECK stays, and so does every event."""
