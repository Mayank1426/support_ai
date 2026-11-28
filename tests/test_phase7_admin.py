"""
SupportDeskAI - Automated Tests: Phase 7 Admin Portal Integration
-----------------------------------------------------------------
Comprehensive test suite covering all requirements for Phase 7:
- Admin Authentication & Authorization (1-5)
- Admin Dashboard & Platform Statistics (6-11)
- Agent Management & Safe Reassignment (12-18)
- Customer Management & Tier Adjustments (19-24)
- Ticket Management & Assignment History (25-30)
- Knowledge Base Management & RAG Cache Synchronization (31-36)
- Audit Logging & Security Guarantees (37-42)

Uses in-memory SQLite database without modifying production or development databases.
"""

import json
import unittest
from datetime import datetime, timedelta
from app import create_app
from app.extensions import db
from app.config import Config
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk
from app.models.audit_log import AuditLog
from app.models.ticket_assignment import TicketAssignment
from app.services.admin_service import (
    get_admin_dashboard_stats,
    create_agent as service_create_agent,
    get_admin_agents,
    toggle_agent_status,
    reassign_agent_tickets,
    get_admin_customers,
    toggle_customer_tier,
    toggle_customer_status,
    get_admin_tickets,
    assign_ticket,
    update_ticket_status_admin,
    get_admin_articles,
    create_kb_article,
    update_kb_article,
    toggle_kb_article_status,
    delete_kb_article,
    get_audit_logs,
    log_admin_action,
)
from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.retrieval_service import KnowledgeBaseRetriever, retrieve_relevant_chunks


