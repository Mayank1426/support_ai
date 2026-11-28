"""
SupportDeskAI - Ticket Classifier Service
-----------------------------------------
Lightweight, explainable Scikit-learn classifier for incoming support tickets.
Categorizes issues into Technical, Billing, Account, or General.
Calculates separate classification confidence scores based on class probabilities.
NO LangChain or Gemini used for classification.

IMPORTANT — Confidence Score Interpretation:
    The confidence value returned by classify() is the top-class posterior
    probability estimate from sklearn LogisticRegression.predict_proba().
    It is NOT a formally calibrated probability score.

    With the current small training dataset (49 labeled samples across 4
    categories), these probabilities are directionally useful for threshold
    gating but should not be interpreted as precise probabilistic guarantees.

    Ambiguous or out-of-domain queries naturally produce low scores (e.g.
    ~0.25–0.40) because the probability mass is spread across categories,
    which is the intended safety behavior for escalation gating.

KNOWN LIMITATIONS:
    - 49-sample training set: adequate for TF-IDF + LogisticRegression on
      4 well-separated categories, but not statistically robust for edge
      cases or adversarial inputs.
    - No formal calibration: Platt scaling or isotonic regression could
      improve probability estimates if more labeled data becomes available.
    - Domain-specific: trained only on SupportDeskAI KB topics. Completely
      novel domains may produce overconfident predictions if vocabulary
      overlaps by coincidence.
    - No cross-validation evaluation performed due to small sample size.
      Accuracy, precision, and recall claims should not be made without
      proper held-out evaluation data.
"""

import os
import logging
from typing import Dict, List, Optional, Tuple
import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from app.config import Config, BASE_DIR
from app.services.text_preprocessing_service import prepare_for_tfidf

logger = logging.getLogger(__name__)

# Valid Support Categories
CATEGORIES = ("Technical", "Billing", "Account", "General")

# Category mapping from trained model classes (AC, BI, GE, TE) to application categories
LABEL_MAP: Dict[str, str] = {
    "AC": "Account",
    "BI": "Billing",
    "GE": "General",
    "TE": "Technical",
    "Account": "Account",
    "Billing": "Billing",
    "General": "General",
    "Technical": "Technical",
}

# Labeled Domain Training Dataset based on Knowledge-Base Articles & Real Support Tickets
TRAINING_DATA: List[Tuple[str, str]] = [
    # Technical
    ("App crashes immediately on startup after update", "Technical"),
    ("Application keeps closing with null pointer error on Android", "Technical"),
    ("Webhook signature verification failed with 401 unauthorized HMAC-SHA256", "Technical"),
    ("API rate limit exceeded returning HTTP 429 Too Many Requests status code", "Technical"),
    ("Local cache corrupted leading to blank dashboard screen in desktop app", "Technical"),
    ("REST API endpoints timing out during database synchronization", "Technical"),
    ("500 internal server error when uploading payload via SDK", "Technical"),
    ("App crashing repeatedly after installing latest software patch v3.2.1", "Technical"),
    ("Webhook payload raw bytes HMAC hash comparison failing", "Technical"),
    ("Clear local application cache and storage to fix crash loop", "Technical"),
    ("SSL certificate error and connection refused on websocket port", "Technical"),
    ("Bug in export button causing memory leak and browser freeze", "Technical"),

    # Billing
    ("Duplicate charge on annual renewal credit card statement", "Billing"),
    ("Where can I download my monthly invoice and tax receipt PDF", "Billing"),
    ("Need invoice split 60/40 between two regional cost centers with GST", "Billing"),
    ("Refund request for accidental double charge on subscription", "Billing"),
    ("Update expired credit card and payment billing address", "Billing"),
    ("Unable to download latest monthly tax invoice and receipt", "Billing"),
    ("Subscription renewed unexpectedly, need immediate cancellation and refund", "Billing"),
    ("Payment failed with card declined error code on monthly cycle", "Billing"),
    ("Invoice split across regional billing entities with separate tax IDs", "Billing"),
    ("When does my annual subscription cycle renew and bill my card", "Billing"),
    ("Enterprise billing inquiry regarding wire transfer and ACH payments", "Billing"),
    ("Overcharged on recent monthly bill after upgrading subscription", "Billing"),
    ("Requesting formal VAT receipt and breakdown for corporate accounting", "Billing"),

    # Account
    ("Infinite SAML SSO redirect loop on corporate workspace login", "Account"),
    ("SAML redirect loop due to assertion consumer service ACS URL mismatch", "Account"),
    ("Update account recovery email address and phone number", "Account"),
    ("Lost access to authenticator app, need MFA multi-factor reset", "Account"),
    ("Account locked out after entering incorrect password three times", "Account"),
    ("Single Sign-On SSO authentication failing due to server clock drift", "Account"),
    ("Change corporate login credentials and verify security question", "Account"),
    ("Cannot receive password reset verification email link in inbox", "Account"),
    ("How do I upgrade from Normal customer tier to Premium customer tier", "Account"),
    ("Two-factor authentication 2FA backup recovery codes not working", "Account"),
    ("Request to transfer account ownership to another corporate administrator", "Account"),
    ("Profile email change requires verification code confirmation", "Account"),

    # General
    ("What are your support desk operating hours and response times", "General"),
    ("Service Level Agreement SLA response commitments for urgent tickets", "General"),
    ("How does the ticket lifecycle work from submission to resolution", "General"),
    ("Where can I find the product documentation and user guide", "General"),
    ("General inquiry regarding platform features and roadmap", "General"),
    ("How do I submit feedback or feature suggestions to the engineering team", "General"),
    ("What is the difference between Normal tier and Premium customer tier", "General"),
    ("Need contact phone number and address for corporate headquarters", "General"),
    ("How do I escalate a ticket to a human support agent", "General"),
    ("General questions about company terms of service and privacy policy", "General"),
]


