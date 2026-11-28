"""add sentiment columns and migrate legacy priorities to Normal

Revision ID: d4f1e8a9b2c3
Revises: c3eeda392bb1
Create Date: 2026-11-28 20:06:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd4f1e8a9b2c3'
down_revision = 'c3eeda392bb1'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Add sentiment columns to tickets table
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sentiment_score', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('sentiment_label', sa.String(length=20), nullable=True))

    # 2. Migrate legacy 'Medium' and 'Low' priorities to 'Normal'
    op.execute("UPDATE tickets SET priority = 'Normal' WHERE priority IN ('Medium', 'Low')")


def downgrade():
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.drop_column('sentiment_label')
        batch_op.drop_column('sentiment_score')
