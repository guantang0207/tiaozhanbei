"""Baseline and upgrade all pre-Alembic schemas to revision 004.

Revision ID: 004_current_schema
Revises:
"""
from pathlib import Path

from alembic import op

from app.core.database import Base
from app.core.migrations import upgrade_to_004


revision = "004_current_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_to_004(op.get_bind(), Path(__file__).resolve().parents[2] / "migrations")


def downgrade() -> None:
    """Destructive rollback intended only for disposable migration-test databases."""

    connection = op.get_bind()
    quote = connection.dialect.identifier_preparer.quote
    table_names = [*Base.metadata.tables, "schema_migrations"]
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        for table_name in reversed(table_names):
            cascade = " CASCADE" if connection.dialect.name == "postgresql" else ""
            connection.exec_driver_sql(
                f"DROP TABLE IF EXISTS {quote(table_name)}{cascade}"  # noqa: S608
            )
    finally:
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