class TicketClassifier:
    """
    Singleton Scikit-learn Classifier with probabilistic confidence scoring.
    Loads pre-trained TF-IDF vectorizer and LogisticRegression model from ml_models/
    using joblib in production, with fallback training preserved for isolated testing.
    """

    _instance = None

    def __init__(self, use_saved: Optional[bool] = None):
        self.pipeline: Optional[Pipeline] = None
        self.model: Optional[LogisticRegression] = None
        self.vectorizer: Optional[TfidfVectorizer] = None
        self.is_production_model: bool = False
        self.model_source: str = ""

        # Determine whether to load production saved model
        if use_saved is None:
            from flask import has_app_context, current_app
            if has_app_context():
                should_use_saved = current_app.config.get("USE_SAVED_CLASSIFIER", True)
            else:
                should_use_saved = getattr(Config, "USE_SAVED_CLASSIFIER", True)
        else:
            should_use_saved = use_saved

        if should_use_saved:
            self._load_saved_model()
        else:
            self._train_fallback()

    @classmethod
    def get_instance(cls, use_saved: Optional[bool] = None, force_reload: bool = False) -> "TicketClassifier":
        if cls._instance is None or force_reload:
            cls._instance = TicketClassifier(use_saved=use_saved)
        return cls._instance

    def _load_saved_model(self):
        """
        Loads the pre-trained TF-IDF vectorizer and Logistic Regression classifier using joblib.
        Raises an explicit error if files cannot be found or loaded in production.
        """
        vec_path = getattr(Config, "VECTORIZER_PATH", str(BASE_DIR / "ml_models" / "tfidf_vectorizer.pkl"))
        clf_path = getattr(Config, "CLASSIFIER_PATH", str(BASE_DIR / "ml_models" / "ticket_classifier.pkl"))

        if not os.path.exists(vec_path):
            raise FileNotFoundError(f"Production TF-IDF vectorizer file not found at: {vec_path}")
        if not os.path.exists(clf_path):
            raise FileNotFoundError(f"Production Ticket classifier file not found at: {clf_path}")

        try:
            self.vectorizer = joblib.load(vec_path)
            self.model = joblib.load(clf_path)
            self.is_production_model = True
            self.model_source = f"Loaded from {clf_path}"
            logger.info("Successfully loaded production TicketClassifier and TfidfVectorizer from %s", Config.MODEL_DIR)
        except Exception as exc:
            logger.error("Failed to load production classifier model: %s", exc)
            raise RuntimeError(f"Failed to load production classifier model: {exc}") from exc

    def _train_fallback(self):
        """
        Fits in-memory TF-IDF Vectorizer and Logistic Regression on the 49-sample training set.
        Retained strictly as a fallback for isolated unit tests.
        """
        texts = [prepare_for_tfidf(text) for text, _ in TRAINING_DATA]
        labels = [label for _, label in TRAINING_DATA]

        self.pipeline = Pipeline([
            ("tfidf", TfidfVectorizer(
                ngram_range=(1, 2),
                stop_words="english",
                sublinear_tf=True,
                min_df=1,
            )),
            ("clf", LogisticRegression(
                C=25.0,
                solver="lbfgs",
                max_iter=300,
                random_state=42,
            )),
        ])
        self.pipeline.fit(texts, labels)
        self.is_production_model = False
        self.model_source = "In-memory fallback (49 samples)"
        logger.info("TicketClassifier fallback model initialized on %d domain samples.", len(texts))

    def classify(self, text: str) -> Tuple[str, float]:
        """
        Classifies incoming ticket text.

        Returns:
            (predicted_category, classification_confidence)

        Confidence is the top-class posterior probability from LogisticRegression.predict_proba().
        Category labels (AC, BI, GE, TE) from the trained model are translated via LABEL_MAP.
        """
        cleaned = prepare_for_tfidf(text)
        if not cleaned or len(cleaned.split()) < 2:
            # Fallback for empty or single-character gibberish
            return "General", 0.0

        if self.is_production_model and self.vectorizer is not None and self.model is not None:
            # Production saved model inference
            X = self.vectorizer.transform([cleaned])
            probas = self.model.predict_proba(X)[0]
            classes = self.model.classes_

            # Pair class with probability and sort descending
            ranked = sorted(zip(classes, probas), key=lambda x: x[1], reverse=True)
            top_raw_cat, top_prob = ranked[0]
            top_cat = LABEL_MAP.get(str(top_raw_cat), str(top_raw_cat))
            confidence = float(top_prob)
            return top_cat, round(confidence, 4)
        elif self.pipeline is not None:
            # Fallback in-memory pipeline inference
            probas = self.pipeline.predict_proba([cleaned])[0]
            classes = self.pipeline.classes_

            ranked = sorted(zip(classes, probas), key=lambda x: x[1], reverse=True)
            top_raw_cat, top_prob = ranked[0]
            top_cat = LABEL_MAP.get(str(top_raw_cat), str(top_raw_cat))
            confidence = float(top_prob)
            return top_cat, round(confidence, 4)
        else:
            raise RuntimeError("TicketClassifier has neither a production model nor a fallback pipeline initialized.")


def classify_ticket(subject: str, description: str) -> Tuple[str, float]:
    """
    Public interface to classify ticket by subject and description.
    Returns: (predicted_category, classification_confidence)
    """
    combined_text = f"{subject or ''} {description or ''}".strip()
    classifier = TicketClassifier.get_instance()
    return classifier.classify(combined_text)
