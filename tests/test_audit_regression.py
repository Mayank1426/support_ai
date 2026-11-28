"""
SupportDeskAI - Automated Tests: Phase 4 Audit Regression & Safety Tests
------------------------------------------------------------------------
Tests 41 to 50:
41. Updating an existing KB chunk invalidates the TF-IDF index.
42. Updating an existing KB article title invalidates the TF-IDF index.
43. Deleting a KB chunk invalidates the TF-IDF index.
44. Adding a KB chunk to an existing article invalidates the TF-IDF index.
45. Ambiguous queries do not receive unjustified high confidence.
46. Out-of-domain queries do not receive unjustified high confidence.
47. Grounding validation accepts well-grounded responses.
48. Grounding validation rejects ungrounded responses.
49. Ungrounded Gemini response triggers escalation in AI pipeline.
50. Grounded Gemini response passes validation in AI pipeline.
"""

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk
from app.services.retrieval_service import retrieve_relevant_chunks, KnowledgeBaseRetriever
from app.services.classifier_service import classify_ticket, TicketClassifier
from app.services.llm_service import validate_grounding, LLMResponse
from app.services.ai_pipeline_service import process_ticket_ai_pipeline
from app.services.kb_ingestion_service import ingest_seed_articles


class TestCacheInvalidationRegression(unittest.TestCase):
    """Tests 41-44: KB cache invalidation detects content changes, not just count changes."""

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

        with self.app.app_context():
            db.create_all()
            ingest_seed_articles()
            # Reset retriever singleton state
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_41_chunk_content_update_invalidates_index(self):
        """Test 41: Modifying an existing chunk's text (without changing record count)
        causes the TF-IDF index to rebuild."""
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            # Build initial index
            retriever.retrieve("app crash")
            old_fingerprint = retriever.current_fingerprint
            old_matrix = retriever.chunk_matrix
            self.assertNotEqual(old_fingerprint, "")

            # Modify an existing chunk's text — record count and max ID stay the same
            chunk = KBChunk.query.first()
            self.assertIsNotNone(chunk)
            original_text = chunk.chunk_text
            chunk.chunk_text = "COMPLETELY REPLACED TEXT FOR INVALIDATION TEST"
            chunk.updated_at = datetime.utcnow()
            db.session.commit()

            # Next retrieval should detect the change and rebuild
            retriever.retrieve("app crash")
            new_fingerprint = retriever.current_fingerprint

            self.assertNotEqual(old_fingerprint, new_fingerprint,
                "Fingerprint must change when chunk content is updated")
            self.assertIsNot(old_matrix, retriever.chunk_matrix,
                "TF-IDF matrix must be rebuilt when chunk content changes")

            # Restore original text
            chunk.chunk_text = original_text
            chunk.updated_at = datetime.utcnow()
            db.session.commit()

    def test_42_article_title_update_invalidates_index(self):
        """Test 42: Modifying an existing article's title (without changing record count)
        causes the TF-IDF index to rebuild."""
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.retrieve("billing invoice")
            old_fingerprint = retriever.current_fingerprint

            # Update an article title — counts and max IDs are unchanged
            article = KBArticle.query.first()
            self.assertIsNotNone(article)
            original_title = article.title
            article.title = "MODIFIED TITLE FOR INVALIDATION TEST"
            article.updated_at = datetime.utcnow()
            db.session.commit()

            retriever.retrieve("billing invoice")
            new_fingerprint = retriever.current_fingerprint

            self.assertNotEqual(old_fingerprint, new_fingerprint,
                "Fingerprint must change when article title is updated")

            # Restore
            article.title = original_title
            article.updated_at = datetime.utcnow()
            db.session.commit()

    def test_43_chunk_deletion_invalidates_index(self):
        """Test 43: Deleting an existing chunk changes the fingerprint."""
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.retrieve("app crash")
            old_fingerprint = retriever.current_fingerprint
            old_chunk_count = KBChunk.query.count()

            # Delete the last chunk
            last_chunk = KBChunk.query.order_by(KBChunk.id.desc()).first()
            db.session.delete(last_chunk)
            db.session.commit()

            new_chunk_count = KBChunk.query.count()
            self.assertEqual(new_chunk_count, old_chunk_count - 1)

            retriever.retrieve("app crash")
            new_fingerprint = retriever.current_fingerprint

            self.assertNotEqual(old_fingerprint, new_fingerprint,
                "Fingerprint must change when a chunk is deleted")

    def test_44_chunk_addition_invalidates_index(self):
        """Test 44: Adding a new chunk to an existing article changes the fingerprint."""
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.retrieve("app crash")
            old_fingerprint = retriever.current_fingerprint

            # Add a new chunk to an existing article
            article = KBArticle.query.first()
            new_chunk = KBChunk(
                article_id=article.id,
                section_title="Audit Test Section",
                chunk_text="This is a new chunk added for cache invalidation testing.",
                chunk_index=99,
            )
            db.session.add(new_chunk)
            db.session.commit()

            retriever.retrieve("app crash")
            new_fingerprint = retriever.current_fingerprint

            self.assertNotEqual(old_fingerprint, new_fingerprint,
                "Fingerprint must change when a new chunk is added")


