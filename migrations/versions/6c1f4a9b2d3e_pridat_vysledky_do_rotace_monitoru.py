"""Přidat výsledky turnaje do rotace monitoru

Revision ID: 6c1f4a9b2d3e
Revises: 3a179a37b646
Create Date: 2026-08-25 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '6c1f4a9b2d3e'
down_revision = '3a179a37b646'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'monitor_show_results', sa.Boolean(), nullable=False, server_default=sa.true()
        ))
        batch_op.add_column(sa.Column(
            'monitor_results_seconds', sa.Integer(), nullable=False, server_default='8'
        ))


def downgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.drop_column('monitor_results_seconds')
        batch_op.drop_column('monitor_show_results')
