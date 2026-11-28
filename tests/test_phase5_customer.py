"""
SupportDeskAI - Automated Tests: Phase 5 Customer Portal Integration
-------------------------------------------------------------------
Tests 1 to 42 covering all customer portal requirements:
1. Dashboard loads successfully.
2. Dashboard statistics calculated from real records.
3. Customer sees only their own tickets.
4. Empty dashboard state works.
5. Customer can create a ticket.
6. Unique ticket number is generated.
7. Empty subject is rejected.
8. Empty description is rejected.
9. Invalid input is rejected.
10. Submitted customer ID cannot override authenticated identity.
11. AI pipeline is invoked after successful persistence.
12. AI processing failure does not delete the ticket.
13. Normal customer eligible AI response is displayed.
14. Normal customer low confidence does not produce auto-reply.
15. Normal customer low similarity does not produce auto-reply.
16. Normal customer Gemini failure does not produce fabricated reply.
17. Normal customer human escalation acknowledgement displayed safely.
18. Premium ticket enters appropriate Pending Approval state.
19. Premium AI suggestion is NEVER displayed in customer interface.
20. Premium AI suggestion is NOT exposed through customer APIs.
21. Premium Pending Approval acknowledgement is displayed.
22. Customer can open their own ticket.
23. Customer cannot open another customer's ticket.
24. Customer can see their own conversation thread.
25. Customer cannot see internal information.
26. Messages are ordered chronologically.
27. Customer can reply to an eligible ticket.
28. Empty replies are rejected.
29. Customer cannot impersonate another sender.
30. Customer cannot reply to another customer's ticket.
31. Customer can close an eligible ticket.
32. Customer cannot close another customer's ticket.
33. Invalid status transitions are rejected.
34. Closed-ticket reply restrictions work correctly.
35. Customer cannot access Admin routes (403 Forbidden).
36. Customer cannot access Agent routes (403 Forbidden).
37. CSRF protection remains active.
38. Unauthenticated users cannot access customer routes (302 redirect).
39. Phase 3 authentication checks remain functional.
40. Phase 4 AI pipeline components remain functional.
41. No LangChain imports or packages.
42. No demo records created in real database.
"""

import unittest
from datetime import datetime
from unittest.mock import patch, MagicMock
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.services.ticket_service import (
    create_customer_ticket,
    get_customer_tickets,
    get_customer_dashboard_stats,
    get_customer_ticket_by_id_or_number,
    add_customer_reply,
    close_customer_ticket,
    generate_unique_ticket_number,
)
from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.retrieval_service import KnowledgeBaseRetriever
from app.services.llm_service import LLMResponse


