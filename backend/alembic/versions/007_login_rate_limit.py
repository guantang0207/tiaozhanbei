"""Add persistent login-failure throttling state.

Revision ID: 007_login_rate_limit
Revises: 006_question_position
"""
from alembic import op

from app.core.migrations import downgrade_from_007, upgrade_to_007


revision = "007_login_rate_limit"
down_revision = "006_question_position"
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_to_007(op.get_bind())


def downgrade() -> None:
    downgrade_from_007(op.get_bind())
