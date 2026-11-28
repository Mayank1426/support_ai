"""Add is_internal to ticket_messages and approval fields to tickets.

Revision ID: c5e8d91b42f1
Revises: a3f2b7c91d08
Create Date: 2026-11-13
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic
revision = 'c5e8d91b42f1'
down_revision = 'a3f2b7c91d08'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Add is_internal to ticket_messages with batch_alter_table for SQLite compatibility
    with op.batch_alter_table('ticket_messages') as batch_op:
        batch_op.add_column(
            sa.Column('is_internal', sa.Boolean(), nullable=False, server_default=sa.text('0'))
        )

    # 2. Add approved_at and approved_by_id to tickets with named foreign key constraint
    with op.batch_alter_table('tickets') as batch_op:
        batch_op.add_column(
            sa.Column('approved_at', sa.DateTime(), nullable=True)
        )
        batch_op.add_column(
            sa.Column('approved_by_id', sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            'fk_tickets_approved_by_id_users',
            'users',
            ['approved_by_id'],
            ['id']
        )


def downgrade():
    with op.batch_alter_table('tickets') as batch_op:
        batch_op.drop_constraint('fk_tickets_approved_by_id_users', type_='foreignkey')
        batch_op.drop_column('approved_by_id')
        batch_op.drop_column('approved_at')

    with op.batch_alter_table('ticket_messages') as batch_op:
        batch_op.drop_column('is_internal')