class TestPhase5CustomerPortal(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["WTF_CSRF_ENABLED"] = False

        self.client = self.app.test_client()

        with self.app.app_context():
            db.create_all()
            ingest_seed_articles()
            # Reset retriever singleton cache
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

            # Create test users
            self.customer1 = User(
                name="Alice Normal",
                email="alice@test.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            self.customer1.set_password("Password123!")

            self.customer2 = User(
                name="Bob Other",
                email="bob@test.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            self.customer2.set_password("Password123!")

            self.premium_customer = User(
                name="Carol Premium",
                email="carol@test.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
            )
            self.premium_customer.set_password("Password123!")

            self.agent_user = User(
                name="Dave Agent",
                email="dave.agent@test.com",
                role=User.ROLE_AGENT,
            )
            self.agent_user.set_password("Password123!")

            self.admin_user = User(
                name="Eve Admin",
                email="eve.admin@test.com",
                role=User.ROLE_ADMIN,
            )
            self.admin_user.set_password("Password123!")

            db.session.add_all([
                self.customer1,
                self.customer2,
                self.premium_customer,
                self.agent_user,
                self.admin_user,
            ])
            db.session.commit()

            self.c1_id = self.customer1.id
            self.c2_id = self.customer2.id
            self.prem_id = self.premium_customer.id
            self.agent_id = self.agent_user.id
            self.admin_id = self.admin_user.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _login(self, user):
        """Helper to establish an authenticated session in the test client."""
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(user.id)
            sess["_fresh"] = True

    # --------------------------------------------------------------------------
    # 1-4: Dashboard Tests
    # --------------------------------------------------------------------------
    def test_01_customer_dashboard_loads_successfully(self):
        """Test 1: Customer dashboard returns HTTP 200 for authenticated customer."""
        self._login(self.customer1)
        resp = self.client.get("/customer/dashboard")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Customer Dashboard", resp.data)
        self.assertIn(b"Alice Normal", resp.data)

    def test_02_dashboard_statistics_calculated_from_real_records(self):
        """Test 2: Dashboard stats accurately reflect the customer's actual database records."""
        with self.app.app_context():
            t1 = Ticket(
                ticket_number="TKT-TEST-01",
                customer_id=self.c1_id,
                subject="Test ticket 1",
                description="Long description about issue 1",
                status=Ticket.STATUS_OPEN,
            )
            t2 = Ticket(
                ticket_number="TKT-TEST-02",
                customer_id=self.c1_id,
                subject="Test ticket 2",
                description="Long description about issue 2",
                status=Ticket.STATUS_RESOLVED,
            )
            # Ticket for another customer (should not count)
            t3 = Ticket(
                ticket_number="TKT-TEST-03",
                customer_id=self.c2_id,
                subject="Test ticket 3",
                description="Long description about issue 3",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add_all([t1, t2, t3])
            db.session.commit()

            stats = get_customer_dashboard_stats(self.c1_id)
            self.assertEqual(stats["total"], 2)
            self.assertEqual(stats["open"], 1)
            self.assertEqual(stats["resolved"], 1)

        self._login(self.customer1)
        resp = self.client.get("/customer/dashboard")
        self.assertEqual(resp.status_code, 200)

    def test_03_customer_sees_only_their_own_tickets(self):
        """Test 3: Customer ticket list displays only tickets owned by that customer."""
        with self.app.app_context():
            t1 = Ticket(
                ticket_number="TKT-ALICE-01",
                customer_id=self.c1_id,
                subject="Alice Private Subject",
                description="Alice Description content",
            )
            t2 = Ticket(
                ticket_number="TKT-BOB-01",
                customer_id=self.c2_id,
                subject="Bob Secret Subject",
                description="Bob Description content",
            )
            db.session.add_all([t1, t2])
            db.session.commit()

        self._login(self.customer1)
        resp = self.client.get("/customer/tickets")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Alice Private Subject", resp.data)
        self.assertNotIn(b"Bob Secret Subject", resp.data)

    def test_04_empty_dashboard_state_works(self):
        """Test 4: Customer with zero tickets renders clean empty state without crashing."""
        self._login(self.customer1)
        resp = self.client.get("/customer/dashboard")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"No tickets found", resp.data)

    # --------------------------------------------------------------------------
    # 5-12: Ticket Creation Tests
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_05_customer_can_create_ticket(self, mock_llm):
        """Test 5: Submitting valid form creates a new ticket successfully."""
        mock_llm.return_value = LLMResponse(success=False, error_message="No auto reply")
        self._login(self.customer1)

        resp = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Need help with billing invoice split",
                "category": "Billing",
                "description": "Please explain how invoice splitting works across regional cost centers.",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.c1_id).first()
            self.assertIsNotNone(ticket)
            self.assertEqual(ticket.subject, "Need help with billing invoice split")
            self.assertEqual(ticket.category, "Billing")

    def test_06_ticket_number_is_generated(self):
        """Test 6: Unique ticket number is safely generated."""
        with self.app.app_context():
            num1 = generate_unique_ticket_number()
            num2 = generate_unique_ticket_number()
            self.assertTrue(num1.startswith("TKT-"))
            self.assertNotEqual(num1, num2)

    def test_07_empty_subject_is_rejected(self):
        """Test 7: Empty or whitespace-only subject is rejected."""
        self._login(self.customer1)
        resp = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "   ",
                "category": "Technical",
                "description": "A very long detailed description of the problem that exceeds minimum.",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_08_empty_description_is_rejected(self):
        """Test 8: Empty or short description (<15 chars) is rejected."""
        self._login(self.customer1)
        resp = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Valid Subject Line",
                "category": "Technical",
                "description": "Too short",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_09_invalid_input_is_rejected(self):
        """Test 9: Invalid categories or excessively long fields are rejected or sanitized."""
        self._login(self.customer1)
        resp = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "x" * 200,  # Exceeds 140 max length
                "category": "NonExistentCategory",
                "description": "Valid description length but invalid subject and category.",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_10_submitted_customer_id_cannot_override_authenticated_identity(self):
        """Test 10: Client submitting another customer's ID is ignored; uses session identity."""
        self._login(self.customer1)

        with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm:
            mock_llm.return_value = LLMResponse(success=False)
            resp = self.client.post(
                "/api/customer/tickets",
                json={
                    "subject": "Spoofed identity ticket",
                    "category": "General",
                    "description": "Attempting to create ticket under customer 2 ID.",
                    "customer_id": self.c2_id,  # Attempted override!
                },
            )
            self.assertEqual(resp.status_code, 201)

        with self.app.app_context():
            spoofed_ticket = Ticket.query.filter_by(subject="Spoofed identity ticket").first()
            self.assertIsNotNone(spoofed_ticket)
            # Must belong to Alice (customer 1), NEVER Bob (customer 2)
            self.assertEqual(spoofed_ticket.customer_id, self.c1_id)

    @patch("app.services.ticket_service.process_ticket_ai_pipeline")
    def test_11_ai_pipeline_is_invoked_after_persistence(self, mock_pipeline):
        """Test 11: AI pipeline is triggered after the ticket is saved to database."""
        mock_pipeline.return_value = MagicMock(decision="human_escalation")
        self._login(self.customer1)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Pipeline invocation test",
                "category": "General",
                "description": "Detailed description for pipeline trigger test verification.",
            },
        )
        self.assertTrue(mock_pipeline.called)

    @patch("app.services.ticket_service.process_ticket_ai_pipeline")
    def test_12_ai_failure_does_not_delete_ticket(self, mock_pipeline):
        """Test 12: If AI pipeline raises an exception, the ticket remains persisted for human help."""
        mock_pipeline.side_effect = RuntimeError("AI service completely crashed")
        self._login(self.customer1)

        resp = self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Crash resilience test ticket",
                "category": "General",
                "description": "Detailed description testing that ticket is saved even if AI fails.",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            saved = Ticket.query.filter_by(subject="Crash resilience test ticket").first()
            self.assertIsNotNone(saved)
            self.assertEqual(saved.status, Ticket.STATUS_OPEN)

    # --------------------------------------------------------------------------
    # 13-17: Normal Customer AI Behavior Tests
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_13_normal_customer_eligible_ai_response_displayed(self, mock_llm, mock_val):
        """Test 13: Eligible AI response is created in messages and visible in conversation."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Please clear your app cache in Settings > Apps > SupportDesk.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )
        self._login(self.customer1)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Mobile app crashes on startup after update",
                "category": "Technical",
                "description": "The mobile app keeps crashing immediately on launch after updating to the latest release.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.c1_id).first()
            self.assertIsNotNone(ticket)
            ai_msg = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).first()
            self.assertIsNotNone(ai_msg)
            self.assertIn("clear your app cache", ai_msg.body)

    @patch("app.services.ai_pipeline_service.classify_ticket")
    def test_14_normal_customer_low_confidence_no_auto_reply(self, mock_classify):
        """Test 14: Low classification confidence routes to human without automated response."""
        mock_classify.return_value = ("General", 0.40)  # Below 0.70 threshold
        self._login(self.customer1)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Vague unclear question",
                "category": "General",
                "description": "Something is not working properly and I need general guidance.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.c1_id).first()
            ai_msg = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).first()
            self.assertIsNone(ai_msg, "AI reply should not be created for low confidence")

    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_15_normal_customer_low_similarity_no_auto_reply(self, mock_retrieval):
        """Test 15: Low retrieval similarity does not create automated response."""
        mock_res = MagicMock()
        mock_res.similarity_score = 0.12  # Below 0.35 threshold
        mock_res.top_chunk = None
        mock_retrieval.return_value = mock_res
        self._login(self.customer1)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Topic not in knowledge base",
                "category": "General",
                "description": "Question about intergalactic spacecraft engineering specifications.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.c1_id).first()
            ai_msg = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).first()
            self.assertIsNone(ai_msg)

    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_16_normal_customer_gemini_failure_no_fabricated_reply(self, mock_llm):
        """Test 16: Gemini API failure never generates fabricated response."""
        mock_llm.return_value = LLMResponse(success=False, error_message="API quota exceeded")
        self._login(self.customer1)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "App crash issue on startup",
                "category": "Technical",
                "description": "The mobile app crashes on startup after updating to latest release.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.c1_id).first()
            ai_msg = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).first()
            self.assertIsNone(ai_msg)

    def test_17_human_escalation_acknowledgement_displayed_safely(self):
        """Test 17: When similarity is below threshold, safe human-routing note is rendered."""
        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TKT-ESCALATE-01",
                customer_id=self.c1_id,
                subject="Unresolvable complex inquiry",
                description="Complex inquiry not covered in knowledge base context.",
                rag_similarity_score=0.10,
                ai_suggested_response=None,
            )
            db.session.add(ticket)
            db.session.commit()
            tid = ticket.id

        self._login(self.customer1)
        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"automatically routed to a human support agent", resp.data)

    # --------------------------------------------------------------------------
    # 18-21: Premium Customer AI Isolation Tests
    # --------------------------------------------------------------------------
    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_18_premium_ticket_enters_pending_approval_state(self, mock_llm, mock_val):
        """Test 18: Premium ticket with valid AI draft enters Pending Approval state."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Premium suggested answer: Clear cache and restart.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )
        self._login(self.premium_customer)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Mobile app crash after update",
                "category": "Technical",
                "description": "The mobile app keeps crashing immediately on launch after updating to latest release.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.prem_id).first()
            self.assertIsNotNone(ticket)
            self.assertEqual(ticket.status, Ticket.STATUS_PENDING_APPROVAL)
            self.assertEqual(ticket.approval_status, Ticket.APPROVAL_PENDING)

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_19_premium_ai_suggestion_never_displayed_in_customer_interface(self, mock_llm, mock_val):
        """Test 19: Unapproved AI suggestion text is NEVER displayed to Premium customer."""
        secret_reply_text = "CONFIDENTIAL_DRAFT_REPLY_FOR_AGENT_ONLY"
        mock_llm.return_value = LLMResponse(
            success=True,
            text=secret_reply_text,
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )
        self._login(self.premium_customer)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Mobile app crash issue",
                "category": "Technical",
                "description": "App crashes on launch after updating to latest version.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.prem_id).first()
            tid = ticket.id

        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        # Verify secret draft text is NOT anywhere in the rendered HTML
        self.assertNotIn(secret_reply_text.encode("utf-8"), resp.data)

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_20_premium_ai_suggestion_not_exposed_through_customer_apis(self, mock_llm, mock_val):
        """Test 20: Customer API endpoints never return internal AI suggestion or confidence scores."""
        secret_reply = "AGENT_EYES_ONLY_PROPOSAL"
        mock_llm.return_value = LLMResponse(success=True, text=secret_reply, is_grounded=True)
        self._login(self.premium_customer)

        self.client.post(
            "/customer/tickets/new",
            data={
                "subject": "Crash on mobile startup",
                "category": "Technical",
                "description": "App crashes immediately on startup after update.",
            },
        )

        with self.app.app_context():
            ticket = Ticket.query.filter_by(customer_id=self.prem_id).first()
            tid = ticket.id

        # Query the API endpoint
        resp = self.client.get(f"/api/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        ticket_data = data["ticket"]

        self.assertNotIn("ai_suggested_response", ticket_data)
        self.assertNotIn("classification_confidence", ticket_data)
        self.assertNotIn("rag_similarity_score", ticket_data)
        self.assertNotIn("kb_chunk", ticket_data)

    def test_21_premium_pending_approval_acknowledgement_displayed(self):
        """Test 21: Premium review in progress notice is rendered for pending tickets."""
        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TKT-PREM-PEND-01",
                customer_id=self.prem_id,
                subject="Premium review ticket",
                description="Long description for premium pending approval verification.",
                status=Ticket.STATUS_PENDING_APPROVAL,
                approval_status=Ticket.APPROVAL_PENDING,
            )
            db.session.add(ticket)
            db.session.commit()
            tid = ticket.id

        self._login(self.premium_customer)
        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Premium Support Review in Progress", resp.data)

    # --------------------------------------------------------------------------
    # 22-26: Ticket Details and Conversation Visibility Tests
    # --------------------------------------------------------------------------
    def test_22_customer_can_open_their_own_ticket(self):
        """Test 22: Customer can view their own ticket details (HTTP 200)."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-OWN-01",
                customer_id=self.c1_id,
                subject="My Own Ticket",
                description="My own ticket description details.",
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"My Own Ticket", resp.data)

    def test_23_customer_cannot_open_another_customers_ticket(self):
        """Test 23: Attempting to access another customer's ticket returns 403 Forbidden."""
        with self.app.app_context():
            t_bob = Ticket(
                ticket_number="TKT-BOB-PRIVATE",
                customer_id=self.c2_id,
                subject="Bob Confidential",
                description="Bob private ticket description.",
            )
            db.session.add(t_bob)
            db.session.commit()
            bob_tid = t_bob.id

        # Alice logs in and attempts to access Bob's ticket
        self._login(self.customer1)
        resp = self.client.get(f"/customer/tickets/{bob_tid}")
        self.assertEqual(resp.status_code, 403)

    def test_24_customer_can_see_their_own_conversation(self):
        """Test 24: Customer sees their own description and public replies in conversation."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-CONV-01",
                customer_id=self.c1_id,
                subject="Conversation Ticket",
                description="Initial customer issue description.",
            )
            db.session.add(t)
            db.session.commit()

            msg1 = TicketMessage(
                ticket_id=t.id,
                sender_id=self.c1_id,
                sender_role=TicketMessage.ROLE_CUSTOMER,
                sender_name="Alice Normal",
                body="First follow up from customer",
            )
            msg2 = TicketMessage(
                ticket_id=t.id,
                sender_id=self.agent_id,
                sender_role=TicketMessage.ROLE_AGENT,
                sender_name="Dave Agent",
                body="Agent official response to customer",
            )
            db.session.add_all([msg1, msg2])
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Initial customer issue description", resp.data)
        self.assertIn(b"First follow up from customer", resp.data)
        self.assertIn(b"Agent official response to customer", resp.data)

    def test_25_customer_cannot_see_internal_information(self):
        """Test 25: Internal classifier confidence and unapproved suggestions not exposed."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-INTERNAL-01",
                customer_id=self.c1_id,
                subject="Internal Info Test",
                description="Testing isolation of internal metrics and chunks.",
                classification_confidence=0.8877,
                rag_similarity_score=0.22,
                kb_chunk="INTERNAL_SECRET_KB_RAW_TEXT",
                ai_suggested_response=None,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"INTERNAL_SECRET_KB_RAW_TEXT", resp.data)
        self.assertNotIn(b"0.8877", resp.data)

    def test_26_messages_are_ordered_chronologically(self):
        """Test 26: Messages in conversation thread are sorted ascending by created_at."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-ORDER-01",
                customer_id=self.c1_id,
                subject="Ordering Test",
                description="Initial message description",
            )
            db.session.add(t)
            db.session.commit()

            m1 = TicketMessage(
                ticket_id=t.id,
                sender_id=self.c1_id,
                sender_role=TicketMessage.ROLE_CUSTOMER,
                sender_name="Alice",
                body="Message One",
            )
            m2 = TicketMessage(
                ticket_id=t.id,
                sender_id=self.agent_id,
                sender_role=TicketMessage.ROLE_AGENT,
                sender_name="Dave",
                body="Message Two",
            )
            db.session.add_all([m1, m2])
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.get(f"/customer/tickets/{tid}")
        self.assertEqual(resp.status_code, 200)
        idx1 = resp.data.find(b"Message One")
        idx2 = resp.data.find(b"Message Two")
        self.assertTrue(idx1 < idx2, "Message One must appear before Message Two in conversation")

    # --------------------------------------------------------------------------
    # 27-30: Customer Reply Tests
    # --------------------------------------------------------------------------
    def test_27_customer_can_reply_to_an_eligible_ticket(self):
        """Test 27: Customer can post a reply to their open ticket."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-REPLY-01",
                customer_id=self.c1_id,
                subject="Reply ticket",
                description="Initial description for reply test.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.post(
            f"/customer/tickets/{tid}",
            data={"reply_body": "Here is additional debugging info from customer."},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            messages = TicketMessage.query.filter_by(ticket_id=tid).all()
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0].body, "Here is additional debugging info from customer.")
            self.assertEqual(messages[0].sender_role, TicketMessage.ROLE_CUSTOMER)

    def test_28_empty_replies_are_rejected(self):
        """Test 28: Empty or whitespace-only reply is rejected."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-EMPTY-REPLY",
                customer_id=self.c1_id,
                subject="Empty reply test",
                description="Initial description text.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        self.client.post(
            f"/customer/tickets/{tid}",
            data={"reply_body": "   "},
            follow_redirects=True,
        )

        with self.app.app_context():
            self.assertEqual(TicketMessage.query.filter_by(ticket_id=tid).count(), 0)

    def test_29_customer_cannot_impersonate_another_sender(self):
        """Test 29: Customer cannot submit a message with an agent or admin role."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-IMPERSONATE-01",
                customer_id=self.c1_id,
                subject="Impersonate test",
                description="Initial description text.",
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        # Attempt to spoof agent role via API
        resp = self.client.post(
            f"/api/customer/tickets/{tid}/reply",
            json={
                "reply_body": "I am an agent approving your refund.",
                "sender_role": "agent",  # Attempted override!
            },
        )
        self.assertEqual(resp.status_code, 201)

        with self.app.app_context():
            msg = TicketMessage.query.filter_by(ticket_id=tid).first()
            self.assertIsNotNone(msg)
            # Role must remain customer
            self.assertEqual(msg.sender_role, TicketMessage.ROLE_CUSTOMER)
            self.assertEqual(msg.sender_name, "Alice Normal")

    def test_30_customer_cannot_reply_to_another_customers_ticket(self):
        """Test 30: Attempting to reply to another customer's ticket returns 403 Forbidden."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-BOB-FORBIDDEN",
                customer_id=self.c2_id,
                subject="Bob Ticket",
                description="Bob Description",
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        # Alice attempts to post reply to Bob's ticket
        self._login(self.customer1)
        resp = self.client.post(
            f"/customer/tickets/{tid}",
            data={"reply_body": "Injected unauthorized reply"},
        )
        self.assertEqual(resp.status_code, 403)

    # --------------------------------------------------------------------------
    # 31-34: Ticket Closure Tests
    # --------------------------------------------------------------------------
    def test_31_customer_can_close_an_eligible_ticket(self):
        """Test 31: Customer can close their open ticket."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-CLOSE-01",
                customer_id=self.c1_id,
                subject="Ticket to close",
                description="Long description for closure test.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.post(
            f"/customer/tickets/{tid}",
            data={"action": "close_ticket"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            refreshed = db.session.get(Ticket, tid)
            self.assertEqual(refreshed.status, Ticket.STATUS_CLOSED)
            self.assertIsNotNone(refreshed.resolved_at)

    def test_32_customer_cannot_close_another_customers_ticket(self):
        """Test 32: Attempting to close another customer's ticket returns 403 Forbidden."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-BOB-CLOSE",
                customer_id=self.c2_id,
                subject="Bob Ticket to close",
                description="Bob description for closure test.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.post(
            f"/customer/tickets/{tid}",
            data={"action": "close_ticket"},
        )
        self.assertEqual(resp.status_code, 403)

    def test_33_invalid_status_transitions_are_rejected(self):
        """Test 33: Customer cannot arbitrarily set ticket status to 'Resolved'."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-INVALID-STAT",
                customer_id=self.c1_id,
                subject="Invalid transition test",
                description="Testing that customers cannot force status transitions.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        # Attempt to spoof status change via form
        self.client.post(
            f"/customer/tickets/{tid}",
            data={"status": "Resolved", "action": "arbitrary_status_change"},
            follow_redirects=True,
        )

        with self.app.app_context():
            refreshed = db.session.get(Ticket, tid)
            # Status must NOT be changed to Resolved
            self.assertNotEqual(refreshed.status, Ticket.STATUS_RESOLVED)

    def test_34_closed_ticket_reply_restrictions_work(self):
        """Test 34: Replies to closed tickets are rejected."""
        with self.app.app_context():
            t = Ticket(
                ticket_number="TKT-ALREADY-CLOSED",
                customer_id=self.c1_id,
                subject="Closed ticket test",
                description="Description of closed ticket.",
                status=Ticket.STATUS_CLOSED,
            )
            db.session.add(t)
            db.session.commit()
            tid = t.id

        self._login(self.customer1)
        resp = self.client.post(
            f"/customer/tickets/{tid}",
            data={"reply_body": "Attempting to reply to closed ticket."},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

        with self.app.app_context():
            # No new message created
            self.assertEqual(TicketMessage.query.filter_by(ticket_id=tid).count(), 0)

    # --------------------------------------------------------------------------
    # 35-42: Security, RBAC, and Architectural Compliance Tests
    # --------------------------------------------------------------------------
    def test_35_customer_cannot_access_admin_routes(self):
        """Test 35: Authenticated customer is blocked from Admin console (403 Forbidden)."""
        self._login(self.customer1)
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_36_customer_cannot_access_agent_routes(self):
        """Test 36: Authenticated customer is blocked from Agent portal (403 Forbidden)."""
        self._login(self.customer1)
        resp = self.client.get("/agent/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_37_csrf_protection_is_active(self):
        """Test 37: CSRF protection rejects state-changing POST requests when token is missing."""
        app_csrf = create_app("testing")
        app_csrf.config["TESTING"] = True
        app_csrf.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        app_csrf.config["WTF_CSRF_ENABLED"] = True

        csrf_client = app_csrf.test_client()
        with app_csrf.app_context():
            db.create_all()
            user = User(name="CSRF Customer", email="csrf_cust@test.com", role=User.ROLE_CUSTOMER)
            user.set_password("Pass123!")
            db.session.add(user)
            db.session.commit()

            with csrf_client.session_transaction() as sess:
                sess["_user_id"] = str(user.id)
                sess["_fresh"] = True

            # POST without CSRF token must fail (400 Bad Request)
            resp = csrf_client.post(
                "/customer/tickets/new",
                data={
                    "subject": "CSRF test ticket",
                    "category": "General",
                    "description": "Attempting POST without valid CSRF token header or input.",
                },
            )
            self.assertEqual(resp.status_code, 400)

    def test_38_unauthenticated_users_redirected(self):
        """Test 38: Unauthenticated access to customer dashboard redirects to login."""
        resp = self.client.get("/customer/dashboard")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_39_phase3_auth_tests_pass(self):
        """Test 39: Phase 3 User password verification and role properties remain intact."""
        with self.app.app_context():
            u = db.session.get(User, self.c1_id)
            self.assertTrue(u.check_password("Password123!"))
            self.assertFalse(u.check_password("WrongPassword!"))
            self.assertTrue(u.is_customer)
            self.assertFalse(u.is_agent)
            self.assertFalse(u.is_admin)

    def test_40_phase4_ai_pipeline_intact(self):
        """Test 40: Phase 4 custom RAG retrieval and classifier services function as expected."""
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            res = retriever.retrieve("Troubleshooting SAML SSO redirect loop Assertion Consumer Service ACS", top_k=1)
            self.assertEqual(res.retrieval_status, "success")
            self.assertGreater(res.similarity_score, 0.35)

    def test_41_no_langchain_imports_or_dependencies(self):
        """Test 41: Asserts zero LangChain imports across project."""
        import sys
        forbidden = ["langchain", "llama_index", "llamaindex"]
        for mod in forbidden:
            self.assertNotIn(mod, sys.modules)

    def test_42_no_demo_records_created_in_real_database(self):
        """Test 42: Freshly initialized database preserves zero-demo data policy."""
        clean_app = create_app("testing")
        clean_app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        with clean_app.app_context():
            db.create_all()
            # Ensure fresh database starts with zero demo users and zero tickets
            demo_agents = User.query.filter(User.role == User.ROLE_AGENT).count()
            demo_custs = User.query.filter(User.role == User.ROLE_CUSTOMER).count()
            demo_tickets = Ticket.query.count()
            self.assertEqual(demo_agents, 0, "No demo agents should exist in fresh clean database")
            self.assertEqual(demo_custs, 0, "No demo customers should exist in fresh clean database")
            self.assertEqual(demo_tickets, 0, "No demo tickets should exist in fresh clean database")
            db.session.remove()
            db.drop_all()


if __name__ == "__main__":
    unittest.main()
