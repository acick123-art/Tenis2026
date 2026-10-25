"""Přidat rozpis podle kurtů do rotace monitoru

Revision ID: 9b3d7a1e5f42
Revises: 6c1f4a9b2d3e
Create Date: 2026-08-29 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '9b3d7a1e5f42'
down_revision = '6c1f4a9b2d3e'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'monitor_show_schedule', sa.Boolean(), nullable=False, server_default=sa.false()
        ))
        batch_op.add_column(sa.Column(
            'monitor_schedule_seconds', sa.Integer(), nullable=False, server_default='8'
        ))


def downgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.drop_column('monitor_schedule_seconds')
        batch_op.drop_column('monitor_show_schedule')
