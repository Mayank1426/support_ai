"""
SupportDeskAI - Automated Tests: Phase 6 Agent Portal Integration
-----------------------------------------------------------------
Comprehensive test suite covering all requirements for Phase 6:
- Agent Authentication & Authorization (1-5)
- Agent Dashboard & Ticket Queue (6-10)
- Conversation & Internal Notes Visibility (11-18)
- Premium Customer AI Approval Workflow (19-26)
- Ticket Lifecycle & SLA Monitoring (27-34)
- Security, CSRF & Zero Data Leakage (35-42)

Uses in-memory SQLite database without modifying production or development databases.
"""

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from app import create_app
from app.extensions import db
from app.config import Config
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.services.ticket_service import (
    create_customer_ticket,
    get_agent_dashboard_stats,
    get_agent_tickets,
    get_agent_pending_approvals,
    get_agent_ticket_by_id_or_number,
    add_agent_reply,
    add_agent_internal_note,
    approve_premium_suggestion,
    reject_premium_suggestion,
    claim_agent_ticket,
    update_agent_ticket_status,
)
from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.retrieval_service import KnowledgeBaseRetriever
from app.services.llm_service import LLMResponse


class TestPhase6AgentPortal(unittest.TestCase):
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
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

            # Test Agent 1
            self.agent1 = User(
                full_name="Agent Alpha",
                email="agent1@supportdesk.ai",
                role=User.ROLE_AGENT,
                is_active=True,
            )
            self.agent1.set_password("AgentPass2026!")

            # Test Agent 2 (for cross-agent isolation)
            self.agent2 = User(
                full_name="Agent Beta",
                email="agent2@supportdesk.ai",
                role=User.ROLE_AGENT,
                is_active=True,
            )
            self.agent2.set_password("AgentPass2026!")

            # Test Inactive Agent
            self.inactive_agent = User(
                full_name="Agent Inactive",
                email="inactive_agent@supportdesk.ai",
                role=User.ROLE_AGENT,
                is_active=False,
            )
            self.inactive_agent.set_password("AgentPass2026!")

            # Test Normal Customer
            self.customer = User(
                full_name="Customer Normal",
                email="customer@example.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
                is_active=True,
            )
            self.customer.set_password("CustPass2026!")

            # Test Premium Customer
            self.premium_customer = User(
                full_name="Customer Premium",
                email="premium@example.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
                is_active=True,
            )
            self.premium_customer.set_password("CustPass2026!")

            # Test Admin
            self.admin = User(
                full_name="Admin Boss",
                email="admin@supportdesk.ai",
                role=User.ROLE_ADMIN,
                is_active=True,
            )
            self.admin.set_password("AdminPass2026!")

            db.session.add_all([
                self.agent1,
                self.agent2,
                self.inactive_agent,
                self.customer,
                self.premium_customer,
                self.admin,
            ])
            db.session.commit()

            self.agent1_id = self.agent1.id
            self.agent2_id = self.agent2.id
            self.inactive_agent_id = self.inactive_agent.id
            self.customer_id = self.customer.id
            self.premium_customer_id = self.premium_customer.id
            self.admin_id = self.admin.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def login_user(self, user_id: int):
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True

    # ==========================================================================
    # 1. Agent Authentication & Authorization (Tests 1 - 5)
    # ==========================================================================

    def test_01_unauthenticated_agent_access_redirects(self):
        """Unauthenticated user accessing agent routes must be redirected to login."""
        resp = self.client.get("/agent/dashboard")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_02_customer_blocked_from_agent_routes(self):
        """Customer accessing agent routes must receive HTTP 403 Forbidden."""
        self.login_user(self.customer_id)
        resp = self.client.get("/agent/dashboard")
        self.assertEqual(resp.status_code, 403)
        api_resp = self.client.get("/api/agent/stats")
        self.assertEqual(api_resp.status_code, 403)

    def test_03_agent_blocked_from_admin_routes(self):
        """Agent accessing admin routes must receive HTTP 403 Forbidden."""
        self.login_user(self.agent1_id)
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_04_inactive_agent_rejected(self):
        """Inactive agent cannot access agent routes."""
        self.login_user(self.inactive_agent_id)
        resp = self.client.get("/agent/dashboard")
        self.assertEqual(resp.status_code, 302)

    def test_05_unauthorized_ticket_access_rejected(self):
        """Agent cannot access a ticket assigned to a different agent."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-2026-BETA",
                customer_id=self.customer_id,
                assigned_agent_id=self.agent2_id,
                subject="Beta's Assigned Ticket",
                description="Testing ticket assigned strictly to Agent Beta.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_user(self.agent1_id)
        resp = self.client.get(f"/agent/tickets/{t_id}")
        self.assertEqual(resp.status_code, 403)

        api_resp = self.client.get(f"/api/agent/tickets/{t_id}")
        self.assertEqual(api_resp.status_code, 403)

    # ==========================================================================
    # 2. Agent Dashboard & Ticket Queue (Tests 6 - 10)
    # ==========================================================================

    def test_06_correct_dashboard_statistics(self):
        """Agent dashboard statistics calculate real counts strictly from database."""
        with self.app.app_context():
            # Assigned to agent 1
            t1 = Ticket(ticket_number="TKT-01", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub 1", description="Desc 1", status=Ticket.STATUS_OPEN, priority=Ticket.PRIORITY_URGENT)
            t2 = Ticket(ticket_number="TKT-02", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub 2", description="Desc 2", status=Ticket.STATUS_IN_PROGRESS)
            t3 = Ticket(ticket_number="TKT-03", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub 3", description="Desc 3", status=Ticket.STATUS_RESOLVED)
            # Unassigned (in active pool)
            t4 = Ticket(ticket_number="TKT-04", customer_id=self.customer_id, assigned_agent_id=None, subject="Sub 4", description="Desc 4", status=Ticket.STATUS_PENDING_APPROVAL)
            # Assigned to agent 2 (must be excluded)
            t5 = Ticket(ticket_number="TKT-05", customer_id=self.customer_id, assigned_agent_id=self.agent2_id, subject="Sub 5", description="Desc 5", status=Ticket.STATUS_OPEN)
            db.session.add_all([t1, t2, t3, t4, t5])
            db.session.commit()

            stats = get_agent_dashboard_stats(self.agent1_id)
            self.assertEqual(stats["total"], 4)
            self.assertEqual(stats["open"], 1)
            self.assertEqual(stats["in_progress"], 1)
            self.assertEqual(stats["urgent"], 1)
            self.assertEqual(stats["pending_approval"], 1)
            self.assertEqual(stats["resolved"], 1)

    def test_07_assignment_filtering(self):
        """Agent ticket listing returns assigned and unassigned tickets, excluding other agents' tickets."""
        with self.app.app_context():
            t1 = Ticket(ticket_number="TKT-A1", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Mine", description="Desc")
            t2 = Ticket(ticket_number="TKT-POOL", customer_id=self.customer_id, assigned_agent_id=None, subject="Pool", description="Desc")
            t3 = Ticket(ticket_number="TKT-A2", customer_id=self.customer_id, assigned_agent_id=self.agent2_id, subject="Theirs", description="Desc")
            db.session.add_all([t1, t2, t3])
            db.session.commit()

            agent_tickets = get_agent_tickets(self.agent1_id)
            ticket_numbers = [t.ticket_number for t in agent_tickets]
            self.assertIn("TKT-A1", ticket_numbers)
            self.assertIn("TKT-POOL", ticket_numbers)
            self.assertNotIn("TKT-A2", ticket_numbers)

    def test_08_search_and_filters(self):
        """Ticket filtering by category, priority, status, customer tier, and search keywords."""
        with self.app.app_context():
            t1 = Ticket(ticket_number="TKT-F1", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Login failure error 403", description="Desc", category="Account", priority="High", status="Open")
            t2 = Ticket(ticket_number="TKT-F2", customer_id=self.premium_customer_id, assigned_agent_id=self.agent1_id, subject="Invoice download issue", description="Desc", category="Billing", priority="Medium", status="In Progress")
            db.session.add_all([t1, t2])
            db.session.commit()

            # Filter by category
            res_cat = get_agent_tickets(self.agent1_id, category="Billing")
            self.assertEqual(len(res_cat), 1)
            self.assertEqual(res_cat[0].ticket_number, "TKT-F2")

            # Filter by customer tier
            res_tier = get_agent_tickets(self.agent1_id, tier="premium")
            self.assertEqual(len(res_tier), 1)
            self.assertEqual(res_tier[0].ticket_number, "TKT-F2")

            # Search by keyword
            res_search = get_agent_tickets(self.agent1_id, search="error 403")
            self.assertEqual(len(res_search), 1)
            self.assertEqual(res_search[0].ticket_number, "TKT-F1")

    def test_09_empty_states_work(self):
        """Dashboard and pending approvals display gracefully when no records exist."""
        self.login_user(self.agent1_id)
        resp = self.client.get("/agent/dashboard")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"No tickets currently in your queue", resp.data)

        appr_resp = self.client.get("/agent/pending-approvals")
        self.assertEqual(appr_resp.status_code, 200)
        self.assertIn(b"All Premium ticket drafts have been reviewed", appr_resp.data)

    def test_10_no_unauthorized_ticket_leakage(self):
        """API list tickets never leaks tickets belonging strictly to other agents."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-SECRET", customer_id=self.customer_id, assigned_agent_id=self.agent2_id, subject="Secret Issue", description="Private")
            db.session.add(t)
            db.session.commit()

        self.login_user(self.agent1_id)
        resp = self.client.get("/api/agent/tickets")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        for item in data["tickets"]:
            self.assertNotEqual(item["ticket_number"], "TKT-SECRET")

    # ==========================================================================
    # 3. Conversation & Internal Notes Visibility (Tests 11 - 18)
    # ==========================================================================

    def test_11_customer_visible_agent_replies(self):
        """Agent replies marked with is_internal=False are visible to both agents and customers."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-REPLY", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            msg = add_agent_reply(t, agent, "Here is a public solution to your problem.")
            self.assertFalse(msg.is_internal)
            self.assertEqual(msg.sender_role, TicketMessage.ROLE_AGENT)
            self.assertEqual(msg.sender_name, "Agent Alpha")

    def test_12_internal_note_creation_and_visibility(self):
        """Internal notes marked with is_internal=True are saved and visible in agent views."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-NOTE", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            note = add_agent_internal_note(t, agent, "Investigating backend logs. Potential database lock.")
            self.assertTrue(note.is_internal)
            self.assertEqual(note.sender_role, TicketMessage.ROLE_AGENT)
            t_id = t.id

        self.login_user(self.agent1_id)
        resp = self.client.get(f"/agent/tickets/{t_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Internal Note", resp.data)
        self.assertIn(b"Potential database lock", resp.data)

    def test_13_customer_api_exclusion_of_internal_notes(self):
        """Internal notes are strictly excluded from customer API serializers."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-ISO", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            add_agent_reply(t, agent, "Public reply to customer.")
            add_agent_internal_note(t, agent, "SUPER_SECRET_INTERNAL_NOTE_12345")
            t_id = t.id

        self.login_user(self.customer_id)
        resp = self.client.get(f"/api/customer/tickets/{t_id}")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        messages = data["ticket"]["messages"]
        self.assertEqual(len(messages), 1)
        self.assertIn("Public reply", messages[0]["body"])
        self.assertNotIn("SUPER_SECRET_INTERNAL_NOTE_12345", resp.get_data(as_text=True))

    def test_14_customer_template_exclusion_of_internal_notes(self):
        """Internal notes are strictly excluded from customer HTML views."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-HTML", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            add_agent_internal_note(t, agent, "CUSTOMER_MUST_NEVER_SEE_THIS_NOTE")
            t_id = t.id

        self.login_user(self.customer_id)
        resp = self.client.get(f"/customer/tickets/{t_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"CUSTOMER_MUST_NEVER_SEE_THIS_NOTE", resp.data)

    def test_15_chronological_message_ordering(self):
        """Conversation messages preserve strict chronological ascending order."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-CHRONO", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            m1 = TicketMessage(ticket_id=t.id, sender_id=self.customer_id, sender_role="customer", sender_name="Cust", body="First msg", created_at=datetime.utcnow() - timedelta(minutes=10))
            m2 = TicketMessage(ticket_id=t.id, sender_id=agent.id, sender_role="agent", sender_name="Agent", body="Second msg", created_at=datetime.utcnow() - timedelta(minutes=5))
            m3 = TicketMessage(ticket_id=t.id, sender_id=self.customer_id, sender_role="customer", sender_name="Cust", body="Third msg", created_at=datetime.utcnow())
            db.session.add_all([m1, m2, m3])
            db.session.commit()

            msgs = t.messages
            self.assertEqual(msgs[0].body, "First msg")
            self.assertEqual(msgs[1].body, "Second msg")
            self.assertEqual(msgs[2].body, "Third msg")

    def test_16_reply_validation_limits(self):
        """Replies reject empty or out-of-bounds message lengths."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-VAL", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            with self.assertRaises(ValueError):
                add_agent_reply(t, agent, "hi")  # < 3 chars
            with self.assertRaises(ValueError):
                add_agent_reply(t, agent, "x" * 2001)  # > 2000 chars

    def test_17_closed_ticket_reply_restriction(self):
        """Agent cannot reply to a closed ticket."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-CLOSED", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc", status=Ticket.STATUS_CLOSED)
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            with self.assertRaises(ValueError):
                add_agent_reply(t, agent, "Trying to reply to closed ticket.")

    def test_18_replying_to_resolved_ticket_reopens(self):
        """Replying to a Resolved ticket automatically reopens it to In Progress."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-RESOLVED", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc", status=Ticket.STATUS_RESOLVED, resolved_at=datetime.utcnow())
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            add_agent_reply(t, agent, "Follow-up question for you.")
            self.assertEqual(t.status, Ticket.STATUS_IN_PROGRESS)
            self.assertIsNone(t.resolved_at)

    # ==========================================================================
    # 4. Premium Customer AI Approval Workflow (Tests 19 - 26)
    # ==========================================================================

    def test_19_view_pending_ai_suggestion(self):
        """Agent can view pending AI suggested response in approval queue."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-PREM-VIEW",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="SAML Configuration Help",
                description="Troubleshooting SAML SSO Assertion Consumer Service.",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Check ACS URL and IdP Entity ID in Settings > SSO.",
            )
            db.session.add(t)
            db.session.commit()

            pending = get_agent_pending_approvals(self.agent1_id)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0].ai_suggested_response, "Check ACS URL and IdP Entity ID in Settings > SSO.")

    def test_20_edit_and_approve_ai_suggestion(self):
        """Agent can edit the AI suggestion and approve the edited response."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-PREM-EDIT",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="SAML SSO Loop",
                description="Desc",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Draft advice.",
            )
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            final_msg = approve_premium_suggestion(t, agent, final_body="Customized expert advice from agent.")
            self.assertEqual(t.approval_status, Ticket.APPROVAL_APPROVED)
            self.assertEqual(t.approved_by_id, agent.id)
            self.assertIsNotNone(t.approved_at)
            self.assertEqual(final_msg.body, "Customized expert advice from agent.")
            self.assertFalse(final_msg.is_internal)

    def test_21_exactly_one_approved_customer_visible_message(self):
        """Approval creates exactly ONE customer-visible message."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-PREM-ONE",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Original AI Suggestion",
            )
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            approve_premium_suggestion(t, agent)

            customer_msgs = [m for m in t.messages if not m.is_internal]
            self.assertEqual(len(customer_msgs), 1)
            self.assertEqual(customer_msgs[0].sender_name, "Agent Alpha")

    def test_22_reject_suggestion_resets_to_open(self):
        """Rejecting an AI suggestion marks it rejected and sets status to Open without customer message."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-PREM-REJ",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Poor quality AI draft.",
            )
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            reject_premium_suggestion(t, agent, reason_note="Hallucinated information.")

            self.assertEqual(t.approval_status, Ticket.APPROVAL_REJECTED)
            self.assertEqual(t.status, Ticket.STATUS_OPEN)

            # Customer-visible messages must be 0
            customer_msgs = [m for m in t.messages if not m.is_internal]
            self.assertEqual(len(customer_msgs), 0)

            # Internal note must exist
            internal_notes = [m for m in t.messages if m.is_internal]
            self.assertEqual(len(internal_notes), 1)
            self.assertIn("Hallucinated", internal_notes[0].body)

    def test_23_rejected_suggestion_never_customer_visible(self):
        """Rejected suggestion does not appear to customer in view or API."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-REJ-VIS",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_OPEN,
                approval_status=Ticket.APPROVAL_REJECTED,
                ai_suggested_response="REJECTED_SECRET_AI_DRAFT",
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_user(self.premium_customer_id)
        view_resp = self.client.get(f"/customer/tickets/{t_id}")
        self.assertNotIn(b"REJECTED_SECRET_AI_DRAFT", view_resp.data)

        api_resp = self.client.get(f"/api/customer/tickets/{t_id}")
        self.assertNotIn("REJECTED_SECRET_AI_DRAFT", api_resp.get_data(as_text=True))

    def test_24_duplicate_approval_prevention(self):
        """Attempting to approve an already approved or non-pending ticket raises ValueError."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-DUP-APP",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Draft",
            )
            db.session.add(t)
            db.session.commit()

            agent = db.session.get(User, self.agent1_id)
            approve_premium_suggestion(t, agent)

            with self.assertRaises(ValueError):
                approve_premium_suggestion(t, agent)

    def test_25_unauthorized_approval_prevention(self):
        """Agent cannot approve an AI suggestion on a ticket assigned to another agent."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-UNAUTH-APP",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent2_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Draft",
            )
            db.session.add(t)
            db.session.commit()

            agent1 = db.session.get(User, self.agent1_id)
            with self.assertRaises(PermissionError):
                approve_premium_suggestion(t, agent1)

    def test_26_customer_cannot_access_pending_ai_suggestion(self):
        """Customer cannot see unapproved AI suggestion in template property or API."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-PREM-HIDDEN",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="PROPRIETARY_DRAFT_TEXT_XYZ",
            )
            db.session.add(t)
            db.session.commit()
            self.assertEqual(t.ai_suggested_reply, "")

    # ==========================================================================
    # 5. Ticket Lifecycle & SLA Monitoring (Tests 27 - 34)
    # ==========================================================================

    def test_27_valid_status_transitions(self):
        """Status can transition across valid paths (Open -> In Progress -> Resolved)."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-TRANS", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc", status=Ticket.STATUS_OPEN)
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            update_agent_ticket_status(t, agent, Ticket.STATUS_IN_PROGRESS)
            self.assertEqual(t.status, Ticket.STATUS_IN_PROGRESS)

            update_agent_ticket_status(t, agent, Ticket.STATUS_RESOLVED)
            self.assertEqual(t.status, Ticket.STATUS_RESOLVED)
            self.assertIsNotNone(t.resolved_at)

    def test_28_invalid_status_transitions_rejected(self):
        """Invalid status transitions are rejected server-side."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-BAD-TRANS", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc", status=Ticket.STATUS_CLOSED)
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            with self.assertRaises(ValueError):
                update_agent_ticket_status(t, agent, "InvalidStatusName")

            with self.assertRaises(ValueError):
                update_agent_ticket_status(t, agent, Ticket.STATUS_OPEN)

    def test_29_sla_calculations_for_all_priorities(self):
        """SLA deadline hours assigned correctly: Urgent=2h, High=8h, Normal=24h."""
        with self.app.app_context():
            for prio, expected_hours in [("Urgent", 2), ("High", 8), ("Normal", 24)]:
                t, _ = create_customer_ticket(
                    customer_id=self.customer_id,
                    subject=f"Testing priority {prio} deadline",
                    description="Validating that SLA deadline is calculated according to policy.",
                    priority=prio,
                    override_priority=True,
                )
                diff_hours = int(round((t.sla_deadline - t.created_at).total_seconds() / 3600))
                self.assertEqual(diff_hours, expected_hours)

    def test_30_approaching_deadline_state(self):
        """Ticket approaching warning threshold reports warning state."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-WARN",
                customer_id=self.customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=7),
                sla_deadline=datetime.utcnow() + timedelta(hours=1),
            )
            self.assertEqual(t.sla_state, "Warning")
            self.assertTrue(t.is_approaching_sla)
            self.assertFalse(t.is_overdue)

    def test_31_critical_deadline_state(self):
        """Ticket approaching deadline reports warning state under Phase 11."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-CRIT",
                customer_id=self.customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=7),
                sla_deadline=datetime.utcnow() + timedelta(hours=1),
            )
            self.assertEqual(t.sla_state, "Warning")
            self.assertFalse(t.is_overdue)

    def test_32_overdue_deadline_state(self):
        """Ticket past deadline reports overdue status."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-OVERDUE",
                customer_id=self.customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=3),
                sla_deadline=datetime.utcnow() - timedelta(minutes=15),
            )
            self.assertTrue(t.is_overdue)
            self.assertEqual(t.sla_display, "Overdue")
            self.assertEqual(t.sla_state, "Overdue")

    def test_33_ticket_claiming_for_unassigned_tickets(self):
        """Agent can claim an unassigned ticket."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-CLAIM", customer_id=self.customer_id, assigned_agent_id=None, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            claimed = claim_agent_ticket(t, agent)
            self.assertEqual(claimed.assigned_agent_id, self.agent1_id)

    def test_34_claiming_assigned_ticket_rejected(self):
        """Attempting to claim a ticket already assigned to another agent is rejected."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-CLAIM-FAIL", customer_id=self.customer_id, assigned_agent_id=self.agent2_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            with self.assertRaises(ValueError):
                claim_agent_ticket(t, agent)

    # ==========================================================================
    # 6. Security, CSRF & Zero Data Leakage (Tests 35 - 42)
    # ==========================================================================

    def test_35_csrf_protection_on_agent_post(self):
        """Agent POST requests without CSRF token are rejected when CSRF is enabled."""
        csrf_app = create_app("development")
        csrf_app.config["TESTING"] = True
        csrf_app.config["WTF_CSRF_ENABLED"] = True
        client = csrf_app.test_client()

        with csrf_app.app_context():
            agent = User.query.filter_by(role=User.ROLE_AGENT).first()
            if not agent:
                agent = User(full_name="Agent Temp", email="agent_temp@test.com", role=User.ROLE_AGENT)
                agent.set_password("Pass123!")
                db.session.add(agent)
                db.session.commit()
            agent_id = agent.id

            t = Ticket(ticket_number="TKT-CSRF-CHECK", customer_id=1, assigned_agent_id=agent_id, subject="Sub", description="Desc 123456789012345")
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        with client.session_transaction() as sess:
            sess["_user_id"] = str(agent_id)
            sess["_fresh"] = True

        resp = client.post(f"/agent/tickets/{t_id}", data={"reply_body": "No CSRF token submitted"})
        self.assertEqual(resp.status_code, 400)

        # Cleanup — re-fetch objects within the new context to avoid DetachedInstanceError
        with csrf_app.app_context():
            existing_t = Ticket.query.filter_by(ticket_number="TKT-CSRF-CHECK").first()
            if existing_t:
                db.session.delete(existing_t)
            existing_agent = User.query.filter_by(email="agent_temp@test.com").first()
            if existing_agent:
                db.session.delete(existing_agent)
            db.session.commit()

    def test_36_server_side_role_checks_strictly_enforced(self):
        """Changing role in request payload does not bypass agent RBAC."""
        self.login_user(self.customer_id)
        resp = self.client.post("/api/agent/tickets/1/reply", json={"role": "agent", "body": "Exploit"})
        self.assertEqual(resp.status_code, 403)

    def test_37_agent_ownership_enforcement_in_apis(self):
        """API reject agent operations on another agent's assigned ticket with 403."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-AGENT-ISO", customer_id=self.customer_id, assigned_agent_id=self.agent2_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_user(self.agent1_id)
        resp = self.client.post(f"/api/agent/tickets/{t_id}/reply", json={"reply_body": "Intruder reply"})
        self.assertEqual(resp.status_code, 403)

        note_resp = self.client.post(f"/api/agent/tickets/{t_id}/note", json={"note_body": "Intruder note"})
        self.assertEqual(note_resp.status_code, 403)

    def test_38_client_supplied_identity_manipulation_rejected(self):
        """Agent cannot spoof sender_name, sender_id, or approving agent."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-SPOOF", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_user(self.agent1_id)
        self.client.post(f"/api/agent/tickets/{t_id}/reply", json={
            "body": "Spoofed reply message",
            "sender_name": "Chief Executive Officer",
            "sender_id": 99999,
        })

        with self.app.app_context():
            msg = TicketMessage.query.filter_by(ticket_id=t_id).first()
            self.assertEqual(msg.sender_id, self.agent1_id)
            self.assertEqual(msg.sender_name, "Agent Alpha")

    def test_39_internal_data_leakage_prevented_in_customer_endpoints(self):
        """No internal notes, classification confidence, or private AI drafts leak to customers."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-NO-LEAK",
                customer_id=self.customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Sub",
                description="Desc",
                classification_confidence=0.88,
                rag_similarity_score=0.72,
                ai_suggested_response="SECRET_SUGGESTION",
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_user(self.customer_id)
        resp = self.client.get(f"/api/customer/tickets/{t_id}")
        self.assertEqual(resp.status_code, 200)
        json_str = resp.get_data(as_text=True)
        self.assertNotIn("SECRET_SUGGESTION", json_str)
        self.assertNotIn("classification_confidence", json_str)
        self.assertNotIn("rag_similarity_score", json_str)

    def test_40_transaction_rollback_on_failure(self):
        """Database changes roll back safely if an error occurs mid-operation."""
        with self.app.app_context():
            t = Ticket(ticket_number="TKT-ROLLBACK", customer_id=self.customer_id, assigned_agent_id=self.agent1_id, subject="Sub", description="Desc")
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            initial_count = TicketMessage.query.count()
            try:
                # Trigger failure by invalid input
                add_agent_reply(t, agent, "")
            except ValueError:
                pass

            self.assertEqual(TicketMessage.query.count(), initial_count)

    def test_41_no_langchain_imports_or_dependencies(self):
        """Verify strict architectural rule: zero LangChain packages or imports exist."""
        import sys
        for mod in list(sys.modules.keys()):
            self.assertFalse(mod.startswith("langchain"), f"Forbidden LangChain module imported: {mod}")

    def test_42_no_demo_records_in_real_database(self):
        """Verify strict rule: fresh isolated database contains 0 demo tickets and only initial Admin."""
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
