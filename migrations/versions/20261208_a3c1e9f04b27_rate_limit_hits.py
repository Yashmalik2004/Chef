"""rate limit hits: per-IP and per-user limits stored in PostgreSQL

Revision ID: a3c1e9f04b27
Revises: 76f7bb207908
Create Date: 2026-12-08 22:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a3c1e9f04b27"
down_revision: Union[str, Sequence[str], None] = "76f7bb207908"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_hits",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("bucket", sa.String(length=32), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rate_limit_lookup", "rate_limit_hits", ["bucket", "key_hash", "created_at"])
    op.create_index("ix_rate_limit_created_at", "rate_limit_hits", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_rate_limit_created_at", table_name="rate_limit_hits")
    op.drop_index("ix_rate_limit_lookup", table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")
