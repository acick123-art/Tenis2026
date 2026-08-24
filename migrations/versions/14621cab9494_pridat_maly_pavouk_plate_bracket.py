"""Přidat malý pavouk (plate bracket)

Revision ID: 14621cab9494
Revises: dda44a180d01
Create Date: 2026-08-24 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '14621cab9494'
down_revision = 'dda44a180d01'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('plate_total_rounds', sa.Integer(), nullable=True))

    with op.batch_alter_table('matches', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'bracket_type', sa.String(length=20), nullable=False, server_default='main'
        ))
        batch_op.drop_constraint('uq_match_position', type_='unique')
        batch_op.create_unique_constraint(
            'uq_match_position', ['tournament_id', 'round', 'slot', 'bracket_type']
        )


def downgrade():
    with op.batch_alter_table('matches', schema=None) as batch_op:
        batch_op.drop_constraint('uq_match_position', type_='unique')
        batch_op.create_unique_constraint(
            'uq_match_position', ['tournament_id', 'round', 'slot']
        )
        batch_op.drop_column('bracket_type')

    with op.batch_alter_table('tournaments', schema=None) as batch_op:
        batch_op.drop_column('plate_total_rounds')
