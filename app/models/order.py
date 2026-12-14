"""SQLAlchemy-модели заказов, версий и утверждений.

STO-03/STO-04: заказы больше не создают таблицы ad-hoc в `sqlite3.connect`.
Схема описана моделями, миграция — в Alembic; `DATABASE_URL` — единственный
источник хранилища (SQLite или PostgreSQL).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)

from app.models.base import Base


def _now_iso() -> str:
    """ISO-время UTC: совместимо со старыми TEXT-значениями orders."""
    return datetime.now(UTC).isoformat()


class Order(Base):
    """Заказ: клиент, объект, изделия, итоговый снимок."""

    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_owner", "owner"),
        Index("ix_orders_updated_at", "updated_at"),
    )

    id = Column(String(64), primary_key=True)
    customer = Column(JSON, nullable=True)
    property = Column(JSON, nullable=True)
    rooms = Column(JSON, nullable=True)
    products = Column(JSON, nullable=False, default=list)
    settings = Column(JSON, nullable=True)
    totals = Column(JSON, nullable=False, default=dict)
    price_version = Column(String(64), nullable=True)
    policy_version = Column(String(32), nullable=True)
    owner = Column(String(64), nullable=True, default="local")
    created_at = Column(String(40), default=_now_iso, nullable=True)
    updated_at = Column(String(40), default=_now_iso, onupdate=_now_iso, nullable=True)


class OrderVersion(Base):
    """Неизменяемая версия заказа."""

    __tablename__ = "order_versions"
    __table_args__ = (
        UniqueConstraint("order_id", "version_no", name="uq_order_version"),
        Index("ix_order_versions_order", "order_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(
        String(64),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_no = Column(Integer, nullable=False)
    snapshot = Column(JSON, nullable=False)
    reason = Column(String(64), nullable=True)
    created_at = Column(String(40), default=_now_iso, nullable=True)


class OrderApproval(Base):
    """Утверждённый КП; повторная версия не перезаписывается."""

    __tablename__ = "order_approvals"
    __table_args__ = (
        UniqueConstraint("order_id", "version_no", name="uq_order_approval"),
        Index("ix_order_approvals_order", "order_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(
        String(64),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_no = Column(Integer, nullable=False)
    snapshot = Column(JSON, nullable=False)
    approved_by = Column(String(120), nullable=True)
    created_at = Column(String(40), default=_now_iso, nullable=True)
