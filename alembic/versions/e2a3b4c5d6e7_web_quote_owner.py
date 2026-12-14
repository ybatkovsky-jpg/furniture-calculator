"""web_quotes.owner: разграничение доступа к веб-расчётам (STO-05).

Revision ID: e2a3b4c5d6e7
Revises: d1f2a3b4c5d6
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e2a3b4c5d6e7"
down_revision: str | Sequence[str] | None = "d1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("web_quotes")}
    if "owner" not in columns:
        op.add_column(
            "web_quotes", sa.Column("owner", sa.String(length=64), nullable=True)
        )
    indexes = {index["name"] for index in inspector.get_indexes("web_quotes")}
    if "ix_web_quotes_owner" not in indexes:
        op.create_index("ix_web_quotes_owner", "web_quotes", ["owner"])


def downgrade() -> None:
    # Не удаляем владельца расчётов автоматически: это данные разграничения.
    pass
