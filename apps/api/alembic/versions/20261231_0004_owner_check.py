"""what a caller is asked to show an account is theirs

Revision ID: 20261231_0004
Revises: 20261220_0003
Create Date: 2026-12-31 02:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261231_0004"
down_revision: str | None = "20261220_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("customer_accounts", sa.Column("mobile_last4", sa.String(length=4)))
    op.add_column("customer_accounts", sa.Column("birth_year", sa.Integer()))


def downgrade() -> None:
    op.drop_column("customer_accounts", "birth_year")
    op.drop_column("customer_accounts", "mobile_last4")