class TestClassifierConfidenceSafety(unittest.TestCase):
    """Tests 45-46: Ambiguous and out-of-domain queries get appropriate confidence."""

    def setUp(self):
        self.app = create_app("testing")

    def test_45_ambiguous_queries_get_low_confidence(self):
        """Test 45: Ambiguous, vague queries must NOT receive confidence >= 0.70."""
        with self.app.app_context():
            ambiguous_queries = [
                ("help", "I need something"),
                ("issue", "there is a problem"),
                ("question", "can you help me with this"),
                ("thing", "something is wrong"),
            ]
            for subj, desc in ambiguous_queries:
                cat, conf = classify_ticket(subj, desc)
                self.assertLess(conf, 0.70,
                    f"Ambiguous query '{subj} {desc}' should not get confidence >= 0.70, "
                    f"got {conf:.4f} classified as {cat}")

    def test_46_out_of_domain_queries_get_low_confidence(self):
        """Test 46: Queries about topics completely unrelated to support
        should not receive unjustified high-confidence classifications."""
        with self.app.app_context():
            ood_queries = [
                ("Quantum physics", "What is Schrodinger equation about"),
                ("Recipe", "How to bake chocolate chip cookies"),
                ("Weather", "Will it rain tomorrow in Tokyo"),
            ]
            for subj, desc in ood_queries:
                cat, conf = classify_ticket(subj, desc)
                self.assertLess(conf, 0.70,
                    f"Out-of-domain query '{subj}' should not get confidence >= 0.70, "
                    f"got {conf:.4f} classified as {cat}")


class TestGroundingValidation(unittest.TestCase):
    """Tests 47-48: Grounding validation function behavior."""

    def setUp(self):
        self.app = create_app("testing")

    def test_47_grounding_validation_accepts_grounded_response(self):
        """Test 47: A response that uses vocabulary from the retrieved context
        should receive a reasonable grounding score."""
        with self.app.app_context():
            context = (
                "To resolve post-update app crashes, clear the application cache "
                "in Settings > Apps > SupportDesk. Then update to version 3.2.1. "
                "If the issue persists, uninstall and reinstall the application."
            )
            response = (
                "Please clear your app cache by going to Settings > Apps > SupportDesk "
                "and clearing the cache. After that, update to version 3.2.1. "
                "If the crash continues, try uninstalling and reinstalling the app."
            )
            score = validate_grounding(response, context)
            self.assertGreaterEqual(score, 0.15,
                f"Well-grounded response should score >= 0.15, got {score}")
            self.assertLessEqual(score, 1.0)

    def test_48_grounding_validation_rejects_ungrounded_response(self):
        """Test 48: A response that completely diverges from the retrieved context
        should receive a very low grounding score."""
        with self.app.app_context():
            context = (
                "To resolve post-update app crashes, clear the application cache "
                "in Settings > Apps > SupportDesk. Then update to version 3.2.1."
            )
            ungrounded_response = (
                "Our company was founded in 1985 in Silicon Valley. We have offices "
                "in 47 countries and employ over 50,000 people worldwide. Our CEO "
                "recently announced a new partnership with a major automotive manufacturer."
            )
            score = validate_grounding(ungrounded_response, context)
            self.assertLess(score, 0.15,
                f"Ungrounded response should score < 0.15, got {score}")

    def test_48b_grounding_validation_handles_empty_inputs(self):
        """Test 48b: Empty or whitespace-only inputs return 0.0."""
        with self.app.app_context():
            self.assertEqual(validate_grounding("", "some context"), 0.0)
            self.assertEqual(validate_grounding("some response", ""), 0.0)
            self.assertEqual(validate_grounding("   ", "   "), 0.0)


