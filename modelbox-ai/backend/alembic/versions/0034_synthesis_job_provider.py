"""A synthesis job names the AI provider whose output it kept, and the others.

``synthesis_jobs.provider`` holds the router name of the provider whose output
became the model, with the length of ``egress_audit.provider``.
``synthesis_jobs.also_contacted`` is a JSON list of every other provider the job
sent a request to, in order of first contact: one that failed, or one whose
repair was discarded. The egress ledger remains the full record; it holds no job
id, so the list cannot be read back from it.

Additive and nullable, with no backfill (owner decision, 2026-12-25). NULL in
both means the job has not ended, or ran before this revision; those jobs are
left NULL rather than guessed. A job that failed has a NULL ``provider`` and a
list.

**Downgrade** drops both columns. The egress ledger keeps its own record of
every provider contacted.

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
    op.add_column(
        "synthesis_jobs",
        sa.Column("also_contacted", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("synthesis_jobs", "also_contacted")
    op.drop_column("synthesis_jobs", "provider")
