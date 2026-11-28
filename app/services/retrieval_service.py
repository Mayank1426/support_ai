"""
SupportDeskAI - Custom RAG Retrieval Service
--------------------------------------------
Native Python & Scikit-learn Custom RAG retrieval engine.
Vectorizes SQLite Knowledge-Base chunks with TF-IDF, computes cosine similarity,
and ranks relevant chunks with fingerprint-based in-memory caching.
NO LangChain or external vector databases used.
"""

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from app.extensions import db
from app.models.knowledge_base import KBArticle, KBChunk
from app.services.text_preprocessing_service import prepare_for_tfidf

logger = logging.getLogger(__name__)


def compute_cosine_similarity(query_vector, matrix) -> np.ndarray:
    """
    Computes cosine similarity between a query vector and a matrix of chunk vectors using NumPy.
    Uses vector dot product and L2 vector norms. Handles zero vectors safely without division by zero.

    Formula:
        cos(q, v) = (q . v) / (||q||_2 * ||v||_2)

    Parameters:
        query_vector: 1D or 2D array-like or sparse matrix representing the query vector.
        matrix: 2D array-like or sparse matrix representing chunk vectors.

    Returns:
        1D NumPy ndarray of cosine similarity scores bounded in [0.0, 1.0].
    """
    if hasattr(query_vector, "toarray"):
        q = query_vector.toarray().flatten()
    else:
        q = np.asarray(query_vector, dtype=float).flatten()

    if hasattr(matrix, "toarray"):
        M = matrix.toarray()
    else:
        M = np.asarray(matrix, dtype=float)

    if M.ndim == 1:
        M = M.reshape(1, -1)

    # Compute dot products using NumPy
    dot_products = np.dot(M, q)

    # Compute L2 norms using NumPy
    q_norm = float(np.linalg.norm(q))
    if q_norm == 0.0:
        return np.zeros(M.shape[0], dtype=float)

    m_norms = np.linalg.norm(M, axis=1)
    denominators = q_norm * m_norms

    # Safe division avoiding zero-division errors
    scores = np.zeros_like(dot_products, dtype=float)
    valid_mask = denominators > 0.0
    scores[valid_mask] = dot_products[valid_mask] / denominators[valid_mask]
    return np.clip(scores, 0.0, 1.0)


@dataclass
class RetrievedChunk:
    chunk_id: int
    article_id: str
    article_title: str
    article_category: str
    section_title: str
    chunk_text: str
    chunk_index: int
    similarity_score: float


@dataclass
class RetrievalResult:
    query: str
    top_chunk: Optional[RetrievedChunk] = None
    similarity_score: float = 0.0
    retrieved_chunks: List[RetrievedChunk] = field(default_factory=list)
    retrieval_status: str = "empty_kb"  # "success", "no_matches", "empty_kb"

    @property
    def article_id(self) -> str:
        return self.top_chunk.article_id if self.top_chunk else ""

    @property
    def article_title(self) -> str:
        return self.top_chunk.article_title if self.top_chunk else ""

    @property
    def article_category(self) -> str:
        return self.top_chunk.article_category if self.top_chunk else ""

    @property
    def chunk_text(self) -> str:
        return self.top_chunk.chunk_text if self.top_chunk else ""

    @property
    def chunk_index(self) -> int:
        return self.top_chunk.chunk_index if self.top_chunk else 0


