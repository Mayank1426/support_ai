"""
SupportDeskAI - Duplicate Ticket Detection Service (Phase 10)
-----------------------------------------------------------
Identifies potential duplicate tickets submitted by the same customer
within a 24-hour window using TF-IDF and NumPy cosine similarity.

Business & Academic Rules:
1. Detect duplicates only for the SAME customer.
2. Consider only existing tickets with status 'Open' and created within the last 24 hours.
3. Compare new ticket's subject and description against existing tickets.
4. Cosine similarity threshold >= 0.80 to identify a duplicate.
5. Links new ticket to the highest-scoring eligible existing ticket.
6. Never link tickets belonging to different customers.
7. Ignore closed, resolved, or older tickets (> 24 hours).
8. Reuses compute_cosine_similarity from retrieval_service (NumPy dot product & L2 norms).
"""

import logging
from datetime import datetime, timedelta
from typing import Optional, Tuple, List
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from app.config import Config
from app.extensions import db
from app.models.ticket import Ticket
from app.services.retrieval_service import compute_cosine_similarity
from app.services.text_preprocessing_service import prepare_for_tfidf

logger = logging.getLogger(__name__)


def detect_duplicate_ticket(
    customer_id: int,
    subject: str,
    description: str,
    exclude_ticket_id: Optional[int] = None,
    threshold: Optional[float] = None,
    window_hours: Optional[int] = None,
) -> Tuple[Optional[Ticket], float]:
    """
    Evaluates whether the given subject and description represent a duplicate of
    an open ticket created by the SAME customer within the last 24 hours.

    Parameters:
        customer_id: The ID of the authenticated customer submitting the ticket.
        subject: The subject of the new ticket.
        description: The description of the new ticket.
        exclude_ticket_id: Optional ticket ID to exclude from comparison (prevents self-comparison).
        threshold: Minimum cosine similarity score to qualify as duplicate (default from Config: 0.80).
        window_hours: Time window in hours to look back (default from Config: 24).

    Returns:
        A tuple of (matched_parent_ticket, highest_similarity_score).
        If no duplicate meets the threshold or no candidates exist, returns (None, highest_similarity_score).
    """
    if threshold is None:
        threshold = getattr(Config, "DUPLICATE_SIMILARITY_THRESHOLD", 0.80)
    if window_hours is None:
        window_hours = getattr(Config, "DUPLICATE_WINDOW_HOURS", 24)

    # 1. Customer Isolation & Eligibility Query
    cutoff = datetime.utcnow() - timedelta(hours=window_hours)
    query = Ticket.query.filter(
        Ticket.customer_id == customer_id,
        Ticket.status == Ticket.STATUS_OPEN,
        Ticket.created_at >= cutoff,
    )

    if exclude_ticket_id is not None:
        query = query.filter(Ticket.id != exclude_ticket_id)

    # Order candidates chronologically so ties favor the earlier parent ticket
    candidates: List[Ticket] = query.order_by(Ticket.created_at.asc()).all()

    if not candidates:
        logger.debug("No eligible open candidates found for customer %s in the last %d hours.", customer_id, window_hours)
        return None, 0.0

    # 2. Text Preprocessing
    new_text_raw = f"{subject or ''} {description or ''}".strip()
    new_text_clean = prepare_for_tfidf(new_text_raw)

    candidate_texts = [
        prepare_for_tfidf(f"{c.subject or ''} {c.description or ''}".strip())
        for c in candidates
    ]

    # Handle zero vectors / empty content safely
    if not new_text_clean.strip():
        logger.warning("Ticket text produced empty tokens after preprocessing. Cannot compute similarity.")
        return None, 0.0

    # 3. TF-IDF Vectorization
    try:
        vectorizer = TfidfVectorizer(
            ngram_range=(1, 1),
            stop_words="english",
            min_df=1,
            token_pattern=r"(?u)\b\w+\b",
        )
        corpus = [new_text_clean] + candidate_texts
        matrix = vectorizer.fit_transform(corpus)
    except ValueError as exc:
        # Handles cases where stop words or punctuation leave empty vocabulary
        logger.warning("TF-IDF vectorizer failed on corpus: %s", exc)
        return None, 0.0

    # 4. NumPy Cosine Similarity Computation
    new_vec = matrix[0]
    candidate_matrix = matrix[1:]

    similarity_scores: np.ndarray = compute_cosine_similarity(new_vec, candidate_matrix)

    # 5. Evaluate Highest Scoring Candidate
    best_candidate: Optional[Ticket] = None
    best_score: float = 0.0

    for idx, cand in enumerate(candidates):
        score = float(similarity_scores[idx])
        # Pick higher score; on tie, retain existing best (earlier creation date)
        if score > best_score:
            best_score = score
            best_candidate = cand

    best_score_rounded = round(float(best_score), 4)

    if best_score_rounded >= threshold and best_candidate is not None:
        logger.info(
            "Duplicate ticket detected for customer %d: matches Ticket #%s (score=%.4f >= threshold=%.2f)",
            customer_id,
            best_candidate.ticket_number,
            best_score_rounded,
            threshold,
        )
        return best_candidate, best_score_rounded

    logger.debug(
        "No duplicate match reached threshold for customer %d (max score=%.4f < threshold=%.2f)",
        customer_id,
        best_score_rounded,
        threshold,
    )
    return None, best_score_rounded
