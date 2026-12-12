"""Расширенный товарный каталог (P1.4).

Добавляет внутренний id, артикулы производителя/поставщика, серию,
единицы закупки/расчёта, коэффициент, направление текстуры, источник и дату
цены, НДС, скидку, статус подтверждения.

Внутренний id генерируется как CAT-00001 и не считается заводским артикулом.
Существующие позиции получают статус `legacy` — они не подтверждены
менеджером. Пустые НДС/скидка остаются NULL, а не нулём.

Revision ID: b9d2f4a6c8e0
Revises: a8c1e3f5b7d9
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b9d2f4a6c8e0"
down_revision: str | Sequence[str] | None = "a8c1e3f5b7d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("price_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("internal_id", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("manufacturer_sku", sa.String(length=120), nullable=True)
        )
        batch_op.add_column(
            sa.Column("supplier_sku", sa.String(length=120), nullable=True)
        )
        batch_op.add_column(
            sa.Column("manufacturer", sa.String(length=120), nullable=True)
        )
        batch_op.add_column(sa.Column("series", sa.String(length=120), nullable=True))
        batch_op.add_column(
            sa.Column("purchase_unit", sa.String(length=50), nullable=True)
        )
        batch_op.add_column(
            sa.Column("calculation_unit", sa.String(length=50), nullable=True)
        )
        batch_op.add_column(
            sa.Column("unit_conversion", sa.Float(), nullable=False, server_default="1")
        )
        batch_op.add_column(sa.Column("length_mm", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("grain_direction", sa.String(length=20), nullable=True)
        )
        batch_op.add_column(
            sa.Column("price_source", sa.String(length=255), nullable=True)
        )
        batch_op.add_column(sa.Column("price_date", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("vat_rate", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("supplier_discount", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "confirmation_status",
                sa.String(length=20),
                nullable=False,
                server_default="legacy",
            )
        )
        batch_op.create_index(
            "ix_price_items_internal_id", ["internal_id"], unique=True
        )

    # Внутренний id — не заводской артикул. Заполняем только существующие
    # строки; новые позиции обязаны получить id в импорте.
    op.execute(
        "UPDATE price_items SET internal_id = 'CAT-' || printf('%05d', id) "
        "WHERE internal_id IS NULL"
    )
    op.execute(
        "UPDATE price_items SET manufacturer = brand "
        "WHERE manufacturer IS NULL AND brand IS NOT NULL"
    )
    op.execute(
        "UPDATE price_items SET purchase_unit = price_unit "
        "WHERE purchase_unit IS NULL"
    )
    op.execute(
        "UPDATE price_items SET calculation_unit = price_unit "
        "WHERE calculation_unit IS NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("price_items", schema=None) as batch_op:
        batch_op.drop_index("ix_price_items_internal_id")
        for column in (
            "confirmation_status",
            "supplier_discount",
            "vat_rate",
            "price_date",
            "price_source",
            "grain_direction",
            "length_mm",
            "unit_conversion",
            "calculation_unit",
            "purchase_unit",
            "series",
            "manufacturer",
            "supplier_sku",
            "manufacturer_sku",
            "internal_id",
        ):
            batch_op.drop_column(column)
