"""A synthesis job names the AI provider that answered it.

``synthesis_jobs.provider`` holds the router name of the provider on the job's
final SUCCESS row in ``egress_audit``, and has that column's length. Until this
revision only the egress ledger said which provider ran, and it holds no job id.

Additive and nullable, with no backfill (owner decision, 2026-12-25): NULL means
no provider has answered the job, or the job ran before this revision. The
ledger cannot be matched to earlier jobs with certainty, so they are left NULL
rather than guessed.

**Downgrade** drops the column. The egress ledger keeps its own record of every
provider contacted.

Revision ID: 0034_synthesis_job_provider
Revises: 0033_domain_owner_event
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0034_synthesis_job_provider"
down_revision: str | None = "0033_domain_owner_event"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "synthesis_jobs",
        sa.Column("provider", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("synthesis_jobs", "provider")
