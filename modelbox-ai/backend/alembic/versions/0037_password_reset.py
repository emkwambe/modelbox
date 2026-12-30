"""Resetting a password ends the account's sessions and is an audit event.

Adds ``users.session_version``, which a session token must match, at 0 for every
account, so that the sessions open at the upgrade stay open. Adds one audit
action, ``PASSWORD_RESET``, by widening ``ck_audit_event_action``.

**Downgrade** drops the column and nothing else: the accounts and the passwords
that were set stay. The wider CHECK stays, for the reasons 0035 gives: narrowing
it would fail once an event of the new action exists, and none can ever be
removed. The previous release does not read the number, so there a session ends
when its token expires.

Revision ID: 0037_password_reset
Revises: 0036_prompt_refused_action
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0037_password_reset"
down_revision: str | None = "0036_prompt_refused_action"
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
    "SEPARATION_EXCEPTION_RECORDED", "RECORDS_EXPORTED", "PROMPT_REFUSED", "PASSWORD_RESET",
)


def upgrade() -> None:
    op.add_column("users", sa.Column("session_version", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.drop_constraint("ck_audit_event_action", "audit_event", type_="check")
    op.create_check_constraint("ck_audit_event_action", "audit_event",
                               "action IN (" + ", ".join(f"'{a}'" for a in ACTIONS) + ")")


def downgrade() -> None:
    op.drop_column("users", "session_version")
