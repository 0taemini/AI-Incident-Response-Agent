"""Initial Incident, AnalysisJob, OutboxEvent, and AnalysisResult schema.

Revision ID: 0001
Revises: None
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "analysis_jobs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("incident_id", sa.String(40), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("current_stage", sa.String(30), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text()),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "state IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED')", name="ck_job_state"
        ),
        sa.CheckConstraint(
            "current_stage IN ('WAITING_FOR_PUBLISH', 'WAITING_FOR_WORKER', "
            "'STUB_ANALYSIS', 'PERSISTING_RESULT', 'DONE', 'FAILED')",
            name="ck_job_stage",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_job_attempt_count"),
    )
    op.create_index("ix_analysis_jobs_incident_id", "analysis_jobs", ["incident_id"])
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("schema_version", sa.String(10), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("aggregate_type", sa.String(50), nullable=False),
        sa.Column("aggregate_id", sa.String(40), nullable=False),
        sa.Column("correlation_id", sa.String(80), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_outbox_events_aggregate_id", "outbox_events", ["aggregate_id"])
    op.create_index("ix_outbox_events_published_at", "outbox_events", ["published_at"])
    op.create_table(
        "analysis_results",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "analysis_job_id", sa.String(40), sa.ForeignKey("analysis_jobs.id"), nullable=False
        ),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("generator_type", sa.String(20), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("generator_type IN ('STUB')", name="ck_result_generator_type"),
        sa.UniqueConstraint("analysis_job_id", name="uq_result_analysis_job"),
    )
    op.create_index("ix_analysis_results_analysis_job_id", "analysis_results", ["analysis_job_id"])


def downgrade() -> None:
    op.drop_table("analysis_results")
    op.drop_table("outbox_events")
    op.drop_table("analysis_jobs")
    op.drop_table("incidents")
