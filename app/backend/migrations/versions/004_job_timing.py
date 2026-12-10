"""Persist job execution timing without guessing historical durations."""

from alembic import op
import sqlalchemy as sa

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", sa.Column("started_at", sa.String(), nullable=True))
    op.add_column("jobs", sa.Column("finished_at", sa.String(), nullable=True))
    op.add_column("jobs", sa.Column("seconds", sa.Float(), nullable=True))


def downgrade():
    for name in ("seconds", "finished_at", "started_at"):
        op.drop_column("jobs", name)
