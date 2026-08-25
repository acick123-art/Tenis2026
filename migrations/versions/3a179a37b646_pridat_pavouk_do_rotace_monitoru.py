"""Přidat pavouk do rotace monitoru

Revision ID: 3a179a37b646
Revises: 2b7f3ec91a05
Create Date: 2026-08-25 14:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '3a179a37b646'
down_revision = '2b7f3ec91a05'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'monitor_show_bracket', sa.Boolean(), nullable=False, server_default=sa.true()
        ))
        batch_op.add_column(sa.Column(
            'monitor_bracket_seconds', sa.Integer(), nullable=False, server_default='8'
        ))


def downgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.drop_column('monitor_bracket_seconds')
        batch_op.drop_column('monitor_show_bracket')
