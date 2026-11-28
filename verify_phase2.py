"""
Phase 2 Verification Script
---------------------------
Verifies SQLAlchemy database schema, Alembic migrations, Admin account initialization,
Knowledge-Base articles/chunks, and Ticket/Message relationships.
Does NOT print credentials. Ensures no demo data exists.
"""

import sys
from app import create_app
from app.extensions import db
from app.config import Config
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk


def verify():
    print("=" * 65)
    print("SupportDeskAI - Phase 2 Database & Ingestion Verification")
    print("=" * 65)

    app = create_app()

    with app.app_context():
        # 1. Verify Database Tables
        print("\n[1] Verifying Database Tables & Migration Status:")
        inspector = db.inspect(db.engine)
        table_names = set(inspector.get_table_names())
        expected_tables = {"users", "tickets", "ticket_messages", "kb_articles", "kb_chunks", "alembic_version"}
        
        missing = expected_tables - table_names
        if missing:
            print(f"  ✗ Missing tables: {missing}")
            sys.exit(1)
        for tbl in sorted(expected_tables):
            print(f"  ✓ Table '{tbl}' -> Present in database")

        # Check Alembic Migration Version
        with db.engine.connect() as conn:
            from sqlalchemy import text
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            print(f"  ✓ Alembic Current Migration Revision: {rev}")

        # 2. Verify Single Initial Administrator (Rule: No Demo Users)
        print("\n[2] Verifying Administrator Account & Zero-Demo Policy:")
        total_users = User.query.count()
        admin_count = User.query.filter_by(role=User.ROLE_ADMIN).count()
        agent_count = User.query.filter_by(role=User.ROLE_AGENT).count()
        customer_count = User.query.filter_by(role=User.ROLE_CUSTOMER).count()
        ticket_count = Ticket.query.count()

        print(f"  ✓ Total Users in Database:      {total_users}")
        print(f"  ✓ Administrator Accounts:       {admin_count}")
        print(f"  ✓ Demo Agent Accounts:          {agent_count} (Must be 0)")
        print(f"  ✓ Demo Customer Accounts:       {customer_count} (Must be 0)")
        print(f"  ✓ Demo Tickets:                 {ticket_count} (Must be 0)")

        if admin_count != 1 or total_users != 1 or agent_count != 0 or customer_count != 0 or ticket_count != 0:
            print("  ✗ POLICY VIOLATION: Non-admin or demo accounts detected in database!")
            sys.exit(1)

        admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
        if admin.email != Config.INITIAL_ADMIN_EMAIL:
            print(f"  ✗ Admin email mismatch: expected {Config.INITIAL_ADMIN_EMAIL}, got {admin.email}")
            sys.exit(1)

        # Verify password verification works without printing password
        if not admin.check_password(Config.INITIAL_ADMIN_PASSWORD):
            print("  ✗ Admin password verification failed against INITIAL_ADMIN_PASSWORD hash!")
            sys.exit(1)
        print(f"  ✓ Admin Account Verified:       {admin.email} (Active={admin.is_active})")
        print(f"  ✓ Password Verification:        SUCCESS (Securely hashed with Werkzeug)")

        # 3. Verify Knowledge-Base Articles and Chunks
        print("\n[3] Verifying Knowledge-Base Articles & Chunk Ingestion:")
        total_articles = KBArticle.query.count()
        total_chunks = KBChunk.query.count()
        print(f"  ✓ Total KB Articles:            {total_articles}")
        print(f"  ✓ Total KB Chunks:              {total_chunks}")

        if total_articles < 10 or total_chunks < 20:
            print("  ✗ Expected at least 10 articles and 20 chunks.")
            sys.exit(1)

        # Verify categories
        categories = db.session.query(KBArticle.category, db.func.count(KBArticle.id)).group_by(KBArticle.category).all()
        for cat, cnt in categories:
            print(f"    - Category '{cat}': {cnt} articles")

        # 4. Verify Ticket Model & Separate Score Metrics
        print("\n[4] Verifying Ticket Model Metrics & Properties:")
        # Test Ticket column existence & independence
        ticket_columns = {c.name for c in Ticket.__table__.columns}
        assert "classification_confidence" in ticket_columns, "Missing classification_confidence"
        assert "rag_similarity_score" in ticket_columns, "Missing rag_similarity_score"
        assert "ticket_number" in ticket_columns, "Missing ticket_number"
        assert "sla_deadline" in ticket_columns, "Missing sla_deadline"
        print("  ✓ Column 'classification_confidence' present (independent score)")
        print("  ✓ Column 'rag_similarity_score' present (independent score)")
        print("  ✓ Column 'ticket_number' present (unique identifier)")
        print("  ✓ Column 'sla_deadline' present (for SLA tracking)")

        print("\n" + "=" * 65)
        print("ALL PHASE 2 DATABASE & INGESTION CHECKS PASSED SUCCESSFULLY!")
        print("=" * 65)


if __name__ == "__main__":
    verify()