class TestPhase7AdminPortal(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["WTF_CSRF_ENABLED"] = False

        self.client = self.app.test_client()

        with self.app.app_context():
            db.create_all()
            ingest_seed_articles()
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.invalidate_cache()

            # 1. Admin User
            self.admin = User(
                full_name="Admin Chief",
                email="admin_chief@supportdesk.ai",
                role=User.ROLE_ADMIN,
                is_active=True,
            )
            self.admin.set_password("AdminPass2026!")

            # 2. Inactive Admin
            self.inactive_admin = User(
                full_name="Admin Inactive",
                email="admin_inactive@supportdesk.ai",
                role=User.ROLE_ADMIN,
                is_active=False,
            )
            self.inactive_admin.set_password("AdminPass2026!")

            # 3. Active Agent 1
            self.agent1 = User(
                full_name="Agent Alpha",
                email="agent_alpha@supportdesk.ai",
                role=User.ROLE_AGENT,
                department="Technical",
                is_active=True,
            )
            self.agent1.set_password("AgentPass2026!")

            # 4. Active Agent 2
            self.agent2 = User(
                full_name="Agent Beta",
                email="agent_beta@supportdesk.ai",
                role=User.ROLE_AGENT,
                department="Billing",
                is_active=True,
            )
            self.agent2.set_password("AgentPass2026!")

            # 5. Normal Customer
            self.customer = User(
                full_name="Customer Normal",
                email="customer_norm@example.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
                is_active=True,
            )
            self.customer.set_password("CustPass2026!")

            # 6. Premium Customer
            self.premium_customer = User(
                full_name="Customer Premium",
                email="customer_prem@example.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
                is_active=True,
            )
            self.premium_customer.set_password("CustPass2026!")

            db.session.add_all([
                self.admin,
                self.inactive_admin,
                self.agent1,
                self.agent2,
                self.customer,
                self.premium_customer,
            ])
            db.session.commit()

            self.admin_id = self.admin.id
            self.inactive_admin_id = self.inactive_admin.id
            self.agent1_id = self.agent1.id
            self.agent2_id = self.agent2.id
            self.customer_id = self.customer.id
            self.premium_customer_id = self.premium_customer.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def login_user(self, user_id: int):
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True

    # ==========================================================================
    # 1. Admin Authentication & Authorization (Tests 1 - 5)
    # ==========================================================================

    def test_01_unauthenticated_admin_access_redirects(self):
        """Unauthenticated user accessing admin routes must be redirected to login."""
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_02_customer_blocked_from_admin_routes(self):
        """Customer accessing admin routes must receive HTTP 403 Forbidden."""
        self.login_user(self.customer_id)
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 403)

        api_resp = self.client.get("/api/admin/stats")
        self.assertEqual(api_resp.status_code, 403)

    def test_03_agent_blocked_from_admin_routes(self):
        """Agent accessing admin routes must receive HTTP 403 Forbidden."""
        self.login_user(self.agent1_id)
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 403)

        api_resp = self.client.get("/api/admin/stats")
        self.assertEqual(api_resp.status_code, 403)

    def test_04_inactive_admin_rejected(self):
        """Inactive admin cannot access admin routes."""
        self.login_user(self.inactive_admin_id)
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 302)

    def test_05_public_registration_cannot_create_admin(self):
        """Public registration never allows creating an account with the Admin role."""
        resp = self.client.post("/register", data={
            "name": "Hacker Admin",
            "email": "hacker@test.com",
            "password": "Password2026!",
            "role": "admin",
        })
        with self.app.app_context():
            user = User.query.filter_by(email="hacker@test.com").first()
            if user:
                self.assertNotEqual(user.role, User.ROLE_ADMIN)
                self.assertEqual(user.role, User.ROLE_CUSTOMER)

    # ==========================================================================
    # 2. Admin Dashboard & Platform Statistics (Tests 6 - 11)
    # ==========================================================================

    def test_06_correct_user_statistics(self):
        """Admin dashboard stats calculate accurate user metrics."""
        with self.app.app_context():
            stats = get_admin_dashboard_stats()
            self.assertEqual(stats["total_customers"], 2)
            self.assertEqual(stats["normal_customers"], 1)
            self.assertEqual(stats["premium_customers"], 1)
            self.assertEqual(stats["total_agents"], 2)
            self.assertEqual(stats["active_agents"], 2)
            self.assertEqual(stats["inactive_agents"], 0)

    def test_07_correct_ticket_statistics(self):
        """Admin dashboard stats calculate accurate ticket volume across statuses."""
        with self.app.app_context():
            t1 = Ticket(ticket_number="TKT-001", customer_id=self.customer_id, subject="Sub 1", description="Desc 1", status=Ticket.STATUS_OPEN)
            t2 = Ticket(ticket_number="TKT-002", customer_id=self.customer_id, subject="Sub 2", description="Desc 2", status=Ticket.STATUS_IN_PROGRESS)
            t3 = Ticket(ticket_number="TKT-003", customer_id=self.customer_id, subject="Sub 3", description="Desc 3", status=Ticket.STATUS_RESOLVED)
            t4 = Ticket(ticket_number="TKT-004", customer_id=self.premium_customer_id, subject="Sub 4", description="Desc 4", status=Ticket.STATUS_PENDING_APPROVAL)
            db.session.add_all([t1, t2, t3, t4])
            db.session.commit()

            stats = get_admin_dashboard_stats()
            self.assertEqual(stats["total_tickets"], 4)
            self.assertEqual(stats["open_tickets"], 1)
            self.assertEqual(stats["in_progress_tickets"], 1)
            self.assertEqual(stats["resolved_tickets"], 1)
            self.assertEqual(stats["pending_approval"], 1)

    def test_08_correct_sla_statistics(self):
        """Admin dashboard accurately identifies overdue and critical SLA tickets."""
        with self.app.app_context():
            now = datetime.utcnow()
            t_overdue = Ticket(
                ticket_number="TKT-OD", customer_id=self.customer_id, subject="Overdue", description="Desc",
                status=Ticket.STATUS_OPEN, sla_deadline=now - timedelta(minutes=10)
            )
            t_crit = Ticket(
                ticket_number="TKT-CR", customer_id=self.customer_id, subject="Critical", description="Desc",
                status=Ticket.STATUS_OPEN, sla_deadline=now + timedelta(minutes=30)
            )
            db.session.add_all([t_overdue, t_crit])
            db.session.commit()

            stats = get_admin_dashboard_stats()
            self.assertEqual(stats["overdue_tickets"], 1)
            self.assertEqual(stats["critical_tickets"], 1)

    def test_09_correct_ai_metrics(self):
        """Admin dashboard computes AI processing volume and score averages."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AI", customer_id=self.customer_id, subject="Sub", description="Desc",
                classification_confidence=0.85, rag_similarity_score=0.65
            )
            db.session.add(t)
            db.session.commit()

            stats = get_admin_dashboard_stats()
            self.assertEqual(stats["total_ai_processed"], 1)
            self.assertEqual(stats["avg_confidence"], 0.85)
            self.assertEqual(stats["avg_similarity"], 0.65)

    def test_10_admin_dashboard_http_200(self):
        """Admin dashboard page renders successfully for authenticated administrator."""
        self.login_user(self.admin_id)
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Admin Control Center", resp.data)

    def test_11_api_admin_stats_endpoint(self):
        """API /api/admin/stats returns valid JSON metrics."""
        self.login_user(self.admin_id)
        resp = self.client.get("/api/admin/stats")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertIn("stats", data)
        self.assertIn("total_customers", data["stats"])

    # ==========================================================================
    # 3. Agent Management & Safe Reassignment (Tests 12 - 18)
    # ==========================================================================

    def test_12_create_agent_success(self):
        """Administrator can create a new active support agent."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            new_agent = service_create_agent(
                admin_user=admin,
                full_name="Agent Gamma",
                email="agent_gamma@supportdesk.ai",
                password="SecurePass2026!",
                department="Technical",
                is_active=True,
            )
            self.assertIsNotNone(new_agent.id)
            self.assertEqual(new_agent.role, User.ROLE_AGENT)
            self.assertTrue(new_agent.check_password("SecurePass2026!"))
            self.assertTrue(new_agent.is_active)

    def test_13_create_agent_duplicate_email_rejected(self):
        """Creating an agent with an existing email raises ValueError."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            with self.assertRaises(ValueError):
                service_create_agent(
                    admin_user=admin,
                    full_name="Agent Duplicate",
                    email="agent_alpha@supportdesk.ai",  # Already exists
                    password="Password2026!",
                )

    def test_14_agent_listing_and_filtering(self):
        """Admin can list agents with search and active/inactive filtering."""
        with self.app.app_context():
            agents = get_admin_agents()
            self.assertEqual(len(agents), 2)

            filtered = get_admin_agents(search="Alpha")
            self.assertEqual(len(filtered), 1)
            self.assertEqual(filtered[0]["name"], "Agent Alpha")

    def test_15_toggle_agent_status(self):
        """Admin can activate or deactivate an agent."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            toggled = toggle_agent_status(admin, self.agent1_id)
            self.assertFalse(toggled.is_active)

            # Toggle back
            toggled2 = toggle_agent_status(admin, self.agent1_id)
            self.assertTrue(toggled2.is_active)

    def test_16_prevent_deactivating_last_active_admin(self):
        """System refuses to deactivate the sole active Administrator account."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            with self.assertRaises(ValueError):
                toggle_agent_status(admin, self.admin_id)

    def test_17_safe_bulk_reassignment_of_tickets(self):
        """Bulk reassigning tickets updates assignments and creates audit records."""
        with self.app.app_context():
            t1 = Ticket(ticket_number="TKT-RE1", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            t2 = Ticket(ticket_number="TKT-RE2", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add_all([t1, t2])
            db.session.commit()

            admin = db.session.get(User, self.admin_id)
            count = reassign_agent_tickets(admin, from_agent_id=self.agent1_id, to_agent_id=self.agent2_id, reason="Workload transfer")
            self.assertEqual(count, 2)

            # Verify tickets now assigned to agent 2
            db.session.refresh(t1)
            db.session.refresh(t2)
            self.assertEqual(t1.assigned_agent_id, self.agent2_id)
            self.assertEqual(t2.assigned_agent_id, self.agent2_id)

            # Verify assignment history records
            history = TicketAssignment.query.filter_by(ticket_id=t1.id).all()
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].previous_agent_id, self.agent1_id)
            self.assertEqual(history[0].new_agent_id, self.agent2_id)

    def test_18_api_create_agent_endpoint(self):
        """POST /api/admin/agents provisions agent via API."""
        self.login_user(self.admin_id)
        resp = self.client.post("/api/admin/agents", json={
            "full_name": "API Agent",
            "email": "api_agent@supportdesk.ai",
            "password": "Password2026!",
            "department": "Billing",
        })
        self.assertEqual(resp.status_code, 201)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["agent"]["email"], "api_agent@supportdesk.ai")

    # ==========================================================================
    # 4. Customer Management & Tier Adjustments (Tests 19 - 24)
    # ==========================================================================

    def test_19_customer_listing_and_filtering(self):
        """Admin can list customers with search and tier filters."""
        with self.app.app_context():
            customers = get_admin_customers()
            self.assertEqual(len(customers), 2)

            prem = get_admin_customers(tier="premium")
            self.assertEqual(len(prem), 1)
            self.assertEqual(prem[0]["email"], "customer_prem@example.com")

    def test_20_normal_to_premium_tier_elevation(self):
        """Admin can elevate a customer from Normal to Premium tier."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            updated = toggle_customer_tier(admin, self.customer_id)
            self.assertEqual(updated.customer_tier, User.TIER_PREMIUM)

    def test_21_premium_to_normal_tier_downgrade(self):
        """Admin can downgrade a customer from Premium to Normal tier."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            updated = toggle_customer_tier(admin, self.premium_customer_id)
            self.assertEqual(updated.customer_tier, User.TIER_NORMAL)

    def test_22_toggle_customer_status(self):
        """Admin can deactivate and reactivate customer accounts."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            updated = toggle_customer_status(admin, self.customer_id)
            self.assertFalse(updated.is_active)

            updated2 = toggle_customer_status(admin, self.customer_id)
            self.assertTrue(updated2.is_active)

    def test_23_customer_cannot_modify_own_tier(self):
        """Customer cannot call admin API to alter their own tier."""
        self.login_user(self.customer_id)
        resp = self.client.post(f"/api/admin/customers/{self.customer_id}/tier")
        self.assertEqual(resp.status_code, 403)

    def test_24_tier_change_preserves_ticket_history(self):
        """Elevating customer tier preserves existing ticket history and notes."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-HIST", customer_id=self.customer_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            t_id = t.id

            admin = db.session.get(User, self.admin_id)
            toggle_customer_tier(admin, self.customer_id)

            t_after = db.session.get(Ticket, t_id)
            self.assertIsNotNone(t_after)
            self.assertEqual(t_after.ticket_number, "TKT-HIST")

    # ==========================================================================
    # 5. Ticket Management & Assignment History (Tests 25 - 30)
    # ==========================================================================

    def test_25_admin_can_view_all_tickets(self):
        """Admin can inspect all tickets across agents and customers."""
        with self.app.app_context():
            t1 = Ticket(ticket_number="TKT-A1", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub 1", description="Desc")
            t2 = Ticket(ticket_number="TKT-A2", customer_id=self.premium_customer_id, assigned_agent_id=self.agent2_id, subject="Sub 2", description="Desc")
            db.session.add_all([t1, t2])
            db.session.commit()

            tickets = get_admin_tickets()
            self.assertEqual(len(tickets), 2)

    def test_26_assign_unassigned_ticket_to_agent(self):
        """Admin can assign an unassigned ticket to an active agent."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-UNAS", customer_id=self.customer_id, assigned_agent_id=None, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            admin = db.session.get(User, self.admin_id)
            updated = assign_ticket(admin, t.id, self.agent1_id, reason="First assignment")
            self.assertEqual(updated.assigned_agent_id, self.agent1_id)

            # Assignment record created
            history = TicketAssignment.query.filter_by(ticket_id=t.id).first()
            self.assertIsNotNone(history)
            self.assertIsNone(history.previous_agent_id)
            self.assertEqual(history.new_agent_id, self.agent1_id)
            self.assertEqual(history.admin_id, self.admin_id)

    def test_27_reassign_ticket_to_another_agent(self):
        """Admin can reassign ticket from Agent 1 to Agent 2."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-REASS", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            admin = db.session.get(User, self.admin_id)
            updated = assign_ticket(admin, t.id, self.agent2_id, reason="Specialty escalation")
            self.assertEqual(updated.assigned_agent_id, self.agent2_id)

            history = TicketAssignment.query.filter_by(ticket_id=t.id).first()
            self.assertEqual(history.previous_agent_id, self.agent1_id)
            self.assertEqual(history.new_agent_id, self.agent2_id)

    def test_28_reject_assignment_to_inactive_agent(self):
        """Assigning ticket to an inactive agent is rejected."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-INACT-ASSIGN", customer_id=self.customer_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            admin = db.session.get(User, self.admin_id)
            toggle_agent_status(admin, self.agent1_id)  # Deactivate agent 1

            with self.assertRaises(ValueError):
                assign_ticket(admin, t.id, self.agent1_id)

    def test_29_reject_assignment_to_invalid_user(self):
        """Assigning ticket to a customer or nonexistent user raises ValueError."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-BAD-AGENT", customer_id=self.customer_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            admin = db.session.get(User, self.admin_id)
            with self.assertRaises(ValueError):
                assign_ticket(admin, t.id, self.customer_id)  # Customer cannot receive tickets

    def test_30_internal_notes_visible_to_admin_in_api(self):
        """Admin ticket details API serializes internal notes with is_internal=True."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-ADMIN-NOTES", customer_id=self.customer_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            msg1 = TicketMessage(ticket_id=t.id, sender_name="Agent", sender_role="agent", body="Public note", is_internal=False)
            msg2 = TicketMessage(ticket_id=t.id, sender_name="Agent", sender_role="agent", body="SECRET_ADMIN_NOTE_123", is_internal=True)
            db.session.add_all([msg1, msg2])
            db.session.commit()
            t_id = t.id

        self.login_user(self.admin_id)
        resp = self.client.get(f"/api/admin/tickets/{t_id}")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        messages = data["ticket"]["messages"]
        self.assertEqual(len(messages), 2)
        note_bodies = [m["body"] for m in messages]
        self.assertIn("SECRET_ADMIN_NOTE_123", note_bodies)

    # ==========================================================================
    # 6. Knowledge Base Management & RAG Cache Synchronization (Tests 31 - 36)
    # ==========================================================================

    def test_31_create_kb_article_with_automatic_chunks(self):
        """Creating an article automatically partitions text into semantic chunks."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            art = create_kb_article(
                admin_user=admin,
                article_id="KB-TEST-NEW",
                title="SAML SSO Okta Integration",
                category="Technical",
                content="Step 1: Configure ACS URL in Okta.\n\nStep 2: Upload X.509 certificate to SupportDesk.",
            )
            self.assertIsNotNone(art.id)
            chunks = KBChunk.query.filter_by(article_id=art.id).all()
            self.assertEqual(len(chunks), 2)

    def test_32_update_kb_article_rechunks_content(self):
        """Updating article content regenerates chunks and invalidates cache."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            art = create_kb_article(admin, "KB-UP-1", "Original Title", "Technical", "Section 1 text.")
            self.assertEqual(len(art.chunks), 1)

            updated = update_kb_article(admin, "KB-UP-1", title="New Title", content="Sec 1.\n\nSec 2.\n\nSec 3.")
            self.assertEqual(updated.title, "New Title")
            chunks = KBChunk.query.filter_by(article_id=updated.id).all()
            self.assertEqual(len(chunks), 3)

    def test_33_article_deactivation_excludes_from_retrieval(self):
        """Deactivating an article excludes its chunks from Custom RAG retrieval."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            art = create_kb_article(
                admin,
                "KB-DEACT-TEST",
                "Rare Unique Keyword ZYX987",
                "Technical",
                "Special solution for rare keyword ZYX987 troubleshooting.",
            )

            # Retrieval should find it when active
            res1 = retrieve_relevant_chunks("rare keyword ZYX987", top_k=1)
            self.assertIsNotNone(res1.top_chunk)
            self.assertEqual(res1.top_chunk.article_id, "KB-DEACT-TEST")

            # Deactivate article
            toggle_kb_article_status(admin, "KB-DEACT-TEST")

            # Retrieval must NOT return the deactivated article
            res2 = retrieve_relevant_chunks("rare keyword ZYX987", top_k=1)
            if res2.top_chunk:
                self.assertNotEqual(res2.top_chunk.article_id, "KB-DEACT-TEST")

    def test_34_article_reactivation_restores_to_retrieval(self):
        """Reactivating a deactivated article restores it to the active RAG index."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            art = create_kb_article(admin, "KB-REACT", "Unique Topic ABC456", "Billing", "Topic ABC456 instructions.")
            toggle_kb_article_status(admin, "KB-REACT")  # Deactivate

            # Reactivate
            toggle_kb_article_status(admin, "KB-REACT")
            res = retrieve_relevant_chunks("Topic ABC456", top_k=1)
            self.assertIsNotNone(res.top_chunk)
            self.assertEqual(res.top_chunk.article_id, "KB-REACT")

    def test_35_safe_delete_kb_article(self):
        """Deleting an article removes it and cascades chunk cleanup."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            art = create_kb_article(admin, "KB-DEL", "Delete Me", "General", "Text content to be deleted.")
            art_id = art.id

            success = delete_kb_article(admin, "KB-DEL")
            self.assertTrue(success)
            self.assertIsNone(db.session.get(KBArticle, art_id))
            self.assertEqual(KBChunk.query.filter_by(article_id=art_id).count(), 0)

    def test_36_preserves_initial_seed_articles(self):
        """Verify the 14 seed articles are preserved and active."""
        with self.app.app_context():
            count = KBArticle.query.count()
            self.assertGreaterEqual(count, 14)
            active_count = KBArticle.query.filter_by(is_active=True).count()
            self.assertGreaterEqual(active_count, 14)

    # ==========================================================================
    # 7. Audit Logging & Security Guarantees (Tests 37 - 42)
    # ==========================================================================

    def test_37_audit_log_created_on_admin_actions(self):
        """Administrative actions automatically append records to AuditLog."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            log_admin_action(admin, "test_action", "ticket", 101, details={"note": "Test entry"})

            logs = get_audit_logs(action_type="test_action")
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0].target_entity_type, "ticket")
            self.assertEqual(logs[0].target_entity_id, "101")
            self.assertIn("Test entry", logs[0].details)

    def test_38_audit_logs_never_contain_passwords(self):
        """Audit logging automatically scrubs password and sensitive keys."""
        with self.app.app_context():
            admin = db.session.get(User, self.admin_id)
            log_admin_action(admin, "user_update", "user", 1, details={
                "username": "rohit",
                "password": "SuperSecretPassword123!",
                "api_key": "xyz987654321",
            })

            log = get_audit_logs(action_type="user_update")[0]
            self.assertNotIn("SuperSecretPassword123!", log.details)
            self.assertNotIn("xyz987654321", log.details)
            self.assertIn("[REDACTED]", log.details)

    def test_39_csrf_protection_on_admin_post_endpoints(self):
        """POST to admin endpoints without CSRF token is rejected when CSRF is enabled."""
        csrf_app = create_app("development")
        csrf_app.config["TESTING"] = True
        csrf_app.config["WTF_CSRF_ENABLED"] = True
        csrf_client = csrf_app.test_client()

        with csrf_app.app_context():
            admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
            admin_id = admin.id

        with csrf_client.session_transaction() as sess:
            sess["_user_id"] = str(admin_id)
            sess["_fresh"] = True

        resp = csrf_client.post("/admin/agents/new", data={
            "full_name": "No CSRF Agent",
            "email": "nocsrf@test.com",
            "password": "Password2026!",
        })
        self.assertEqual(resp.status_code, 400)

    def test_40_no_password_hashes_in_admin_api_responses(self):
        """Admin API responses never serialize password_hash fields."""
        self.login_user(self.admin_id)
        resp = self.client.get("/api/admin/agents")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("password_hash", resp.get_data(as_text=True))
        self.assertNotIn("pbkdf2:sha256", resp.get_data(as_text=True))

    def test_41_no_langchain_imports_or_dependencies(self):
        """Strict architectural rule: zero LangChain packages exist or are imported."""
        import sys
        for mod in list(sys.modules.keys()):
            self.assertFalse(mod.startswith("langchain"), f"Forbidden LangChain module found: {mod}")

    def test_42_no_demo_records_in_real_database(self):
        """Fresh isolated database contains only the initialized Admin and zero tickets."""
        clean_app = create_app("testing")
        clean_app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        with clean_app.app_context():
            db.create_all()
            from app.services.admin_init_service import init_first_admin
            init_first_admin()

            ticket_count = Ticket.query.count()
            self.assertEqual(ticket_count, 0, f"Demo tickets found in database: {ticket_count}")
            admin_user = User.query.filter_by(role=User.ROLE_ADMIN).first()
            self.assertIsNotNone(admin_user)
            self.assertEqual(admin_user.email, "admin@supportdesk.ai")
            db.session.remove()
            db.drop_all()


if __name__ == "__main__":
    unittest.main()
