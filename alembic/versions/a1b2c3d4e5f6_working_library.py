"""Версии рабочей библиотеки, подтверждения и журнал.

Revision ID: a1b2c3d4e5f6
Revises: f3b4c5d6e7a8
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "f3b4c5d6e7a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "working_library_constructions" not in tables:
        op.create_table(
            "working_library_constructions",
            sa.Column("id", sa.String(length=120), primary_key=True),
            sa.Column("real_module_id", sa.String(length=16), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("functional_type", sa.String(length=64), nullable=True),
            sa.Column("dimensions", sa.JSON(), nullable=False),
            sa.Column("source_construction", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.Column("updated_at", sa.String(length=40), nullable=True),
            sa.UniqueConstraint(
                "real_module_id", name="uq_working_library_real_module",
            ),
        )
        op.create_index(
            "ix_working_library_constructions_real_module_id",
            "working_library_constructions",
            ["real_module_id"],
        )
    if "working_library_versions" not in tables:
        op.create_table(
            "working_library_versions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "construction_id", sa.String(length=120),
                sa.ForeignKey(
                    "working_library_constructions.id", ondelete="CASCADE"
                ),
                nullable=False,
            ),
            sa.Column("version_no", sa.Integer(), nullable=False),
            sa.Column("b3d_file", sa.String(length=255), nullable=False),
            sa.Column("b3d_sha256", sa.String(length=64), nullable=False),
            sa.Column("spec_sha256", sa.String(length=64), nullable=False),
            sa.Column("version_hash", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=64), nullable=False),
            sa.Column(
                "approval_status", sa.String(length=32),
                nullable=False, server_default="pending",
            ),
            sa.Column(
                "complete", sa.Boolean(), nullable=False,
                server_default=sa.false(),
            ),
            sa.Column("record", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.UniqueConstraint(
                "construction_id", "version_no",
                name="uq_working_library_version",
            ),
        )
        op.create_index(
            "ix_working_library_versions_construction",
            "working_library_versions", ["construction_id"],
        )
    if "working_library_approvals" not in tables:
        op.create_table(
            "working_library_approvals",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "version_id", sa.Integer(),
                sa.ForeignKey(
                    "working_library_versions.id", ondelete="CASCADE"
                ),
                nullable=False,
            ),
            sa.Column(
                "construction_id", sa.String(length=120), nullable=False,
            ),
            sa.Column("version_no", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False),
            sa.Column("user_id", sa.String(length=120), nullable=False),
            sa.Column("evidence", sa.Text(), nullable=False),
            sa.Column("b3d_sha256", sa.String(length=64), nullable=False),
            sa.Column("spec_sha256", sa.String(length=64), nullable=False),
            sa.Column("version_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.String(length=40), nullable=True),
            sa.UniqueConstraint(
                "version_id", "role",
                name="uq_working_library_approval_role",
            ),
        )
        op.create_index(
            "ix_working_library_approvals_construction",
            "working_library_approvals", ["construction_id"],
        )
    if "working_library_journal" not in tables:
        op.create_table(
            "working_library_journal",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "construction_id", sa.String(length=120), nullable=True,
            ),
            sa.Column("version_no", sa.Integer(), nullable=True),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("actor", sa.JSON(), nullable=True),
            sa.Column("details", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.String(length=40), nullable=True),
        )
        op.create_index(
            "ix_working_library_journal_construction",
            "working_library_journal", ["construction_id"],
        )


def downgrade() -> None:
    for table in (
        "working_library_journal",
        "working_library_approvals",
        "working_library_versions",
        "working_library_constructions",
    ):
        if table in set(sa.inspect(op.get_bind()).get_table_names()):
            op.drop_table(table)
