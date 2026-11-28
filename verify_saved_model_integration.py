"""
SupportDeskAI - Automated Verification of Saved ML Model Integration
--------------------------------------------------------------------
Verifies:
1. Model loading from ml_models/ using joblib.
2. Production model runtime status (is_production_model == True).
3. Exact category mapping from AC, BI, GE, TE to Account, Billing, General, Technical.
4. Ticket creation workflow integration (create_ticket -> AI pipeline -> classify_ticket).
5. Explicit error raised in production if model files are missing (no silent fallback).
"""

import os
import sys
import unittest

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app, db
from app.config import Config
from app.models.user import User
from app.models.ticket import Ticket
from app.services.classifier_service import TicketClassifier, classify_ticket
from app.services.ticket_service import create_customer_ticket


class TestSavedModelIntegration(unittest.TestCase):

    def test_01_saved_model_loads_and_identifies_as_production(self):
        """Verify the classifier loads the production joblib files and reports is_production_model = True."""
        clf = TicketClassifier.get_instance(use_saved=True, force_reload=True)
        self.assertTrue(clf.is_production_model)
        self.assertIn("Loaded from", clf.model_source)
        self.assertIsNotNone(clf.vectorizer)
        self.assertIsNotNone(clf.model)
        print("  ✓ Test 1: Production model successfully loaded via joblib.")

    def test_02_label_mapping_all_four_categories(self):
        """Verify that predictions from AC, BI, GE, TE map to Account, Billing, General, Technical."""
        clf = TicketClassifier.get_instance(use_saved=True, force_reload=True)

        samples = [
            ("I was charged twice on my credit card statement for renewal", "Billing"),
            ("Cannot login with SAML SSO, password reset email not received", "Account"),
            ("Application crash on startup after update with null pointer", "Technical"),
            ("What are your support desk operating hours and phone number?", "General"),
        ]

        for text, expected in samples:
            cat, conf = clf.classify(text)
            self.assertEqual(cat, expected, f"Failed for '{text}': got {cat}, expected {expected}")
            self.assertGreater(conf, 0.0)
            self.assertLessEqual(conf, 1.0)
            print(f"  ✓ Test 2: '{text[:35]}...' -> {cat} (Conf: {conf:.4f})")

    def test_03_ticket_creation_workflow_uses_saved_model(self):
        """Verify an actual ticket created through create_ticket() uses the saved model."""
        app = create_app("development")
        with app.app_context():
            # Ensure production model is active in development mode
            clf = TicketClassifier.get_instance(use_saved=True, force_reload=True)
            self.assertTrue(clf.is_production_model)

            # Get or create customer
            cust = User.query.filter_by(role=User.ROLE_CUSTOMER).first()
            if not cust:
                cust = User(
                    name="Test Buyer",
                    email="buyer@test.com",
                    role=User.ROLE_CUSTOMER,
                    customer_tier=User.TIER_NORMAL,
                )
                cust.set_password("SecurePassword123!")
                db.session.add(cust)
                db.session.commit()

            # Submit actual ticket through application workflow:
            # create_customer_ticket() -> process_ticket_ai_pipeline() -> classify_ticket()
            subj = "Billing duplicate charge inquiry"
            desc = "I was charged twice on my credit card statement for my annual subscription renewal."
            ticket, ai_res = create_customer_ticket(
                customer_id=cust.id,
                subject=subj,
                description=desc,
                category=None,  # Leave empty so AI pipeline assigns predicted category
                priority="Medium",
            )

            try:
                self.assertIsNotNone(ticket.id)
                self.assertEqual(ticket.category, "Billing")
                self.assertGreater(ticket.classification_confidence, 0.0)
                self.assertEqual(ai_res.category, "Billing")
                print(f"  ✓ Test 3: Actual ticket #{ticket.ticket_number} classified as '{ticket.category}' with confidence {ticket.classification_confidence:.4f} using saved model.")
            finally:
                # Clean up test ticket and test user
                db.session.delete(ticket)
                if cust.email == "buyer@test.com":
                    db.session.delete(cust)
                db.session.commit()

    def test_04_no_silent_fallback_on_missing_production_model(self):
        """Verify that in production mode, missing model files raise FileNotFoundError instead of silently falling back."""
        # Temporarily point to a non-existent path
        orig_path = Config.CLASSIFIER_PATH
        try:
            Config.CLASSIFIER_PATH = "non_existent_model.pkl"
            with self.assertRaises(FileNotFoundError):
                TicketClassifier(use_saved=True)
            print("  ✓ Test 4: Missing production model raises FileNotFoundError (no silent fallback).")
        finally:
            Config.CLASSIFIER_PATH = orig_path


if __name__ == "__main__":
    unittest.main()