class TestPipelineGroundingIntegration(unittest.TestCase):
    """Tests 49-50: Grounding validation integrated into the AI pipeline."""

    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

        with self.app.app_context():
            db.create_all()
            ingest_seed_articles()
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

            self.normal_customer = User(
                name="Audit Test Customer",
                email="audit_normal@test.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            self.normal_customer.set_password("SecurePassword123!")
            db.session.add(self.normal_customer)
            db.session.commit()
            self.normal_customer_id = self.normal_customer.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    @patch("app.services.ai_pipeline_service.validate_grounding")
    def test_49_ungrounded_response_triggers_escalation(self, mock_validate, mock_llm):
        """Test 49: When grounding validation fails (score below threshold),
        the response is discarded and ticket is escalated to human agent."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Fabricated answer with no relation to KB context whatsoever.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )
        # Grounding validation returns a score below the 0.15 threshold
        mock_validate.return_value = 0.05

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-AUDIT-001",
                customer_id=self.normal_customer_id,
                subject="App crashes immediately after version update",
                description="The mobile app crashes on launch after updating to the latest version.",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "human_escalation")
            self.assertEqual(ticket.status, Ticket.STATUS_OPEN)

            # No customer-visible AI message should exist
            msg_count = TicketMessage.query.filter_by(
                ticket_id=ticket.id,
                sender_role=TicketMessage.ROLE_AI,
            ).count()
            self.assertEqual(msg_count, 0,
                "Ungrounded response must not produce a customer-visible message")

    @patch("app.services.ai_pipeline_service.generate_grounded_response")
    @patch("app.services.ai_pipeline_service.validate_grounding")
    def test_50_grounded_response_passes_validation(self, mock_validate, mock_llm):
        """Test 50: When grounding validation passes (score above threshold),
        the auto-answer is delivered as expected for normal customers."""
        mock_llm.return_value = LLMResponse(
            success=True,
            text="Please clear your app cache in Settings and update to v3.2.1.",
            article_title="Post-Update App Crashes",
            is_grounded=True,
        )
        # Grounding validation returns a score above the 0.15 threshold
        mock_validate.return_value = 0.45

        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TICK-AUDIT-002",
                customer_id=self.normal_customer_id,
                subject="App crashes immediately after version update",
                description="The mobile app crashes on launch after updating to the latest version.",
                priority=Ticket.PRIORITY_MEDIUM,
            )
            db.session.add(ticket)
            db.session.commit()

            result = process_ticket_ai_pipeline(ticket)

            self.assertEqual(result.decision, "auto_answer")
            self.assertIsNotNone(ticket.ai_suggested_response)

            # Customer-visible AI message should exist
            ai_messages = TicketMessage.query.filter_by(
                ticket_id=ticket.id,
                sender_role=TicketMessage.ROLE_AI,
            ).all()
            self.assertEqual(len(ai_messages), 1,
                "Grounded response should produce exactly one customer-visible message")


if __name__ == "__main__":
    unittest.main()
