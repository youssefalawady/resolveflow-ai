"""Bounded, expiring dialog state."""

import sqlalchemy as sa

from alembic import op

revision = "20261230_0004"
down_revision = "20261220_0003"


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("scope", sa.String(50), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False),
        sa.Column("messages", sa.JSON(), nullable=False),
        sa.Column("reply", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
    )
    op.create_index("ix_conversations_expires", "conversations", ["expires"])


def downgrade() -> None:
    op.drop_table("conversations")
