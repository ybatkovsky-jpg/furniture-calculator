"""orders/order_versions/order_approvals в Alembic (STO-03/STO-04).

Revision ID: d1f2a3b4c5d6
Revises: c8f1e3a5b7d2
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d1f2a3b4c5d6"
down_revision: str | Sequence[str] | None = "c8f1e3a5b7d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table)}


def _indexes(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {index["name"] for index in inspector.get_indexes(table)}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())

    if "orders" not in tables:
        op.create_table(
            "orders",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("customer", sa.JSON(), nullable=True),
            sa.Column("property", sa.JSON(), nullable=True),
            sa.Column("rooms", sa.JSON(), nullable=True),
            sa.Column("products", sa.JSON(), nullable=False),
            sa.Column("settings", sa.JSON(), nullable=True),
            sa.Column("totals", sa.JSON(), nullable=False),
            sa.Column("price_version", sa.String(length=64), nullable=True),
            sa.Column("policy_version", sa.String(length=32), nullable=True),
            sa.Column("owner", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.Column("updated_at", sa.String(length=40), nullable=True),
        )
    else:
        columns = _columns("orders")
        if "owner" not in columns:
            op.add_column(
                "orders", sa.Column("owner", sa.String(length=64), nullable=True)
            )
        for name, column in {
            "customer": sa.JSON(),
            "property": sa.JSON(),
            "rooms": sa.JSON(),
            "products": sa.JSON(),
            "settings": sa.JSON(),
            "totals": sa.JSON(),
            "price_version": sa.String(length=64),
            "policy_version": sa.String(length=32),
            "created_at": sa.String(length=40),
            "updated_at": sa.String(length=40),
        }.items():
            if name not in columns:
                op.add_column("orders", sa.Column(name, column, nullable=True))

    indexes = _indexes("orders")
    if "ix_orders_owner" not in indexes:
        op.create_index("ix_orders_owner", "orders", ["owner"])
    if "ix_orders_updated_at" not in indexes:
        op.create_index("ix_orders_updated_at", "orders", ["updated_at"])

    if "order_versions" not in tables:
        op.create_table(
            "order_versions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "order_id",
                sa.String(length=64),
                sa.ForeignKey("orders.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("version_no", sa.Integer(), nullable=False),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("reason", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.UniqueConstraint("order_id", "version_no", name="uq_order_version"),
        )
    if "ix_order_versions_order" not in _indexes("order_versions"):
        op.create_index("ix_order_versions_order", "order_versions", ["order_id"])

    if "order_approvals" not in tables:
        op.create_table(
            "order_approvals",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "order_id",
                sa.String(length=64),
                sa.ForeignKey("orders.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("version_no", sa.Integer(), nullable=False),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("approved_by", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.UniqueConstraint("order_id", "version_no", name="uq_order_approval"),
        )
    if "ix_order_approvals_order" not in _indexes("order_approvals"):
        op.create_index("ix_order_approvals_order", "order_approvals", ["order_id"])


def downgrade() -> None:
    # Заказы — клиентские данные. Автоматический downgrade их не удаляет.
    pass
