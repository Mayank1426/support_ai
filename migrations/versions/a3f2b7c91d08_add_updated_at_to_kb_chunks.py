"""Add updated_at column to kb_chunks table.

Revision ID: a3f2b7c91d08
Revises: 69d0ce3aa154
Create Date: 2026-11-13
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic
revision = 'a3f2b7c91d08'
down_revision = '69d0ce3aa154'
branch_labels = None
depends_on = None


def upgrade():
    # Add updated_at column with server_default for existing rows
    with op.batch_alter_table('kb_chunks') as batch_op:
        batch_op.add_column(
            sa.Column('updated_at', sa.DateTime(), nullable=True,
                      server_default=sa.text("(CURRENT_TIMESTAMP)"))
        )
    # Backfill existing rows: set updated_at = created_at
    op.execute("UPDATE kb_chunks SET updated_at = created_at WHERE updated_at IS NULL")
    # Now make it non-nullable via batch mode (required for SQLite)
    with op.batch_alter_table('kb_chunks') as batch_op:
        batch_op.alter_column('updated_at', nullable=False, server_default=None)


def downgrade():
    with op.batch_alter_table('kb_chunks') as batch_op:
        batch_op.drop_column('updated_at')
