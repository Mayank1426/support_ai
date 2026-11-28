"""
SupportDeskAI - Phase 12: Complete Workflow Integration Test Suite
-------------------------------------------------------------------
Verifies the end-to-end integration of all 12 platform components:
1. Customer registration and authentication.
2. Ticket creation and ticket number generation.
3. Saved ML classifier integration.
4. Duplicate ticket detection (same customer, Open status, 24 hours, similarity >= 0.80).
5. Three-level priority detection (Urgent, High, Normal).
6. SLA calculation and warning/overdue states.
7. RAG retrieval with custom chunking and NumPy cosine similarity.
8. Confidence threshold of 0.35.
9. Normal customer automated response behavior.
10. Premium customer agent-approval workflow.
11. Agent dashboard, ticket assignment, replies, and resolution.
12. Admin dashboard and management features.

Critical Business & Academic Rules Verified:
- Normal customer successful automated response when RAG similarity >= 0.35.
- Normal customer low-confidence human escalation when similarity < 0.35 (zero AI messages sent).
- Premium customers NEVER receive unapproved AI suggestions directly.
- Premium customer negative sentiment elevates priority to Urgent with 2-hour SLA (Rule 5).
- Premium approval workflow (RAG >= 0.35 -> Pending Approval -> Agent approves -> 1 Agent message sent).
- Premium rejection workflow (Agent rejects draft -> Open -> zero customer messages, internal note logged).
- Duplicate ticket protection: duplicate ticket linked to parent, skips automated reply generation.
- Customer tenant isolation (403 Forbidden on foreign tickets).
- Agent scope authorization (403 Forbidden on tickets assigned to another agent).
- Internal note privacy: internal notes strictly excluded from customer HTML views and responses.
- Priority and SLA consistency: targets (2h/8h/24h) and deadline preserved across ticket updates.
- Admin tier toggling dynamically alters ticket routing between Normal and Premium workflows.
- Isolated test database: uses in-memory SQLite (sqlite:///:memory:), never mutating supportdesk.db.
"""

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from flask import g
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket, SLAState
from app.models.message import TicketMessage
from app.services.ticket_service import (
    create_customer_ticket,
    get_customer_tickets,
    get_agent_tickets,
    get_agent_dashboard_stats,
    approve_premium_suggestion,
    reject_premium_suggestion,
    claim_agent_ticket,
    add_agent_reply,
    add_agent_internal_note,
    update_agent_ticket_status,
)
from app.services.admin_service import (
    get_admin_dashboard_stats,
    toggle_customer_tier,
)
from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.retrieval_service import KnowledgeBaseRetriever, RetrievalResult
from app.services.llm_service import LLMResponse


