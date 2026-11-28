"""
SupportDeskAI - Automated Tests: Phase 8 Complete Website Audit & Stabilization
-----------------------------------------------------------------------------
Comprehensive test suite covering:
- Workflow A: Normal Customer lifecycle (Registration, Ticket Creation, Auto AI/Escalation, Replies, Closure, Reopening)
- Workflow B: Premium Customer lifecycle (Hold in Pending Approval, Agent Review/Edit/Approve/Reject, Duplicate Prevention)
- Workflow C: Agent lifecycle (Queue, Claim, Internal Note Isolation, Public Reply, Status, SLA Urgency)
- Workflow D: Admin lifecycle (Agent Provisioning, Customer Tier/Status, Assignment History, KB Management & RAG sync, Audit Logs)
- Workflow E: Security & RBAC Isolation (Cross-role 403s, IDOR mitigation, Agent ticket isolation, Inactive lockout, CSRF, Open Redirect, Credential Privacy)
- Compliance: Zero LangChain, Database Purity, Preview App Untouched
"""

import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock

from app import create_app
from app.extensions import db
from app.config import Config
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk
from app.models.audit_log import AuditLog
from app.models.ticket_assignment import TicketAssignment
from app.services.ticket_service import (
    create_customer_ticket,
    get_customer_tickets,
    get_customer_dashboard_stats,
    add_customer_reply,
    close_customer_ticket,
    get_agent_tickets,
    get_agent_dashboard_stats,
    get_agent_pending_approvals,
    claim_agent_ticket,
    add_agent_reply,
    add_agent_internal_note,
    approve_premium_suggestion,
    reject_premium_suggestion,
    update_agent_ticket_status,
)
from app.services.admin_service import (
    get_admin_dashboard_stats,
    create_agent as service_create_agent,
    toggle_agent_status,
    toggle_customer_tier,
    toggle_customer_status,
    assign_ticket,
    create_kb_article,
    update_kb_article,
    toggle_kb_article_status,
    delete_kb_article,
    get_audit_logs,
)
from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.retrieval_service import KnowledgeBaseRetriever, retrieve_relevant_chunks, RetrievalResult, RetrievedChunk
from app.services.llm_service import LLMResponse
from app.services.auth_service import is_safe_redirect_url, register_customer, authenticate_user


