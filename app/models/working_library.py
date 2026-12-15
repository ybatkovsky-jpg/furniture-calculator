"""SQLAlchemy-хранилище версий рабочей библиотеки, подписей и журнала."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from app.models.base import Base


def _now() -> str:
    return datetime.now(UTC).isoformat()


class WorkingLibraryConstruction(Base):
    __tablename__ = "working_library_constructions"

    id = Column(String(120), primary_key=True)
    real_module_id = Column(String(16), nullable=False, unique=True, index=True)
    title = Column(String(255), nullable=False)
    functional_type = Column(String(64), nullable=True)
    dimensions = Column(JSON, nullable=False, default=dict)
    source_construction = Column(JSON, nullable=True)
    created_at = Column(String(40), default=_now, nullable=True)
    updated_at = Column(String(40), default=_now, onupdate=_now, nullable=True)


class WorkingLibraryVersion(Base):
    __tablename__ = "working_library_versions"
    __table_args__ = (
        UniqueConstraint(
            "construction_id", "version_no",
            name="uq_working_library_version",
        ),
        Index("ix_working_library_versions_construction", "construction_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    construction_id = Column(
        String(120),
        ForeignKey("working_library_constructions.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_no = Column(Integer, nullable=False)
    b3d_file = Column(String(255), nullable=False)
    b3d_sha256 = Column(String(64), nullable=False)
    spec_sha256 = Column(String(64), nullable=False)
    version_hash = Column(String(64), nullable=False)
    status = Column(String(64), nullable=False)
    approval_status = Column(String(32), nullable=False, default="pending")
    complete = Column(Boolean, nullable=False, default=False)
    record = Column(JSON, nullable=False)
    created_at = Column(String(40), default=_now, nullable=True)


class WorkingLibraryApproval(Base):
    __tablename__ = "working_library_approvals"
    __table_args__ = (
        UniqueConstraint(
            "version_id", "role",
            name="uq_working_library_approval_role",
        ),
        Index("ix_working_library_approvals_construction", "construction_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_id = Column(
        Integer,
        ForeignKey("working_library_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    construction_id = Column(String(120), nullable=False)
    version_no = Column(Integer, nullable=False)
    role = Column(String(32), nullable=False)
    user_id = Column(String(120), nullable=False)
    evidence = Column(Text, nullable=False)
    b3d_sha256 = Column(String(64), nullable=False)
    spec_sha256 = Column(String(64), nullable=False)
    version_hash = Column(String(64), nullable=False)
    created_at = Column(String(40), default=_now, nullable=True)


class WorkingLibraryJournal(Base):
    __tablename__ = "working_library_journal"
    __table_args__ = (
        Index("ix_working_library_journal_construction", "construction_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    construction_id = Column(String(120), nullable=True)
    version_no = Column(Integer, nullable=True)
    action = Column(String(64), nullable=False)
    actor = Column(JSON, nullable=True)
    details = Column(JSON, nullable=True)
    created_at = Column(String(40), default=_now, nullable=True)


__all__ = [
    "WorkingLibraryApproval",
    "WorkingLibraryConstruction",
    "WorkingLibraryJournal",
    "WorkingLibraryVersion",
]
