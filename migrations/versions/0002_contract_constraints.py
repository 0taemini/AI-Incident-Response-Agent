"""State/stage compatibility and publication attempt metadata."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

STATE_STAGE = (
    "(state = 'QUEUED' AND current_stage IN ('WAITING_FOR_PUBLISH', 'WAITING_FOR_WORKER'))"
    " OR (state = 'RUNNING' AND current_stage IN ('STUB_ANALYSIS', 'PERSISTING_RESULT'))"
    " OR (state = 'COMPLETED' AND current_stage = 'DONE')"
    " OR (state = 'FAILED' AND current_stage = 'FAILED')"
)


def upgrade():
    op.create_check_constraint("ck_job_state_stage", "analysis_jobs", STATE_STAGE)
    op.add_column(
        "outbox_events",
        sa.Column("publish_attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("outbox_events", sa.Column("last_publish_error", sa.Text()))
    op.add_column("outbox_events", sa.Column("next_publish_attempt_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_outbox_attempt_count", "outbox_events", "publish_attempt_count >= 0"
    )


def downgrade():
    op.drop_constraint("ck_outbox_attempt_count", "outbox_events", type_="check")
    op.drop_column("outbox_events", "next_publish_attempt_at")
    op.drop_column("outbox_events", "last_publish_error")
    op.drop_column("outbox_events", "publish_attempt_count")
    op.drop_constraint("ck_job_state_stage", "analysis_jobs", type_="check")
