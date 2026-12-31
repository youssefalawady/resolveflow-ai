"""Revocable local shop sessions, durable review scheduling."""

import sqlalchemy as sa

from alembic import op

revision = "20261230_0005"
down_revision = "20261230_0004"


def upgrade() -> None:
    op.create_table(
        "customer_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column(
            "customer_id",
            sa.UUID(),
            sa.ForeignKey("customer_accounts.customer_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_customer_sessions_expires", "customer_sessions", ["expires"])
    op.add_column("conversations", sa.Column("pending_review", sa.UUID(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "pending_review")
    op.drop_table("customer_sessions")
