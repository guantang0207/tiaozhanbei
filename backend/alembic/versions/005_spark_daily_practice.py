"""Add scheduled daily practice and submission outcome fields.

Revision ID: 005_spark_daily_practice
Revises: 004_current_schema
"""
from pathlib import Path

from alembic import op

from app.core.migrations import downgrade_from_005, upgrade_to_005


revision = "005_spark_daily_practice"
down_revision = "004_current_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_to_005(op.get_bind(), Path(__file__).resolve().parents[2] / "migrations")


def downgrade() -> None:
    downgrade_from_005(op.get_bind())