class KnowledgeBaseRetriever:
    """Singleton Custom RAG Retriever with fingerprint-based in-memory index caching."""

    _instance = None

    def __init__(self):
        self.vectorizer: Optional[TfidfVectorizer] = None
        self.chunk_matrix: Optional[np.ndarray] = None
        self.chunks_meta: List[Dict] = []
        self.current_fingerprint: str = ""

    @classmethod
    def get_instance(cls) -> "KnowledgeBaseRetriever":
        if cls._instance is None:
            cls._instance = KnowledgeBaseRetriever()
        return cls._instance

    def _compute_database_fingerprint(self) -> str:
        """
        Calculates a content-aware fingerprint hash of the Knowledge Base state.

        Detects ALL mutations including:
        - New or deleted articles and chunks (via counts and max ID).
        - Updated article titles or content (via MAX(updated_at) on kb_articles).
        - Updated chunk text or metadata (via MAX(updated_at) on kb_chunks).
        - Article activation/deactivation (reflected in count changes).

        This ensures the TF-IDF index is rebuilt whenever any KB content
        changes, even if the total number of records and max IDs stay the same.
        """
        article_count = KBArticle.query.filter_by(is_active=True).count() if hasattr(KBArticle, "is_active") else KBArticle.query.count()
        chunk_count = KBChunk.query.count()
        max_chunk_id = db.session.query(db.func.max(KBChunk.id)).scalar() or 0

        # Include latest update timestamps to detect content edits
        max_article_updated = db.session.query(
            db.func.max(KBArticle.updated_at)
        ).scalar()
        max_chunk_updated = db.session.query(
            db.func.max(KBChunk.updated_at)
        ).scalar()

        # Convert timestamps to ISO strings for deterministic hashing
        art_ts = max_article_updated.isoformat() if max_article_updated else "none"
        chk_ts = max_chunk_updated.isoformat() if max_chunk_updated else "none"

        raw_sig = (
            f"art:{article_count}|chk:{chunk_count}|max:{max_chunk_id}"
            f"|art_upd:{art_ts}|chk_upd:{chk_ts}"
        )
        return hashlib.md5(raw_sig.encode("utf-8")).hexdigest()

    def invalidate_cache(self):
        """Forces immediate TF-IDF index invalidation and rebuild on next retrieval."""
        self.chunk_matrix = None
        self.current_fingerprint = ""

    def _refresh_index_if_needed(self):
        """
        Rebuilds TF-IDF matrix if database state changed or index is not yet built.
        """
        latest_fingerprint = self._compute_database_fingerprint()

        # If fingerprint matches and index exists, reuse cache
        if self.current_fingerprint == latest_fingerprint and self.chunk_matrix is not None:
            return

        logger.info("KB database modification detected or index cold. Rebuilding TF-IDF index...")

        # Fetch all chunks joined with article metadata (active articles only)
        query = db.session.query(KBChunk, KBArticle).join(KBArticle, KBChunk.article_id == KBArticle.id)
        if hasattr(KBArticle, "is_active"):
            query = query.filter(KBArticle.is_active.is_(True))
        records = query.order_by(KBChunk.id.asc()).all()

        if not records:
            self.vectorizer = None
            self.chunk_matrix = None
            self.chunks_meta = []
            self.current_fingerprint = latest_fingerprint
            logger.warning("Knowledge Base is empty; TF-IDF index cleared.")
            return

        corpus = []
        self.chunks_meta = []

        for chunk, article in records:
            # Prepare rich text for retrieval: include article title, category, and chunk body
            composite_text = f"{article.title} {article.category} {chunk.section_title or ''} {chunk.chunk_text}"
            cleaned = prepare_for_tfidf(composite_text)
            corpus.append(cleaned)
            self.chunks_meta.append({
                "chunk_id": chunk.id,
                "article_id": article.article_id,
                "article_title": article.title,
                "article_category": article.category,
                "section_title": chunk.section_title or "",
                "chunk_text": chunk.chunk_text,
                "chunk_index": chunk.chunk_index,
            })

        self.vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            stop_words="english",
            sublinear_tf=True,
            min_df=1,
        )
        self.chunk_matrix = self.vectorizer.fit_transform(corpus)
        self.current_fingerprint = latest_fingerprint
        logger.info("TF-IDF Index successfully built with %d chunks (matrix shape %s).", len(corpus), self.chunk_matrix.shape)

    def retrieve(self, query: str, top_k: int = 3) -> RetrievalResult:
        """
        Executes Custom RAG retrieval for incoming query text.
        Returns top ranked matching chunks with similarity scores.
        """
        cleaned_query = prepare_for_tfidf(query)
        if not cleaned_query:
            return RetrievalResult(query=query, retrieval_status="no_matches")

        self._refresh_index_if_needed()

        if self.vectorizer is None or self.chunk_matrix is None or len(self.chunks_meta) == 0:
            return RetrievalResult(query=query, retrieval_status="empty_kb")

        # Vectorize incoming query
        query_vec = self.vectorizer.transform([cleaned_query])

        # Compute Cosine Similarity using native NumPy implementation
        cosine_scores = compute_cosine_similarity(query_vec, self.chunk_matrix)

        # Rank indices by descending similarity
        ranked_indices = np.argsort(cosine_scores)[::-1]

        retrieved_list: List[RetrievedChunk] = []
        for idx in ranked_indices[:top_k]:
            score = float(cosine_scores[idx])
            # Only include chunks with positive similarity
            if score > 0.0:
                meta = self.chunks_meta[idx]
                retrieved_list.append(RetrievedChunk(
                    chunk_id=meta["chunk_id"],
                    article_id=meta["article_id"],
                    article_title=meta["article_title"],
                    article_category=meta["article_category"],
                    section_title=meta["section_title"],
                    chunk_text=meta["chunk_text"],
                    chunk_index=meta["chunk_index"],
                    similarity_score=round(score, 4),
                ))

        if not retrieved_list:
            return RetrievalResult(
                query=query,
                similarity_score=0.0,
                retrieved_chunks=[],
                retrieval_status="no_matches",
            )

        top_match = retrieved_list[0]
        return RetrievalResult(
   
            query=query,
            top_chunk=top_match,
            similarity_score=top_match.similarity_score,
            retrieved_chunks=retrieved_list,
            retrieval_status="success",
        )



def retrieve_relevant_chunks(query: str, top_k: int = 3) -> RetrievalResult:
    """
    Public interface for Custom RAG retrieval.
    """
    retriever = KnowledgeBaseRetriever.get_instance()
    return retriever.retrieve(query, top_k=top_k)
