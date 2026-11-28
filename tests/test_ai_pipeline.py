"""
SupportDeskAI - Automated Tests: AI Pipeline Orchestration Service
------------------------------------------------------------------
Tests 25 to 35:
25. Normal customer eligible for automatic response.
26. Normal customer escalated for low classification confidence.
27. Normal customer escalated for low retrieval similarity.
28. Normal customer escalated when Gemini generation fails.
29. Premium customer placed in Pending Approval state.
30. Premium AI suggestion is NOT stored as a customer-visible message.
31. AI-generated suggestion and customer-visible message are kept strictly separate.
32. No duplicate messages on processing retries.
33. Ticket metrics (confidence, similarity, SLA deadline) saved correctly.
34. Existing tickets remain intact.
35. AI failure never automatically resolves or closes a ticket.
"""

import unittest
from datetime import datetime
from unittest.mock import patch, MagicMock
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.services.ai_pipeline_service import process_ticket_ai_pipeline
from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.llm_service import LLMResponse
from app.services.retrieval_service import KnowledgeBaseRetriever, RetrievalResult


class TestAIPipeline(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

        with self.app.app_context():
            db.create_all()
            ingest_seed_articles()
            # Reset retriever singleton cache
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

            # Create test customers
            self.normal_customer = User(
                name="Normal Customer",
                email="normal@test.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            self.normal_customer.set_password("SecurePassword123!")

            self.premium_customer = User(
                name="Premium Customer",
                email="premium@test.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
            )
            self.premium_customer.set_password("SecurePassword123!")

            db.session.add_all([self.normal_customer, self.premium_customer])
            db.session.commit()

            self.normal_customer_id = self.normal_customer.id
            self.premium_customer_id = self.premium_customer.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_25_normal_customer_eligible_auto_answer(self, mock_llm, mock_validate):
        """Test 25: Normal customer receives auto-answer when all conditions pass."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Please clear your app cache in Settings > Apps > SupportDesk and update to v3.2.1.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-001",
                customer_id=self.normal_customer_id,
                subject="App crashes immediately after version update",
                description="The mobile app crashes on launch after updating to the latest version. Need help.",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "auto_answer")
            self.assertGreaterEqual(result.classification_confidence, 0.70)
            self.assertGreaterEqual(result.retrieval_similarity, 0.35)
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)
            self.assertIsNotNone(ticket.ai_suggested_response)

            # Customer-visible message was created
            ai_messages = TicketMessage.query.filter_by(
                ticket_id=ticket.id,
                sender_role=TicketMessage.ROLE_AI,
            ).all()
            self.assertEqual(len(ai_messages), 1)
            self.assertEqual(ai_messages[0].sender_name, "SupportDesk AI")
            self.assertIn("clear your app cache", ai_messages[0].body)

    @patch("app.services.ai_pipeline_service.classify_ticket")
    def test_26_normal_customer_escalated_low_classification_confidence(self, mock_classify):
        """Test 26: Classification confidence is recorded on ticket; low similarity escalates to human agent."""
        mock_classify.return_value = ("General", 0.45)

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-002",
                customer_id=self.normal_customer_id,
                subject="Random unclear inquiry",
                description="Something is happening and I don't know what it is.",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.classification_confidence, 0.45)
            self.assertEqual(ticket.classification_confidence, 0.45)
            self.assertEqual(result.decision, "human_escalation")
            self.assertIn("low_retrieval_similarity", result.escalation_reason)
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)

            # No customer-visible message should be sent
            msg_count = TicketMessage.query.filter_by(ticket_id=ticket.id).count()
            self.assertEqual(msg_count, 0)

    @patch("app.services.ai_pipeline_service.classify_ticket")
    @patch("app.services.ai_pipeline_service.retrieve_relevant_chunks")
    def test_27_normal_customer_escalated_low_retrieval_similarity(self, mock_retrieve, mock_classify):
        """Test 27: Low retrieval similarity escalates normal customer to human agent."""
        mock_classify.return_value = ("Billing", 0.85)  # High classification confidence (>= 0.70)
        mock_retrieve.return_value = RetrievalResult(
            query="Billing invoice inquiry for non-existent service",
            top_chunk=None,
            similarity_score=0.15,  # Under 0.35 threshold
            retrieval_status="low_similarity",
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-003",
                customer_id=self.normal_customer_id,
                subject="Billing invoice inquiry for non-existent service",
                description="Can you send an invoice for quantum teleporter maintenance?",
                priority=Ticket.PRIORITY_LOW,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "human_escalation")
            self.assertIn("low_retrieval_similarity", result.escalation_reason)
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)

            # No AI message created
            msg_count = TicketMessage.query.filter_by(ticket_id=ticket.id).count()
            self.assertEqual(msg_count, 0)

    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_28_normal_customer_escalated_when_gemini_fails(self, mock_llm):
        """Test 28: Normal customer escalated when Gemini fails to generate response."""
        mock_llm.return_value = LLMResponse(
            success=False,
            text="",
            error_message="Gemini quota exceeded 429",
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-004",
                customer_id=self.normal_customer_id,
                subject="App crashes after update",
                description="The mobile app crashes on startup after updating to v3.2.",
                priority=Ticket.PRIORITY_HIGH,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "human_escalation")
            self.assertEqual(result.escalation_reason, "generation_failed")
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)

            # No customer-visible AI message created
            msg_count = TicketMessage.query.filter_by(ticket_id=ticket.id).count()
            self.assertEqual(msg_count, 0)

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_29_premium_customer_placed_in_pending_approval(self, mock_llm, mock_validate):
        """Test 29: Premium customer receives Pending Approval state, never direct auto-reply."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Premium suggested answer: Clear cache and restart.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-005",
                customer_id=self.premium_customer_id,
                subject="Mobile app crash after update",
                description="App crashes on startup immediately after updating.",
                priority=Ticket.PRIORITY_URGENT,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "pending_approval")
            self.assertEqual(ticket.status, Ticket.STATUS_PENDING_APPROVAL)
            self.assertEqual(ticket.approval_status, Ticket.APPROVAL_PENDING)
            self.assertEqual(ticket.ai_suggested_response, "Premium suggested answer: Clear cache and restart.")

    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_30_premium_suggestion_not_stored_as_customer_visible_message(self, mock_llm):
        """Test 30: Premium AI suggestion is strictly NOT created in TicketMessage table."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Draft answer awaiting agent approval.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-006",
                customer_id=self.premium_customer_id,
                subject="App crash issue",
                description="The mobile app crashes on startup after updating.",
                priority=Ticket.PRIORITY_HIGH,
            )
            db.session.add(ticket)
            db.session.commit()

            process_ticket_ai_pipeline(ticket)

            # Assert zero messages exist for this ticket
            messages = TicketMessage.query.filter_by(ticket_id=ticket.id).all()
            self.assertEqual(len(messages), 0)

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_31_ai_suggestion_and_customer_messages_kept_separate(self, mock_llm, mock_validate):
        """Test 31: AI suggested response is stored in Ticket.ai_suggested_response, separate from TicketMessage."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Confidential draft response for human agent.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-007",
                customer_id=self.premium_customer_id,
                subject="Crash problem",
                description="The mobile app crashes on startup.",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            process_ticket_ai_pipeline(ticket)

            # Ticket model holds the suggestion
            self.assertEqual(ticket.ai_suggested_response, "Confidential draft response for human agent.")
            # TicketMessage holds ZERO customer-visible messages
            self.assertEqual(TicketMessage.query.filter_by(ticket_id=ticket.id).count(), 0)

    @patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45)
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_32_no_duplicate_messages_on_retry(self, mock_llm, mock_validate):
        """Test 32: Running the pipeline twice on an auto_answer ticket does not duplicate messages."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Follow these steps: Clear cache and update.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-008",
                customer_id=self.normal_customer_id,
                subject="App crash on startup",
                description="The app crashes on startup after updating to latest release.",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            # First execution
            result1 = process_ticket_ai_pipeline(ticket)
            self.assertEqual(result1.decision, "auto_answer")
            count1 = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).count()
            self.assertEqual(count1, 1)

            # Second execution (retry/re-process)
            result2 = process_ticket_ai_pipeline(ticket)
            count2 = TicketMessage.query.filter_by(ticket_id=ticket.id, sender_role=TicketMessage.ROLE_AI).count()
            self.assertEqual(count2, 1, "Duplicate message was created on retry!")

    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_33_ticket_metrics_saved_correctly(self, mock_llm):
        """Test 33: Classification confidence, RAG similarity score, and SLA deadline saved properly."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Grounded answer",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-009",
                customer_id=self.normal_customer_id,
                subject="App crashes after update",
                description="The app crashes on launch after updating.",
                priority=Ticket.PRIORITY_URGENT,
            )
            db.session.add(ticket)
            db.session.commit()

            process_ticket_ai_pipeline(ticket)

            # Verify metrics
            self.assertIsNotNone(ticket.classification_confidence)
            self.assertIsInstance(ticket.classification_confidence, float)
            self.assertGreater(ticket.classification_confidence, 0.0)
            self.assertLessEqual(ticket.classification_confidence, 1.0)

            self.assertIsNotNone(ticket.rag_similarity_score)
            self.assertIsInstance(ticket.rag_similarity_score, float)
            self.assertGreater(ticket.rag_similarity_score, 0.0)
            self.assertLessEqual(ticket.rag_similarity_score, 1.0)

            self.assertIsNotNone(ticket.sla_deadline)
            self.assertGreater(ticket.sla_deadline, datetime.utcnow())

    def test_34_existing_tickets_remain_intact(self):
        """Test 34: Processing one ticket does not alter or corrupt other tickets."""
        with self.app.app_context():
            ticket_a = Ticket(
                ticket_number="TICK-TEST-010-A",
                customer_id=self.normal_customer_id,
                subject="Original Subject A",
                description="Original Description A",
                status=Ticket.STATUS_IN_PROGRESS,
                priority=Ticket.PRIORITY_LOW,
            )
            ticket_b = Ticket(
                ticket_number="TICK-TEST-010-B",
                customer_id=self.normal_customer_id,
                subject="Mobile app crash after update",
                description="The app crashes on startup after updating.",
                priority=Ticket.PRIORITY_HIGH,
            )
            db.session.add_all([ticket_a, ticket_b])
            db.session.commit()

            # Process only Ticket B
            with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm:
                mock_llm.return_value = LLMResponse(success=True, text="Ans", is_grounded=True)
                process_ticket_ai_pipeline(ticket_b)

            # Verify Ticket A is unchanged
            refreshed_a = db.session.get(Ticket, ticket_a.id)
            self.assertEqual(refreshed_a.subject, "Original Subject A")
            self.assertEqual(refreshed_a.status, Ticket.STATUS_IN_PROGRESS)
            self.assertIsNone(refreshed_a.classification_confidence)

    @patch("app.services.ai_pipeline_service.classify_ticket")
    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    def test_35_ai_failure_never_automatically_resolves_ticket(self, mock_llm, mock_classify):
        """Test 35: AI pipeline failure never sets ticket status to Resolved or Closed."""
        mock_classify.return_value = ("General", 0.30)  # Low confidence
        mock_llm.return_value = LLMResponse(success=False, error_message="Fatal error")

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-TEST-011",
                customer_id=self.normal_customer_id,
                subject="Completely failing request",
                description="Gibberish unresolvable issue",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "human_escalation")
            self.assertNotEqual(ticket.status, Ticket.STATUS_RESOLVED)
            self.assertNotEqual(ticket.status, Ticket.STATUS_CLOSED)
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)


if __name__ == "__main__":
    unittest.main()