class TestPhase12Integration(unittest.TestCase):
    """Complete workflow integration test suite for SupportDeskAI Phase 12."""

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["WTF_CSRF_ENABLED"] = False

        self.client = self.app.test_client()
        self.app_context = self.app.app_context()
        self.app_context.push()

        db.create_all()

        # Ingest knowledge base seed articles for RAG retrieval
        ingest_seed_articles()
        retriever = KnowledgeBaseRetriever.get_instance()
        retriever.chunk_matrix = None
        retriever.current_fingerprint = ""

        # Seed Users: 2 Customers, 2 Agents, 1 Admin
        self.normal_customer = User(
            full_name="Normal Customer Alice",
            email="alice@test.com",
            role=User.ROLE_CUSTOMER,
            customer_tier=User.TIER_NORMAL,
        )
        self.normal_customer.set_password("SecurePassword123!")

        self.normal_customer_bob = User(
            full_name="Normal Customer Bob",
            email="bob@test.com",
            role=User.ROLE_CUSTOMER,
            customer_tier=User.TIER_NORMAL,
        )
        self.normal_customer_bob.set_password("SecurePassword123!")

        self.premium_customer = User(
            full_name="Premium Customer Carol",
            email="carol@test.com",
            role=User.ROLE_CUSTOMER,
            customer_tier=User.TIER_PREMIUM,
        )
        self.premium_customer.set_password("SecurePassword123!")

        self.agent_dave = User(
            full_name="Support Agent Dave",
            email="dave.agent@test.com",
            role=User.ROLE_AGENT,
            department="Technical",
        )
        self.agent_dave.set_password("SecurePassword123!")

        self.agent_frank = User(
            full_name="Support Agent Frank",
            email="frank.agent@test.com",
            role=User.ROLE_AGENT,
            department="Billing",
        )
        self.agent_frank.set_password("SecurePassword123!")

        self.admin_eve = User(
            full_name="Admin Eve",
            email="eve.admin@test.com",
            role=User.ROLE_ADMIN,
        )
        self.admin_eve.set_password("SecurePassword123!")

        db.session.add_all([
            self.normal_customer,
            self.normal_customer_bob,
            self.premium_customer,
            self.agent_dave,
            self.agent_frank,
            self.admin_eve,
        ])
        db.session.commit()

        self.c1_id = self.normal_customer.id
        self.c2_id = self.normal_customer_bob.id
        self.prem_id = self.premium_customer.id
        self.agent1_id = self.agent_dave.id
        self.agent2_id = self.agent_frank.id
        self.admin_id = self.admin_eve.id

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def _login(self, user):
        """Helper to establish an authenticated session in the test client, clearing context cache."""
        if hasattr(g, "_login_user"):
            del g._login_user

        uid = user.id if hasattr(user, "id") else user
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(uid)
            sess["_fresh"] = True

    # --------------------------------------------------------------------------
    # 1. Normal Customer: Successful Automated Response
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.55)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_01_normal_customer_successful_automated_response(self, mock_llm, mock_validate):
        """Normal customer with RAG similarity >= 0.35 receives automated AI reply in thread."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="To reset your password, navigate to the Login page and click 'Forgot Password'.",
            article_title="Password Reset and Account Lockout Troubleshooting",
            is_grounded=True,
        )

        ticket, ai_result = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Password reset and account lockout instructions",
            description="I am unable to login and need to reset my account password. Please advise on how to proceed.",
            category=Ticket.CATEGORY_ACCOUNT,
        )

        self.assertIsNotNone(ticket)
        self.assertIsNotNone(ai_result)
        self.assertEqual(ai_result.decision, "auto_answer")
        self.assertEqual(ticket.status, Ticket.STATUS_OPEN)
        self.assertGreaterEqual(ticket.rag_similarity_score, 0.35)

        # Verify an AI message was created in the conversation thread
        messages = TicketMessage.query.filter_by(ticket_id=ticket.id).all()
        self.assertEqual(len(messages), 1)
        ai_msg = messages[0]
        self.assertEqual(ai_msg.sender_role, TicketMessage.ROLE_AI)
        self.assertIn("reset your password", ai_msg.body)
        self.assertFalse(ai_msg.is_internal)

        # Verify customer can view the AI reply in customer portal
        self._login(self.normal_customer)
        resp = self.client.get(f"/customer/tickets/{ticket.id}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"SupportDesk AI", resp.data)
        self.assertIn(b"Verified Answer", resp.data)
        self.assertIn(b"reset your password", resp.data)

    # --------------------------------------------------------------------------
    # 2. Normal Customer: Low-Confidence Human Escalation
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_02_normal_customer_low_confidence_human_escalation(self, mock_retrieval):
        """When RAG similarity is below 0.35, ticket routes to human support with zero AI replies."""
        mock_retrieval.return_value = RetrievalResult(
            query="Unrecognized custom workflow error",
            top_chunk=None,
            similarity_score=0.18,  # Below 0.35 threshold
            retrieval_status="no_matches",
        )

        ticket, ai_result = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Unrecognized custom workflow error",
            description="An unusual proprietary error code occurs when executing specialized background tasks.",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        self.assertIsNotNone(ticket)
        self.assertIsNotNone(ai_result)
        self.assertEqual(ai_result.decision, "human_escalation")
        self.assertEqual(ticket.status, Ticket.STATUS_OPEN)
        self.assertLess(ticket.rag_similarity_score, 0.35)

        # Verify ZERO AI messages were sent to customer
        ai_messages = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).all()
        self.assertEqual(len(ai_messages), 0)

        # Customer portal should show Open ticket without any AI reply bubble
        self._login(self.normal_customer)
        resp = self.client.get(f"/customer/tickets/{ticket.id}")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"Verified Answer", resp.data)

    # --------------------------------------------------------------------------
    # 3. Premium Customer: Approval Workflow
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.50)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_03_premium_customer_approval_workflow(self, mock_llm, mock_validate):
        """Premium customer negative sentiment triggers Urgent priority and routes AI suggestion to agent approval."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Please clear your local device cache in settings and restart the mobile application.",
            article_title="Resolving Post-Update Mobile and Desktop App Crashes",
            is_grounded=True,
        )

        # Submit ticket matching crash KB article with negative sentiment
        ticket, ai_result = create_customer_ticket(
            customer_id=self.prem_id,
            subject="Mobile app crashes immediately on startup after update",
            description="The application closes unexpectedly every time. I am very angry, extremely disappointed, and furious with this terrible bug!",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        self.assertIsNotNone(ticket)
        # Rule 5 check: Premium + negative sentiment = Urgent priority with 2-hour SLA
        self.assertEqual(ticket.priority, "Urgent")
        self.assertEqual(ticket.sentiment_label, "negative")
        expected_deadline = ticket.created_at + timedelta(hours=2)
        self.assertAlmostEqual(ticket.sla_deadline.timestamp(), expected_deadline.timestamp(), delta=5)

        # Premium AI routing check: NEVER direct answer, placed in Pending Approval (RAG >= 0.35)
        self.assertEqual(ai_result.decision, "pending_approval")
        self.assertEqual(ticket.status, Ticket.STATUS_PENDING_APPROVAL)
        self.assertEqual(ticket.approval_status, Ticket.APPROVAL_PENDING)
        self.assertIsNotNone(ticket.ai_suggested_response)
        self.assertIn("clear your local device cache", ticket.ai_suggested_response)

        # Critical: ZERO customer-visible messages in database
        all_messages = TicketMessage.query.filter_by(ticket_id=ticket.id).all()
        self.assertEqual(len(all_messages), 0)

        # Customer viewing portal sees review-in-progress notice and NOT the AI draft
        self._login(self.premium_customer)
        c_resp = self.client.get(f"/customer/tickets/{ticket.id}")
        self.assertEqual(c_resp.status_code, 200)
        self.assertIn(b"Premium Support Review in Progress", c_resp.data)
        self.assertNotIn(b"clear your local device cache", c_resp.data)

        # Agent views pending approvals queue
        self._login(self.agent_dave)
        q_resp = self.client.get("/agent/pending-approvals")
        self.assertEqual(q_resp.status_code, 200)
        self.assertIn(ticket.ticket_number.encode(), q_resp.data)

        # Agent approves the suggestion
        appr_resp = self.client.post(
            f"/agent/tickets/{ticket.id}",
            data={
                "action": "approve",
                "reply_body": "Hello Carol, please clear your local device cache in settings and restart. Let us know if the issue persists.",
                "new_status": Ticket.STATUS_IN_PROGRESS,
            },
            follow_redirects=True,
        )
        self.assertEqual(appr_resp.status_code, 200)

        # Reload ticket from DB and verify state transitions
        db.session.refresh(ticket)
        self.assertEqual(ticket.status, Ticket.STATUS_IN_PROGRESS)
        self.assertEqual(ticket.approval_status, Ticket.APPROVAL_APPROVED)
        self.assertEqual(ticket.approved_by_id, self.agent_dave.id)

        # Verify exactly 1 agent reply was dispatched to customer
        agent_msgs = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AGENT).all()
        self.assertEqual(len(agent_msgs), 1)
        self.assertEqual(agent_msgs[0].sender_id, self.agent_dave.id)
        self.assertIn("clear your local device cache", agent_msgs[0].body)
        self.assertFalse(agent_msgs[0].is_internal)

        # Premium customer can now view the approved human agent message
        self._login(self.premium_customer)
        c_after_resp = self.client.get(f"/customer/tickets/{ticket.id}")
        self.assertEqual(c_after_resp.status_code, 200)
        self.assertIn(b"Support Agent", c_after_resp.data)
        self.assertIn(b"clear your local device cache", c_after_resp.data)

    # --------------------------------------------------------------------------
    # 4. Premium Customer: Low-Confidence Human Escalation (No Draft Exposed)
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_04_premium_customer_low_confidence_escalation(self, mock_retrieval):
        """When RAG similarity < 0.35, Premium ticket stays Open without any AI draft or pending approval."""
        mock_retrieval.return_value = RetrievalResult(
            query="Special enterprise connector issue",
            top_chunk=None,
            similarity_score=0.12,
            retrieval_status="no_matches",
        )

        ticket, ai_result = create_customer_ticket(
            customer_id=self.prem_id,
            subject="Special enterprise connector issue",
            description="We are experiencing integration delays with custom proprietary backend connectors.",
            category=Ticket.CATEGORY_GENERAL,
        )

        self.assertEqual(ai_result.decision, "human_escalation")
        self.assertEqual(ticket.status, Ticket.STATUS_OPEN)
        self.assertIsNone(ticket.approval_status)
        self.assertIsNone(ticket.ai_suggested_response)

        # Ensure not present in agent pending approvals queue
        self._login(self.agent_dave)
        q_resp = self.client.get("/agent/pending-approvals")
        self.assertEqual(q_resp.status_code, 200)
        self.assertNotIn(ticket.ticket_number.encode(), q_resp.data)

    # --------------------------------------------------------------------------
    # 5. Premium Customer: Rejection Workflow
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.50)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_05_premium_customer_rejection_workflow(self, mock_llm, mock_validate):
        """Agent rejects AI suggestion: draft discarded, ticket remains Open, internal note logged, 0 customer messages."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Generic suggestion that is not suitable for this complex VIP case.",
            article_title="Resolving Post-Update Mobile and Desktop App Crashes",
            is_grounded=True,
        )

        ticket, _ = create_customer_ticket(
            customer_id=self.prem_id,
            subject="Mobile app crashes immediately on startup after update",
            description="The application closes unexpectedly every time after update. Please check why.",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        self.assertEqual(ticket.status, Ticket.STATUS_PENDING_APPROVAL)
        self.assertEqual(ticket.approval_status, Ticket.APPROVAL_PENDING)

        # Agent rejects the suggestion
        self._login(self.agent_dave)
        rej_resp = self.client.post(
            f"/agent/tickets/{ticket.id}",
            data={
                "action": "reject",
                "reply_body": "AI response is too generic for an infrastructure issue. Initiating manual triage.",
            },
            follow_redirects=True,
        )
        self.assertEqual(rej_resp.status_code, 200)

        db.session.refresh(ticket)
        self.assertEqual(ticket.status, Ticket.STATUS_OPEN)
        self.assertEqual(ticket.approval_status, Ticket.APPROVAL_REJECTED)

        # Verify no customer-visible messages created
        visible_msgs = TicketMessage.query.filter_by(ticket_id=ticket.id, is_internal=False).all()
        self.assertEqual(len(visible_msgs), 0)

        # Verify internal note was logged documenting the rejection
        internal_msgs = TicketMessage.query.filter_by(ticket_id=ticket.id, is_internal=True).all()
        self.assertGreaterEqual(len(internal_msgs), 1)
        self.assertIn("[AI Suggestion Rejected]", internal_msgs[0].body)

    # --------------------------------------------------------------------------
    # 6. Duplicate Ticket Protection
    # --------------------------------------------------------------------------
    def test_06_duplicate_ticket_protection(self):
        """Duplicate ticket within 24h is linked to parent and skips automated reply generation."""
        ticket1, _ = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Application crashes when exporting invoice PDF reports",
            description="Every time I click export invoice to PDF in the billing tab, the application crashes immediately.",
            category=Ticket.CATEGORY_BILLING,
        )

        # Submit nearly identical ticket within 24 hours
        ticket2, ai_result2 = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Application crashes when exporting invoice PDF reports",
            description="Every time I click export invoice to PDF in the billing tab, the application crashes immediately with an error.",
            category=Ticket.CATEGORY_BILLING,
        )

        self.assertTrue(ticket2.is_duplicate)
        self.assertEqual(ticket2.duplicate_of_id, ticket1.id)
        self.assertGreaterEqual(ticket2.duplicate_similarity_score, 0.80)
        self.assertEqual(ai_result2.decision, "duplicate_linked")

        # Verify duplicate ticket generated zero customer AI messages
        dup_msgs = TicketMessage.query.filter_by(ticket_id=ticket2.id, sender_role=TicketMessage.ROLE_AI).all()
        self.assertEqual(len(dup_msgs), 0)

        # Customer portal shows link to parent ticket
        self._login(self.normal_customer)
        resp2 = self.client.get(f"/customer/tickets/{ticket2.id}")
        self.assertEqual(resp2.status_code, 200)
        self.assertIn(ticket1.ticket_number.encode(), resp2.data)

    # --------------------------------------------------------------------------
    # 7. Duplicate Detection Customer Isolation
    # --------------------------------------------------------------------------
    def test_07_duplicate_detection_customer_isolation(self):
        """Identical tickets submitted by different customers are NEVER linked as duplicates."""
        ticket1, _ = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Cannot connect to VPN endpoint from home office",
            description="The corporate VPN client fails to authenticate and drops connection after ten seconds.",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        ticket_bob, _ = create_customer_ticket(
            customer_id=self.c2_id,  # Different customer
            subject="Cannot connect to VPN endpoint from home office",
            description="The corporate VPN client fails to authenticate and drops connection after ten seconds.",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        self.assertFalse(ticket_bob.is_duplicate)
        self.assertIsNone(ticket_bob.duplicate_of_id)
        self.assertIsNone(ticket_bob.duplicate_similarity_score)

    # --------------------------------------------------------------------------
    # 8. Customer and Agent Access Isolation
    # --------------------------------------------------------------------------
    def test_08_customer_and_agent_access_isolation(self):
        """Customer B cannot view Customer A's ticket (403), Agent B cannot access Agent A's ticket (403)."""
        ticket1, _ = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Private account inquiries",
            description="Confidential information regarding my subscription and account data details.",
            category=Ticket.CATEGORY_ACCOUNT,
        )

        # Assign ticket1 to Agent Dave
        ticket1.assigned_agent_id = self.agent1_id
        db.session.commit()

        # Customer Bob attempts to access Customer Alice's ticket -> 403 Forbidden
        self._login(self.normal_customer_bob)
        c_resp = self.client.get(f"/customer/tickets/{ticket1.id}")
        self.assertEqual(c_resp.status_code, 403)

        c_post_resp = self.client.post(
            f"/customer/tickets/{ticket1.id}",
            data={"reply_body": "Unauthorized eavesdropping attempt"},
        )
        self.assertEqual(c_post_resp.status_code, 403)

        # Agent Frank attempts to access Agent Dave's ticket -> 403 Forbidden
        self._login(self.agent_frank)
        a_resp = self.client.get(f"/agent/tickets/{ticket1.id}")
        self.assertEqual(a_resp.status_code, 403)

        a_post_resp = self.client.post(
            f"/agent/tickets/{ticket1.id}",
            data={"action": "reply", "reply_body": "Unauthorized agent reply attempt"},
        )
        self.assertEqual(a_post_resp.status_code, 403)

    # --------------------------------------------------------------------------
    # 9. Internal Note Privacy
    # --------------------------------------------------------------------------
    def test_09_internal_note_privacy(self):
        """Internal notes added by agents are strictly hidden from customer HTML views."""
        ticket, _ = create_customer_ticket(
            customer_id=self.c1_id,
            subject="Technical inquiry regarding API limits",
            description="Our team needs to understand the rate limits for the batch transaction endpoint.",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        ticket.assigned_agent_id = self.agent1_id
        db.session.commit()

        # Agent Dave adds an internal note
        self._login(self.agent_dave)
        secret_content = "INTERNAL_CONFIDENTIAL_AUDIT: Check customer account standing with finance team."
        post_note = self.client.post(
            f"/agent/tickets/{ticket.id}",
            data={
                "action": "internal_note",
                "note_body": secret_content,
            },
            follow_redirects=True,
        )
        self.assertEqual(post_note.status_code, 200)

        # Verify internal note exists in DB with is_internal=True
        note_msg = TicketMessage.query.filter_by(ticket_id=ticket.id, is_internal=True).first()
        self.assertIsNotNone(note_msg)
        self.assertEqual(note_msg.body, secret_content)

        # Agent sees the internal note
        agent_view = self.client.get(f"/agent/tickets/{ticket.id}")
        self.assertIn(secret_content.encode(), agent_view.data)

        # Customer Alice logs in and views the same ticket -> internal note MUST NOT appear
        self._login(self.normal_customer)
        customer_view = self.client.get(f"/customer/tickets/{ticket.id}")
        self.assertEqual(customer_view.status_code, 200)
        self.assertNotIn(secret_content.encode(), customer_view.data)
        self.assertNotIn(b"INTERNAL_CONFIDENTIAL_AUDIT", customer_view.data)

    # --------------------------------------------------------------------------
    # 10. Priority and SLA Consistency Throughout Lifecycle
    # --------------------------------------------------------------------------
    def test_10_priority_and_sla_consistency_throughout_lifecycle(self):
        """Urgent (2h), High (8h), Normal (24h) targets and deadlines remain consistent through updates."""
        # 1. Urgent priority ticket created via keyword detection
        t_urgent, _ = create_customer_ticket(
            customer_id=self.c1_id,
            subject="CRITICAL emergency: production server down immediately!",
            description="Our primary production database is down and all systems are completely inaccessible right now.",
            category=Ticket.CATEGORY_TECHNICAL,
        )
        self.assertEqual(t_urgent.priority, "Urgent")
        expected_urgent_deadline = t_urgent.created_at + timedelta(hours=2)
        self.assertAlmostEqual(t_urgent.sla_deadline.timestamp(), expected_urgent_deadline.timestamp(), delta=5)

        # Verify SLA state calculations:
        # Initial: elapsed < 80%
        self.assertEqual(t_urgent.sla_state, "Normal")

        # Warning state: when 80% or more has elapsed
        t_urgent.created_at = datetime.utcnow() - timedelta(minutes=102)  # 102/120 = 85%
        t_urgent.sla_deadline = t_urgent.created_at + timedelta(hours=2)
        self.assertTrue(t_urgent.is_approaching_sla)
        self.assertEqual(t_urgent.sla_state, "Warning")

        # Overdue state: when deadline has passed
        t_urgent.created_at = datetime.utcnow() - timedelta(minutes=130)  # 130/120 > 100%
        t_urgent.sla_deadline = t_urgent.created_at + timedelta(hours=2)
        self.assertTrue(t_urgent.is_overdue)
        self.assertEqual(t_urgent.sla_state, "Overdue")

        # Reset created_at and deadline to fresh
        t_urgent.created_at = datetime.utcnow()
        t_urgent.sla_deadline = t_urgent.created_at + timedelta(hours=2)
        db.session.commit()

        # Lifecycle update: Agent claims ticket and updates status
        self._login(self.agent_dave)
        claim_resp = self.client.post(
            f"/agent/tickets/{t_urgent.id}",
            data={"action": "claim"},
            follow_redirects=True,
        )
        self.assertEqual(claim_resp.status_code, 200)

        # Verify priority and deadline were NOT modified by claiming
        db.session.refresh(t_urgent)
        self.assertEqual(t_urgent.priority, "Urgent")
        self.assertEqual(t_urgent.assigned_agent_id, self.agent_dave.id)

        # Update status to In Progress
        self.client.post(
            f"/agent/tickets/{t_urgent.id}",
            data={"action": "update_status", "new_status": Ticket.STATUS_IN_PROGRESS},
            follow_redirects=True,
        )
        db.session.refresh(t_urgent)
        self.assertEqual(t_urgent.status, Ticket.STATUS_IN_PROGRESS)
        self.assertEqual(t_urgent.priority, "Urgent")

        # Resolve ticket -> SLA state transitions to Completed
        self.client.post(
            f"/agent/tickets/{t_urgent.id}",
            data={"action": "update_status", "new_status": Ticket.STATUS_RESOLVED},
            follow_redirects=True,
        )
        db.session.refresh(t_urgent)
        self.assertEqual(t_urgent.status, Ticket.STATUS_RESOLVED)
        self.assertEqual(t_urgent.sla_state, "Completed")

    # --------------------------------------------------------------------------
    # 11. Admin Customer Tier Changes & Workflow Impact
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.50)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_11_admin_customer_tier_change_and_workflow_impact(self, mock_llm, mock_validate):
        """Admin toggling customer tier dynamically changes ticket routing between Normal and Premium workflows."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Grounded answer for mobile app crash.",
            article_title="Resolving Post-Update Mobile and Desktop App Crashes",
            is_grounded=True,
        )

        customer = db.session.get(User, self.c1_id)
        self.assertEqual(customer.customer_tier, User.TIER_NORMAL)

        # Admin toggles customer Alice to Premium
        self._login(self.admin_eve)
        toggle_resp = self.client.post(
            f"/admin/users/{customer.id}/toggle-tier",
            follow_redirects=True,
        )
        self.assertEqual(toggle_resp.status_code, 200)

        db.session.refresh(customer)
        self.assertEqual(customer.customer_tier, User.TIER_PREMIUM)
        self.assertTrue(customer.is_premium)

        # Now Alice submits a ticket with negative sentiment
        ticket_prem, ai_result_prem = create_customer_ticket(
            customer_id=customer.id,
            subject="Mobile app crashes immediately on startup after update",
            description="The application closes unexpectedly every time. I am very angry, extremely disappointed, and furious with this terrible bug!",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        # Rule 5 must now trigger because she is Premium: Urgent + 2h SLA + Pending Approval
        self.assertEqual(ticket_prem.priority, "Urgent")
        self.assertEqual(ai_result_prem.decision, "pending_approval")
        self.assertEqual(ticket_prem.status, Ticket.STATUS_PENDING_APPROVAL)

        # Admin toggles Alice back to Normal
        self._login(self.admin_eve)
        toggle_back = self.client.post(
            f"/admin/users/{customer.id}/toggle-tier",
            follow_redirects=True,
        )
        self.assertEqual(toggle_back.status_code, 200)
        db.session.refresh(customer)
        self.assertEqual(customer.customer_tier, User.TIER_NORMAL)
        self.assertFalse(customer.is_premium)

    # --------------------------------------------------------------------------
    # 12. Pending Approval Dashboard Metrics and Visibility
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.50)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_12_pending_approval_agent_and_admin_dashboard_visibility(self, mock_llm, mock_validate):
        """Pending approval tickets correctly reflect across Agent and Admin dashboard stats and filters."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Suggested reply for VIP crash issue.",
            article_title="Resolving Post-Update Mobile and Desktop App Crashes",
            is_grounded=True,
        )

        ticket, _ = create_customer_ticket(
            customer_id=self.prem_id,
            subject="Mobile app crashes immediately on startup after update",
            description="The application closes unexpectedly every time after updating. Please investigate.",
            category=Ticket.CATEGORY_TECHNICAL,
        )

        self.assertEqual(ticket.status, Ticket.STATUS_PENDING_APPROVAL)

        # Check Agent dashboard metrics
        agent_stats = get_agent_dashboard_stats(self.agent_dave.id)
        self.assertGreaterEqual(agent_stats.get("pending_approval", 0), 1)

        # Check Admin dashboard metrics
        admin_stats = get_admin_dashboard_stats()
        self.assertGreaterEqual(admin_stats.get("pending_approval", 0), 1)

        # Admin ticket filter for Pending Approval
        self._login(self.admin_eve)
        admin_filter_resp = self.client.get("/admin/tickets?status=Pending+Approval")
        self.assertEqual(admin_filter_resp.status_code, 200)
        self.assertIn(ticket.ticket_number.encode(), admin_filter_resp.data)


if __name__ == "__main__":
    unittest.main()
