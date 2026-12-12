"""Сохранённые подтверждённые соответствия товарных позиций (P1.5).

Revision ID: c8f1e3a5b7d2
Revises: b9d2f4a6c8e0
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c8f1e3a5b7d2"
down_revision: str | Sequence[str] | None = "b9d2f4a6c8e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_matches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("source_category", sa.String(length=100), nullable=True),
        sa.Column("source_unit", sa.String(length=50), nullable=True),
        sa.Column(
            "price_item_id",
            sa.Integer(),
            sa.ForeignKey("price_items.id"),
            nullable=False,
        ),
        sa.Column("grade", sa.String(length=20), nullable=False, server_default="confirmed"),
        sa.Column("confirmed_by", sa.String(length=100), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "source_name",
            "source_category",
            "source_unit",
            name="uq_price_match_source",
        ),
    )
    op.create_index("ix_price_matches_source_name", "price_matches", ["source_name"])
    op.create_index("ix_price_matches_price_item", "price_matches", ["price_item_id"])


def downgrade() -> None:
    op.drop_index("ix_price_matches_price_item", table_name="price_matches")
    op.drop_index("ix_price_matches_source_name", table_name="price_matches")
    op.drop_table("price_matches")