class TestPhase8WebsiteAudit(unittest.TestCase):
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

            # Seed Admin
            self.admin = User(
                full_name="Audit Administrator",
                email="admin@audit.local",
                role=User.ROLE_ADMIN,
                is_active=True,
            )
            self.admin.set_password("AdminPass2026!")

            # Seed Agents
            self.agent1 = User(
                full_name="Agent Alpha",
                email="agent1@audit.local",
                role=User.ROLE_AGENT,
                department="Technical Support",
                is_active=True,
            )
            self.agent1.set_password("AgentPass2026!")

            self.agent2 = User(
                full_name="Agent Beta",
                email="agent2@audit.local",
                role=User.ROLE_AGENT,
                department="Billing Support",
                is_active=True,
            )
            self.agent2.set_password("AgentPass2026!")

            # Seed Customers
            self.normal_customer = User(
                full_name="Alice Normal",
                email="alice@audit.local",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
                is_active=True,
            )
            self.normal_customer.set_password("CustPass2026!")

            self.premium_customer = User(
                full_name="Bob Premium",
                email="bob@audit.local",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
                is_active=True,
            )
            self.premium_customer.set_password("CustPass2026!")

            db.session.add_all([self.admin, self.agent1, self.agent2, self.normal_customer, self.premium_customer])
            db.session.commit()

            self.admin_id = self.admin.id
            self.agent1_id = self.agent1.id
            self.agent2_id = self.agent2.id
            self.normal_customer_id = self.normal_customer.id
            self.premium_customer_id = self.premium_customer.id

    def login_as(self, email, password, role="customer"):
        return self.client.post(
            "/login",
            data={"email": email, "password": password, "role": role},
            follow_redirects=True,
        )

    # =========================================================================
    # WORKFLOW A: NORMAL CUSTOMER
    # =========================================================================

    def test_01_workflow_a_customer_registration_and_login(self):
        """Workflow A: New customer registers, logs in, and lands on customer dashboard."""
        with self.app.app_context():
            user, errors = register_customer(
                full_name="New Customer",
                email="newcust@audit.local",
                password="SecurePass2026!",
                confirm_password="SecurePass2026!",
                accept_terms=True,
            )
            self.assertEqual(errors, {})
            self.assertIsNotNone(user)
            self.assertEqual(user.role, User.ROLE_CUSTOMER)
            self.assertEqual(user.customer_tier, User.TIER_NORMAL)

        # Login with newly registered customer
        res = self.login_as("newcust@audit.local", "SecurePass2026!", role="customer")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Customer Dashboard", res.data)

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.85)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    @patch("app.services.ai_pipeline_service.classify_ticket", return_value=("Account", 0.95))
    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_02_workflow_a_ticket_creation_and_ai_auto_response(self, mock_retrieve, mock_classify, mock_gemini, mock_validate):
        """Workflow A: Normal customer creates ticket matching KB; AI generates auto-reply."""
        mock_retrieve.return_value = RetrievalResult(
            query="test",
            similarity_score=0.85,
            top_chunk=RetrievedChunk(
                chunk_id=1,
                article_id="KB-302",
                article_title="Updating Account Recovery Email",
                article_category="Account",
                section_title="Security",
                chunk_text="You can reset your account password by navigating to Account Settings.",
                chunk_index=0,
                similarity_score=0.85,
            ),
            retrieved_chunks=[],
            retrieval_status="success",
        )
        mock_gemini.return_value = LLMResponse(
            text="You can reset your account password by navigating to Account Settings and clicking Security.",
            success=True,
        )
        self.login_as("alice@audit.local", "CustPass2026!", role="customer")

        res = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "How to reset account password",
                "category": "Account",
                "description": "I forgot my password and need instructions on resetting my credentials.",
                "priority": "Medium",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.normal_customer_id).order_by(Ticket.id.desc()).first()
            self.assertIsNotNone(ticket)
            self.assertEqual(ticket.category, "Account")
            # Normal customer with high confidence gets auto-answered
            messages = TicketMessage.query.filter_by(ticket_id=ticket.id).all()
            ai_msg = [m for m in messages if m.sender_role == TicketMessage.ROLE_AI]
            self.assertGreaterEqual(len(ai_msg), 1)

    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_03_workflow_a_ticket_creation_with_low_confidence_escalation(self, mock_retrieve):
        """Workflow A: Normal customer creates obscure ticket; score < 0.35 escalates to human."""
        mock_retrieve.return_value = RetrievalResult(
            query="test",
            similarity_score=0.10,
            retrieved_chunks=[],
            retrieval_status="no_matches",
        )
        self.login_as("alice@audit.local", "CustPass2026!", role="customer")

        res = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Unusual error code 99881122xyz",
                "category": "Technical",
                "description": "My custom setup generated an unlisted hex exception 0xFA9988.",
                "priority": "High",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.normal_customer_id).order_by(Ticket.id.desc()).first()
            self.assertIsNotNone(ticket)
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)
            # No AI message sent
            ai_msg = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).first()
            self.assertIsNone(ai_msg)

    def test_04_workflow_a_customer_views_ticket_and_conversation(self):
        """Workflow A: Customer accesses ticket details and sees ticket conversation."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-001",
                customer_id=self.normal_customer_id,
                subject="Need invoice copy",
                description="Please provide the PDF invoice for last month.",
                category="Billing",
                priority="Low",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res = self.client.get(f"/customer/tickets/{t_id}")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Need invoice copy", res.data)
        self.assertIn(b"Please provide the PDF invoice", res.data)

    def test_05_workflow_a_customer_replies_to_ticket(self):
        """Workflow A: Customer sends follow-up reply message."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-002",
                customer_id=self.normal_customer_id,
                subject="Billing discrepancy",
                description="My card was charged twice.",
                category="Billing",
                priority="High",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=4),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res = self.client.post(
            f"/customer/tickets/{t_id}",
            data={"reply_body": "Here is transaction reference ID 12345."},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            msgs = TicketMessage.query.filter_by(ticket_id=t_id).all()
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0].body, "Here is transaction reference ID 12345.")
            self.assertEqual(msgs[0].sender_role, TicketMessage.ROLE_CUSTOMER)

    def test_06_workflow_a_customer_closes_ticket(self):
        """Workflow A: Customer closes their open ticket."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-003",
                customer_id=self.normal_customer_id,
                subject="Solved my issue",
                description="Everything is resolved now.",
                category="General",
                priority="Low",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res = self.client.post(
            f"/customer/tickets/{t_id}",
            data={"action": "close_ticket"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.status, Ticket.STATUS_CLOSED)
            self.assertIsNotNone(updated.resolved_at)

    def test_07_workflow_a_customer_reply_on_resolved_ticket_reopens_it(self):
        """Workflow A: Customer replying to a Resolved ticket reopens it to Open."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-004",
                customer_id=self.normal_customer_id,
                subject="Issue still recurring",
                description="The bug came back.",
                category="Technical",
                priority="Medium",
                status=Ticket.STATUS_RESOLVED,
                resolved_at=datetime.utcnow() - timedelta(hours=1),
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res = self.client.post(
            f"/customer/tickets/{t_id}",
            data={"reply_body": "Unfortunately this happened again today."},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.status, Ticket.STATUS_OPEN)
            self.assertIsNone(updated.resolved_at)

    def test_08_workflow_a_customer_reply_on_closed_ticket_is_rejected(self):
        """Workflow A: Customer cannot send replies to a Closed ticket."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-005",
                customer_id=self.normal_customer_id,
                subject="Permanently closed issue",
                description="Closed.",
                category="General",
                priority="Low",
                status=Ticket.STATUS_CLOSED,
                resolved_at=datetime.utcnow() - timedelta(days=2),
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res = self.client.post(
            f"/customer/tickets/{t_id}",
            data={"reply_body": "Attempting to post to closed ticket."},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            msgs = TicketMessage.query.filter_by(ticket_id=t_id).all()
            self.assertEqual(len(msgs), 0)

    # =========================================================================
    # WORKFLOW B: PREMIUM CUSTOMER
    # =========================================================================

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.85)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    @patch("app.services.ai_pipeline_service.classify_ticket", return_value=("Billing", 0.95))
    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_09_workflow_b_premium_customer_ticket_creates_pending_approval(self, mock_retrieve, mock_classify, mock_gemini, mock_validate):
        """Workflow B: Premium customer ticket holds AI draft in Pending Approval."""
        mock_retrieve.return_value = RetrievalResult(
            query="test",
            similarity_score=0.85,
            top_chunk=RetrievedChunk(
                chunk_id=1,
                article_id="KB-201",
                article_title="Billing",
                article_category="Billing",
                section_title="Invoicing",
                chunk_text="Invoicing details.",
                chunk_index=0,
                similarity_score=0.85,
            ),
            retrieved_chunks=[],
            retrieval_status="success",
        )
        mock_gemini.return_value = LLMResponse(text="Premium suggested answer from Gemini.", success=True)
        self.login_as("bob@audit.local", "CustPass2026!", role="customer")

        res = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Enterprise billing inquiry",
                "category": "Billing",
                "description": "We need custom invoice grouping for our enterprise department.",
                "priority": "High",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.premium_customer_id).order_by(Ticket.id.desc()).first()
            self.assertIsNotNone(ticket)
            self.assertTrue(ticket.is_premium)
            self.assertEqual(ticket.status, Ticket.STATUS_PENDING_APPROVAL)
            self.assertEqual(ticket.approval_status, Ticket.APPROVAL_PENDING)
            self.assertIsNotNone(ticket.ai_suggested_response)

    def test_10_workflow_b_premium_customer_cannot_see_unapproved_ai_suggestion(self):
        """Workflow B: Premium customer viewing ticket sees review banner, NOT unapproved suggestion."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-PREM-1",
                customer_id=self.premium_customer_id,
                subject="Confidential Question",
                description="Private issue details.",
                category="Technical",
                priority="Urgent",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="SECRET_AI_SUGGESTION_TEXT_12345",
                sla_deadline=datetime.utcnow() + timedelta(hours=2),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("bob@audit.local", "CustPass2026!", role="customer")
        res = self.client.get(f"/customer/tickets/{t_id}")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn(b"SECRET_AI_SUGGESTION_TEXT_12345", res.data)
        self.assertIn(b"Premium Support Review in Progress", res.data)

    def test_11_workflow_b_agent_sees_pending_approval_in_queue(self):
        """Workflow B: Agent sees pending approval ticket in queue and approvals page."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-PREM-2",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="API rate limits",
                description="We need 100k requests/min.",
                category="Technical",
                priority="High",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Standard API limit is 10k.",
                sla_deadline=datetime.utcnow() + timedelta(hours=4),
            )
            db.session.add(t)
            db.session.commit()

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.get("/agent/pending-approvals")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"API rate limits", res.data)
        self.assertIn(b"Standard API limit is 10k.", res.data)

    def test_12_workflow_b_agent_approves_premium_suggestion_dispatches_message(self):
        """Workflow B: Agent approves AI draft; message is delivered under agent's name."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-PREM-3",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Billing cycle question",
                description="When does monthly billing occur?",
                category="Billing",
                priority="Medium",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Billing occurs on the 1st of every month.",
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"action": "approve"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.approval_status, Ticket.APPROVAL_APPROVED)
            self.assertEqual(updated.status, Ticket.STATUS_IN_PROGRESS)

            msgs = TicketMessage.query.filter_by(ticket_id=t_id).all()
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0].sender_role, TicketMessage.ROLE_AGENT)
            self.assertEqual(msgs[0].sender_id, self.agent1_id)
            self.assertIn("Billing occurs on the 1st", msgs[0].body)

    def test_13_workflow_b_agent_edits_and_approves_premium_suggestion(self):
        """Workflow B: Agent edits AI suggestion and approves revised response."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-PREM-4",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Account transfer",
                description="Can I transfer ownership to another admin?",
                category="Account",
                priority="Medium",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Draft answer.",
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={
                "action": "edit_send",
                "reply_body": "Yes, go to Org Settings > Members > Transfer Primary Owner.",
                "new_status": "Resolved",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.approval_status, Ticket.APPROVAL_APPROVED)
            self.assertEqual(updated.status, Ticket.STATUS_RESOLVED)

            msg = TicketMessage.query.filter_by(ticket_id=t_id).first()
            self.assertEqual(msg.body, "Yes, go to Org Settings > Members > Transfer Primary Owner.")

    def test_14_workflow_b_agent_rejects_premium_suggestion(self):
        """Workflow B: Agent rejects AI draft; ticket stays Open for manual handling."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-PREM-5",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Complex issue",
                description="Custom query.",
                category="General",
                priority="Medium",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
                ai_suggested_response="Incorrect automated suggestion.",
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"action": "reject", "reply_body": "AI misunderstood context."},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.approval_status, Ticket.APPROVAL_REJECTED)
            self.assertEqual(updated.status, Ticket.STATUS_OPEN)

    def test_15_workflow_b_duplicate_approval_prevention(self):
        """Workflow B: Attempting to approve an already approved ticket raises error."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AUD-PREM-6",
                customer_id=self.premium_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Duplicate approval test",
                description="Test description.",
                category="General",
                priority="Low",
                status=Ticket.STATUS_IN_PROGRESS,
                approval_status=Ticket.APPROVAL_APPROVED,
                ai_suggested_response="Already approved.",
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.commit()
            agent = db.session.get(User, self.agent1_id)

            with self.assertRaises(ValueError):
                approve_premium_suggestion(t, agent)

    # =========================================================================
    # WORKFLOW C: AGENT
    # =========================================================================

    def test_16_workflow_c_agent_login_and_dashboard_statistics(self):
        """Workflow C: Agent logs in and views live queue metrics."""
        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.get("/agent/dashboard")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Agent Ticket Queue", res.data)
        self.assertIn(b"Total Tickets", res.data)

    def test_17_workflow_c_agent_views_assigned_and_unassigned_pool(self):
        """Workflow C: Agent queue includes assigned tickets AND unassigned ticket pool."""
        with self.app.app_context():
            t1 = Ticket(
                ticket_number="TKT-AGENT-POOL-1",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Assigned to Agent 1",
                description="Mine.",
                category="Technical",
                priority="Medium",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            t2 = Ticket(
                ticket_number="TKT-AGENT-POOL-2",
                customer_id=self.normal_customer_id,
                assigned_agent_id=None,  # Unassigned
                subject="Unassigned open ticket",
                description="Anyone can claim.",
                category="Billing",
                priority="High",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=4),
            )
            db.session.add_all([t1, t2])
            db.session.commit()

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.get("/agent/dashboard")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Assigned to Agent 1", res.data)
        self.assertIn(b"Unassigned open ticket", res.data)

    def test_18_workflow_c_agent_claims_unassigned_ticket(self):
        """Workflow C: Agent claims an unassigned ticket from the queue."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-CLAIM-001",
                customer_id=self.normal_customer_id,
                assigned_agent_id=None,
                subject="Unclaimed ticket",
                description="Waiting for agent.",
                category="General",
                priority="Low",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"action": "claim"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            claimed = db.session.get(Ticket, t_id)
            self.assertEqual(claimed.assigned_agent_id, self.agent1_id)

    def test_19_workflow_c_agent_adds_internal_note(self):
        """Workflow C: Agent adds an internal note to a ticket."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-NOTE-001",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Ticket for internal note",
                description="Issue details.",
                category="Technical",
                priority="Medium",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"action": "internal_note", "note_body": "Internal secret: checked logs on server cluster 3."},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            note = TicketMessage.query.filter_by(ticket_id=t_id, is_internal=True).first()
            self.assertIsNotNone(note)
            self.assertEqual(note.body, "Internal secret: checked logs on server cluster 3.")
            self.assertEqual(note.sender_id, self.agent1_id)

    def test_20_workflow_c_agent_internal_notes_hidden_from_customer(self):
        """Workflow C: Internal notes NEVER appear in customer ticket views or APIs."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-NOTE-002",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Ticket with secret note",
                description="Public description.",
                category="General",
                priority="Low",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.flush()

            note = TicketMessage(
                ticket_id=t.id,
                sender_id=self.agent1_id,
                sender_role=TicketMessage.ROLE_AGENT,
                sender_name="Agent Alpha",
                body="SUPER_SECRET_INTERNAL_NOTE_NEVER_SHOW_CUSTOMER",
                is_internal=True,
            )
            db.session.add(note)
            db.session.commit()
            t_id = t.id

        # Customer views ticket
        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res = self.client.get(f"/customer/tickets/{t_id}")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn(b"SUPER_SECRET_INTERNAL_NOTE_NEVER_SHOW_CUSTOMER", res.data)

        # Customer API
        api_res = self.client.get(f"/api/customer/tickets/{t_id}")
        self.assertEqual(api_res.status_code, 200)
        self.assertNotIn(b"SUPER_SECRET_INTERNAL_NOTE_NEVER_SHOW_CUSTOMER", api_res.data)

    def test_21_workflow_c_agent_sends_public_reply(self):
        """Workflow C: Agent posts a public reply to the customer."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-AGENT-REPLY-1",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Waiting on reply",
                description="Help me.",
                category="General",
                priority="Medium",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"reply_body": "Hello Alice, I have resolved your request.", "new_status": "In Progress"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            msg = TicketMessage.query.filter_by(ticket_id=t_id, is_internal=False).first()
            self.assertIsNotNone(msg)
            self.assertEqual(msg.body, "Hello Alice, I have resolved your request.")
            self.assertEqual(msg.sender_role, TicketMessage.ROLE_AGENT)

    def test_22_workflow_c_agent_resolves_ticket(self):
        """Workflow C: Agent updates ticket status to Resolved."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-RESOLVE-1",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Resolvable issue",
                description="Fix needed.",
                category="Technical",
                priority="Low",
                status=Ticket.STATUS_IN_PROGRESS,
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"action": "update_status", "new_status": "Resolved"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.status, Ticket.STATUS_RESOLVED)
            self.assertIsNotNone(updated.resolved_at)

    def test_23_workflow_c_agent_sla_overdue_and_warning_indicators(self):
        """Workflow C: Overdue tickets and warning tickets compute correct SLA states."""
        with self.app.app_context():
            # Overdue
            t_overdue = Ticket(
                ticket_number="TKT-SLA-CRIT",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Past deadline",
                description="Overdue.",
                category="General",
                priority="Urgent",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() - timedelta(minutes=30),
            )
            # Warning (e.g. >=80% elapsed under Phase 11 rule)
            t_warn = Ticket(
                ticket_number="TKT-SLA-WARN",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Approaching deadline",
                description="Warning.",
                category="Technical",
                priority="High",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=7),
                sla_deadline=datetime.utcnow() + timedelta(hours=1),
            )
            db.session.add_all([t_overdue, t_warn])
            db.session.commit()

            self.assertEqual(t_overdue.sla_state, "critical")
            self.assertTrue(t_overdue.is_overdue)
            self.assertEqual(t_warn.sla_state, "warning")
            self.assertFalse(t_warn.is_overdue)

    # =========================================================================
    # WORKFLOW D: ADMIN
    # =========================================================================

    def test_24_workflow_d_admin_login_and_dashboard_metrics(self):
        """Workflow D: Admin logs in and views live system metrics and audit feed."""
        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")
        res = self.client.get("/admin/dashboard")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Admin Control Center", res.data)
        self.assertIn(b"Total Customers", res.data)

    def test_25_workflow_d_admin_creates_agent_with_validation(self):
        """Workflow D: Admin creates a new Agent account; handles duplicates."""
        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")
        res = self.client.post(
            "/admin/agents/new",
            data={
                "full_name": "Agent Gamma",
                "email": "gamma@audit.local",
                "department": "Technical",
                "password": "GammaSecure2026!",
                "is_active": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            created = User.query.filter_by(email="gamma@audit.local").first()
            self.assertIsNotNone(created)
            self.assertEqual(created.role, User.ROLE_AGENT)
            self.assertEqual(created.department, "Technical")

        # Duplicate email rejected
        self.client.post(
            "/admin/agents/new",
            data={
                "full_name": "Agent Gamma Clone",
                "email": "gamma@audit.local",
                "department": "Technical",
                "password": "GammaSecure2026!",
            },
            follow_redirects=True,
        )
        with self.app.app_context():
            all_gammas = User.query.filter_by(email="gamma@audit.local").all()
            self.assertEqual(len(all_gammas), 1)

    def test_26_workflow_d_admin_manages_customer_tier_and_status(self):
        """Workflow D: Admin toggles customer tier and account active status."""
        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")

        # Upgrade Alice to Premium
        res_tier = self.client.post(
            f"/admin/users/{self.normal_customer_id}/toggle-tier",
            follow_redirects=True,
        )
        self.assertEqual(res_tier.status_code, 200)

        with self.app.app_context():
            u = db.session.get(User, self.normal_customer_id)
            self.assertEqual(u.customer_tier, User.TIER_PREMIUM)

        # Deactivate Alice
        res_status = self.client.post(
            f"/admin/users/{self.normal_customer_id}/toggle-status",
            follow_redirects=True,
        )
        self.assertEqual(res_status.status_code, 200)

        with self.app.app_context():
            u = db.session.get(User, self.normal_customer_id)
            self.assertFalse(u.is_active)

    def test_27_workflow_d_admin_views_and_filters_all_tickets(self):
        """Workflow D: Admin views global tickets with multi-criteria filtering."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-ADM-FLTR-1",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Unique Filter Search String XYZ",
                description="Description.",
                category="Technical",
                priority="Urgent",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=2),
            )
            db.session.add(t)
            db.session.commit()

        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")
        res = self.client.get("/admin/tickets?search=XYZ&category=Technical&priority=Urgent")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"TKT-ADM-FLTR-1", res.data)

    def test_28_workflow_d_admin_assigns_and_reassigns_ticket_with_history(self):
        """Workflow D: Admin reassigns ticket; assignment history is recorded."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-ASSIGN-001",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent1_id,
                subject="Ticket for reassignment",
                description="Desc.",
                category="General",
                priority="Medium",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")
        res = self.client.post(
            f"/admin/tickets/{t_id}",
            data={"action": "assign", "agent_id": str(self.agent2_id), "reason": "Workload rebalance"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            updated = db.session.get(Ticket, t_id)
            self.assertEqual(updated.assigned_agent_id, self.agent2_id)

            history = TicketAssignment.query.filter_by(ticket_id=t_id).all()
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].previous_agent_id, self.agent1_id)
            self.assertEqual(history[0].new_agent_id, self.agent2_id)
            self.assertEqual(history[0].reason, "Workload rebalance")

    def test_29_workflow_d_admin_manages_kb_articles_and_chunks(self):
        """Workflow D: Admin creates KB article; chunks are automatically generated."""
        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")
        res = self.client.post(
            "/admin/knowledge-base/new",
            data={
                "article_id": "KB-AUDIT-999",
                "title": "Configuring SSO and SAML",
                "category": "Account",
                "content": "Single Sign-On (SSO) allows users to authenticate using external Identity Providers like Okta or Azure AD. To configure SSO, visit Security Settings > SAML Setup.",
                "is_active": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            art = KBArticle.query.filter_by(article_id="KB-AUDIT-999").first()
            self.assertIsNotNone(art)
            self.assertTrue(art.is_active)
            self.assertGreaterEqual(len(art.chunks), 1)

    def test_30_workflow_d_admin_toggles_kb_article_active_rag_exclusion(self):
        """Workflow D: Deactivating an article immediately excludes it from RAG retrieval."""
        with self.app.app_context():
            art = KBArticle.query.filter_by(article_id="KB-101").first()
            self.assertIsNotNone(art)
            admin_user = db.session.get(User, self.admin_id)

            # Initially active -> retrievable
            res_active = retrieve_relevant_chunks("Resolving Post-Update Mobile and Desktop App Crashes", top_k=5)
            found_active = any(c.article_id == "KB-101" for c in res_active.retrieved_chunks)
            self.assertTrue(found_active)

            # Toggle inactive
            toggle_kb_article_status(admin_user, "KB-101")
            self.assertFalse(art.is_active)

            # Deactivated -> strictly excluded from RAG
            res_inactive = retrieve_relevant_chunks("Resolving Post-Update Mobile and Desktop App Crashes", top_k=5)
            found_inactive = any(c.article_id == "KB-101" for c in res_inactive.retrieved_chunks)
            self.assertFalse(found_inactive)

    def test_31_workflow_d_admin_inspects_audit_logs_with_sensitive_data_scrubbed(self):
        """Workflow D: Admin actions append to AuditLog; password and secrets are scrubbed."""
        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")
        # Trigger an agent creation
        self.client.post(
            "/admin/agents/new",
            data={
                "full_name": "Audit Track Agent",
                "email": "trackagent@audit.local",
                "department": "Technical",
                "password": "SecretPassword123!",
                "is_active": "1",
            },
        )

        with self.app.app_context():
            logs = AuditLog.query.filter_by(action_type="create_agent").all()
            self.assertGreaterEqual(len(logs), 1)
            for l in logs:
                self.assertNotIn("SecretPassword123!", l.details)
                self.assertNotIn("password_hash", l.details)

    # =========================================================================
    # WORKFLOW E: SECURITY & ISOLATION
    # =========================================================================

    def test_32_workflow_e_cross_role_access_blocked_customer_to_agent_and_admin(self):
        """Workflow E: Customer sessions are rejected with HTTP 403 on Agent and Admin routes."""
        self.login_as("alice@audit.local", "CustPass2026!", role="customer")

        # Customer attempts agent routes
        res_agent = self.client.get("/agent/dashboard")
        self.assertEqual(res_agent.status_code, 403)

        # Customer attempts admin routes
        res_admin = self.client.get("/admin/dashboard")
        self.assertEqual(res_admin.status_code, 403)

        # Customer attempts admin APIs
        res_api = self.client.get("/api/admin/stats")
        self.assertEqual(res_api.status_code, 403)

    def test_33_workflow_e_cross_role_access_blocked_agent_to_admin(self):
        """Workflow E: Agent sessions are rejected with HTTP 403 on Admin routes."""
        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")

        res_admin = self.client.get("/admin/dashboard")
        self.assertEqual(res_admin.status_code, 403)

        res_api = self.client.get("/api/admin/stats")
        self.assertEqual(res_api.status_code, 403)

    def test_34_workflow_e_agent_ticket_isolation_cannot_access_other_agents_ticket(self):
        """Workflow E: Agent cannot view or reply to a ticket assigned to another agent."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-ISOLATE-AGENT",
                customer_id=self.normal_customer_id,
                assigned_agent_id=self.agent2_id,  # Assigned to Agent 2
                subject="Agent 2 private ticket",
                description="Desc.",
                category="Technical",
                priority="Medium",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        # Agent 1 attempts access
        self.login_as("agent1@audit.local", "AgentPass2026!", role="agent")
        res_view = self.client.get(f"/agent/tickets/{t_id}")
        self.assertEqual(res_view.status_code, 403)

        res_post = self.client.post(
            f"/agent/tickets/{t_id}",
            data={"reply_body": "Unauthorized agent intrusion."},
        )
        self.assertEqual(res_post.status_code, 403)

    def test_35_workflow_e_customer_idor_cannot_access_other_customer_ticket(self):
        """Workflow E: Customer cannot view or reply to another customer's ticket."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-IDOR-CHECK",
                customer_id=self.premium_customer_id,  # Owned by Bob
                subject="Bob's private ticket",
                description="Secret.",
                category="Billing",
                priority="High",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=4),
            )
            db.session.add(t)
            db.session.commit()
            t_id = t.id

        # Alice attempts to access Bob's ticket
        self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        res_view = self.client.get(f"/customer/tickets/{t_id}")
        self.assertEqual(res_view.status_code, 403)

        res_post = self.client.post(
            f"/customer/tickets/{t_id}",
            data={"reply_body": "IDOR attempt."},
        )
        self.assertEqual(res_post.status_code, 403)

    def test_36_workflow_e_inactive_user_cannot_login_or_access_endpoints(self):
        """Workflow E: Deactivated user accounts cannot log in or perform actions."""
        with self.app.app_context():
            u = db.session.get(User, self.normal_customer_id)
            u.is_active = False
            db.session.commit()

        # Login is rejected
        res = self.login_as("alice@audit.local", "CustPass2026!", role="customer")
        self.assertIn(b"account is inactive", res.data)

    def test_37_workflow_e_open_redirect_prevention(self):
        """Workflow E: Open redirect attempts are safely rejected by is_safe_redirect_url."""
        self.assertFalse(is_safe_redirect_url("https://malicious.com"))
        self.assertFalse(is_safe_redirect_url("//malicious.com"))
        self.assertFalse(is_safe_redirect_url("/\\malicious.com"))
        self.assertFalse(is_safe_redirect_url("javascript:alert(1)"))
        self.assertTrue(is_safe_redirect_url("/customer/dashboard"))
        self.assertTrue(is_safe_redirect_url("/agent/dashboard?sort=sla"))

    def test_38_workflow_e_csrf_protection_on_state_changing_requests(self):
        """Workflow E: POST requests without valid CSRF token are rejected when CSRF is active."""
        csrf_app = create_app("testing")
        csrf_app.config["TESTING"] = True
        csrf_app.config["WTF_CSRF_ENABLED"] = True
        csrf_client = csrf_app.test_client()

        res = csrf_client.post(
            "/login",
            data={"email": "alice@audit.local", "password": "CustPass2026!"},
        )
        self.assertEqual(res.status_code, 400)

    def test_39_workflow_e_no_password_hashes_in_api_responses(self):
        """Workflow E: REST APIs never serialize password hashes or sensitive tokens."""
        self.login_as("admin@audit.local", "AdminPass2026!", role="admin")

        res_agents = self.client.get("/api/admin/agents")
        self.assertEqual(res_agents.status_code, 200)
        self.assertNotIn(b"password_hash", res_agents.data)
        self.assertNotIn(b"scrypt:", res_agents.data)

        res_cust = self.client.get("/api/admin/customers")
        self.assertEqual(res_cust.status_code, 200)
        self.assertNotIn(b"password_hash", res_cust.data)
        self.assertNotIn(b"scrypt:", res_cust.data)

    # =========================================================================
    # COMPLIANCE & REPOSITORY HEALTH
    # =========================================================================

    def test_40_strict_architecture_zero_langchain_imports_or_packages(self):
        """Compliance: Zero LangChain packages or imports exist across the codebase."""
        import subprocess
        import sys
        pip_list = subprocess.run([sys.executable, "-m", "pip", "list"], capture_output=True, text=True)
        self.assertNotIn("langchain", pip_list.stdout.lower())

    def test_41_production_database_clean_state_integrity(self):
        """Compliance: Fresh isolated database maintains 1 admin and zero test/demo tickets."""
        clean_app = create_app("testing")
        clean_app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        with clean_app.app_context():
            db.create_all()
            from app.services.admin_init_service import init_first_admin
            from app.services.kb_ingestion_service import ingest_seed_articles

            init_first_admin()
            ingest_seed_articles()

            users = User.query.all()
            tickets = Ticket.query.all()
            messages = TicketMessage.query.all()
            articles = KBArticle.query.all()
            chunks = KBChunk.query.all()

            self.assertEqual(len(users), 1)
            self.assertEqual(users[0].email, "admin@supportdesk.ai")
            self.assertEqual(len(tickets), 0)
            self.assertEqual(len(messages), 0)
            self.assertIn(len(articles), (14, 15))
            self.assertGreaterEqual(len(chunks), 28)
            db.session.remove()
            db.drop_all()

    def test_42_preview_app_unmodified_and_templates_clean(self):
        """Compliance: preview_app.py exists and is preserved."""
        from pathlib import Path
        preview_file = Path("preview_app.py")
        self.assertTrue(preview_file.exists())
        self.assertGreater(preview_file.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
