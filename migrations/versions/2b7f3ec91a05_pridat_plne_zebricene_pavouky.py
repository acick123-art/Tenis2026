"""Přidat plně žebříčené pavouky (přesné pořadí pro každého)

Revision ID: 2b7f3ec91a05
Revises: 14621cab9494
Create Date: 2026-08-25 09:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '2b7f3ec91a05'
down_revision = '14621cab9494'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('matches', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rank_range_low', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('rank_range_high', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('next_match_win_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('next_match_lose_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('win_fills_entry1', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('lose_fills_entry1', sa.Boolean(), nullable=True))
        batch_op.create_foreign_key(
            'fk_matches_next_match_win_id', 'matches', ['next_match_win_id'], ['id']
        )
        batch_op.create_foreign_key(
            'fk_matches_next_match_lose_id', 'matches', ['next_match_lose_id'], ['id']
        )


def downgrade():
    with op.batch_alter_table('matches', schema=None) as batch_op:
        batch_op.drop_constraint('fk_matches_next_match_lose_id', type_='foreignkey')
        batch_op.drop_constraint('fk_matches_next_match_win_id', type_='foreignkey')
        batch_op.drop_column('lose_fills_entry1')
        batch_op.drop_column('win_fills_entry1')
        batch_op.drop_column('next_match_lose_id')
        batch_op.drop_column('next_match_win_id')
        batch_op.drop_column('rank_range_high')
        batch_op.drop_column('rank_range_low')
