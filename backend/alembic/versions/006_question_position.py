"""Add deterministic question positions.

Revision ID: 006_question_position
Revises: 005_spark_daily_practice
"""
from pathlib import Path

from alembic import op

from app.core.migrations import downgrade_from_006, upgrade_to_006


revision = "006_question_position"
down_revision = "005_spark_daily_practice"
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_to_006(op.get_bind(), Path(__file__).resolve().parents[2] / "migrations")


def downgrade() -> None:
    downgrade_from_006(op.get_bind())
