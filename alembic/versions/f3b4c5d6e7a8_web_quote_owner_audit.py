"""Журнал назначения владельцев web_quotes (STO-05 legacy).

Revision ID: f3b4c5d6e7a8
Revises: e2a3b4c5d6e7
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f3b4c5d6e7a8"
down_revision: str | Sequence[str] | None = "e2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "web_quote_owner_audit" not in inspector.get_table_names():
        op.create_table(
            "web_quote_owner_audit",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("quote_id", sa.String(length=32), nullable=False),
            sa.Column("old_owner", sa.String(length=64), nullable=True),
            sa.Column("new_owner", sa.String(length=64), nullable=False),
            sa.Column("changed_by", sa.String(length=120), nullable=False),
            sa.Column("reason", sa.String(length=255), nullable=False),
            sa.Column("changed_at", sa.DateTime(), nullable=False),
        )
    indexes = {index["name"] for index in inspector.get_indexes("web_quote_owner_audit")}
    if "ix_web_quote_owner_audit_quote_id" not in indexes:
        op.create_index(
            "ix_web_quote_owner_audit_quote_id",
            "web_quote_owner_audit",
            ["quote_id"],
        )


def downgrade() -> None:
    # Журнал изменений не удаляем автоматически: это аудит доступа.
    pass
