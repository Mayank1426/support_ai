"""
SupportDeskAI - Automated Tests: AI Ticket Classifier
-----------------------------------------------------
Tests 1 to 8:
1. Technical issue classification.
2. Billing issue classification.
3. Account issue classification.
4. General issue classification.
5. Empty text handling.
6. Ambiguous query handling.
7. Confidence score range.
8. Classification confidence remains separate from RAG similarity.
"""

import unittest
from app import create_app
from app.services.classifier_service import classify_ticket, TicketClassifier


class TestClassifier(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")

    def test_01_technical_issue_classification(self):
        with self.app.app_context():
            cat, conf = classify_ticket("Application crash on launch", "The mobile app keeps crashing with null pointer on Android v3.2 update.")
            self.assertEqual(cat, "Technical")
            self.assertGreaterEqual(conf, 0.70)

    def test_02_billing_issue_classification(self):
        with self.app.app_context():
            cat, conf = classify_ticket("Duplicate charge on annual renewal", "I noticed two charges on my credit card statement for the same renewal cycle.")
            self.assertEqual(cat, "Billing")
            self.assertGreaterEqual(conf, 0.70)

    def test_03_account_issue_classification(self):
        with self.app.app_context():
            cat, conf = classify_ticket("SAML SSO redirect loop on login", "Our workspace identity provider ACS URL is looping and failing single sign-on.")
            self.assertEqual(cat, "Account")
            self.assertGreaterEqual(conf, 0.70)

    def test_04_general_issue_classification(self):
        with self.app.app_context():
            cat, conf = classify_ticket("What are your support operating hours?", "Can you tell me the SLA response times and when agents are online?")
            self.assertEqual(cat, "General")
            self.assertGreaterEqual(conf, 0.65)

    def test_05_empty_text_handling(self):
        with self.app.app_context():
            # Completely empty strings
            cat1, conf1 = classify_ticket("", "")
            self.assertEqual(conf1, 0.0)

            # Whitespace and punctuation only
            cat2, conf2 = classify_ticket("   ", "... !!!")
            self.assertEqual(conf2, 0.0)

    def test_06_ambiguous_query_handling(self):
        with self.app.app_context():
            # Ambiguous single word or vague query
            cat, conf = classify_ticket("help please", "need help")
            # Ambiguity should penalize confidence score
            self.assertLess(conf, 0.70)

    def test_07_confidence_score_range(self):
        with self.app.app_context():
            queries = [
                ("Crash error", "Null pointer exception"),
                ("Invoice", "Refund payment"),
                ("Password", "MFA reset"),
                ("Random words", "the sky is blue and trees are green"),
            ]
            for subj, desc in queries:
                _, conf = classify_ticket(subj, desc)
                self.assertGreaterEqual(conf, 0.0)
                self.assertLessEqual(conf, 1.0)

    def test_08_classification_confidence_separate_from_rag_similarity(self):
        with self.app.app_context():
            # Classifier confidence is derived from logistic regression probability,
            # NOT from cosine similarity of KB chunks.
            classifier = TicketClassifier.get_instance()
            cat, conf = classifier.classify("Random non-KB issue with clear technical keywords: crash bug exception")
            self.assertIsInstance(conf, float)
            self.assertEqual(cat, "Technical")
            # Ensure it does not have any rag_similarity attributes
            self.assertFalse(hasattr(classifier, "similarity_score"))


if __name__ == "__main__":
    unittest.main()
