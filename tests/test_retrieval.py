"""
SupportDeskAI - Automated Tests: Custom RAG Retrieval Service
-------------------------------------------------------------
Tests 9 to 17:
9. KB article retrieval.
10. KB chunk retrieval.
11. TF-IDF vectorization.
12. Cosine similarity calculation.
13. Correct ranking of relevant chunks.
14. Low-similarity query rejection.
15. Empty knowledge-base handling.
16. Cache reuse.
17. Cache invalidation after KB changes.
"""

import unittest
import numpy as np
from app import create_app
from app.extensions import db
from app.models.knowledge_base import KBArticle, KBChunk
from app.services.retrieval_service import (
    retrieve_relevant_chunks,
    KnowledgeBaseRetriever,
    compute_cosine_similarity,
)
from app.services.kb_ingestion_service import ingest_seed_articles, chunk_article_text


class TestRetrieval(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

        with self.app.app_context():
            db.create_all()
            # Ingest initial test articles
            ingest_seed_articles()
            # Reset retriever singleton state
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_09_kb_article_retrieval(self):
        with self.app.app_context():
            result = retrieve_relevant_chunks("app crash after version update clear cache", top_k=3)
            self.assertEqual(result.retrieval_status, "success")
            self.assertIsNotNone(result.top_chunk)
            self.assertEqual(result.article_id, "KB-101")
            self.assertIn("Crash", result.article_title)

    def test_10_kb_chunk_retrieval(self):
        with self.app.app_context():
            result = retrieve_relevant_chunks("compute HMAC-SHA256 digest raw payload bytes verification", top_k=3)
            self.assertEqual(result.retrieval_status, "success")
            self.assertEqual(result.article_id, "KB-102")
            self.assertIn("HMAC-SHA256", result.chunk_text)

    def test_11_tfidf_vectorization(self):
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.retrieve("test query")
            self.assertIsNotNone(retriever.vectorizer)
            self.assertIsNotNone(retriever.chunk_matrix)
            # Matrix rows must equal number of chunks in database
            total_chunks = KBChunk.query.count()
            self.assertEqual(retriever.chunk_matrix.shape[0], total_chunks)

    def test_12_cosine_similarity_calculation(self):
        with self.app.app_context():
            result = retrieve_relevant_chunks("Troubleshooting SAML SSO redirect loop Assertion Consumer Service ACS", top_k=1)
            self.assertGreater(result.similarity_score, 0.35)
            self.assertLessEqual(result.similarity_score, 1.0)

    def test_13_correct_ranking_of_relevant_chunks(self):
        with self.app.app_context():
            result = retrieve_relevant_chunks("enterprise invoice split between two regional cost centers with GST", top_k=3)
            self.assertTrue(len(result.retrieved_chunks) >= 2)
            # Verify descending order of similarity score
            scores = [c.similarity_score for c in result.retrieved_chunks]
            self.assertEqual(scores, sorted(scores, reverse=True))
            self.assertEqual(result.article_id, "KB-203")

    def test_14_low_similarity_query_rejection(self):
        with self.app.app_context():
            # Query about completely unrelated topic (e.g. quantum mechanics)
            result = retrieve_relevant_chunks("quantum entanglement gravitational relativity astrophysics")
            # Should produce similarity score below RAG threshold (0.35)
            self.assertLess(result.similarity_score, 0.35)

    def test_15_empty_knowledge_base_handling(self):
        with self.app.app_context():
            # Drop all chunks and articles to test empty KB behavior
            KBChunk.query.delete()
            KBArticle.query.delete()
            db.session.commit()

            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.chunk_matrix = None
            retriever.current_fingerprint = ""

            result = retrieve_relevant_chunks("any support question")
            self.assertEqual(result.retrieval_status, "empty_kb")
            self.assertEqual(result.similarity_score, 0.0)
            self.assertIsNone(result.top_chunk)

    def test_16_cache_reuse(self):
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            # First call populates index
            retriever.retrieve("billing cycle invoices")
            fingerprint1 = retriever.current_fingerprint
            matrix1 = retriever.chunk_matrix

            # Second call should reuse cached matrix without rebuilding
            retriever.retrieve("another invoice question")
            fingerprint2 = retriever.current_fingerprint
            matrix2 = retriever.chunk_matrix

            self.assertEqual(fingerprint1, fingerprint2)
            self.assertIs(matrix1, matrix2)

    def test_17_cache_invalidation_after_kb_changes(self):
        with self.app.app_context():
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.retrieve("app crash")
            old_fingerprint = retriever.current_fingerprint

            # Add a new article to trigger invalidation
            new_art = KBArticle(article_id="KB-999", title="New Article", category="General", content="New content.")
            db.session.add(new_art)
            db.session.flush()
            new_chk = KBChunk(article_id=new_art.id, chunk_text="New content chunk.", chunk_index=0)
            db.session.add(new_chk)
            db.session.commit()

            # Next query should detect changed database fingerprint and rebuild
            retriever.retrieve("app crash")
            new_fingerprint = retriever.current_fingerprint

            self.assertNotEqual(old_fingerprint, new_fingerprint)

    def test_18_chunking_requirements(self):
        """Verify 60 words per chunk, 15 words overlap, 45 words advance, and short sections."""
        # Empty and whitespace content
        self.assertEqual(chunk_article_text(""), [])
        self.assertEqual(chunk_article_text("   \n\n  "), [])

        # Short section (<= 60 words) not split unnecessarily
        short_text = "This is a brief support note describing basic configuration steps."
        short_chunks = chunk_article_text(short_text)
        self.assertEqual(len(short_chunks), 1)
        self.assertEqual(short_chunks[0][1], short_text)

        # 150-word text exactly matching assignment example
        # Chunk 1: words 1-60
        # Chunk 2: words 46-105 (starts at word 46, so 15 words overlap with Chunk 1)
        # Chunk 3: words 91-150 (starts at word 91, so 15 words overlap with Chunk 2)
        words = [f"word{i}" for i in range(1, 151)]
        long_content = " ".join(words)
        chunks = chunk_article_text(long_content)

        self.assertEqual(len(chunks), 3)

        c1_words = chunks[0][1].split()
        c2_words = chunks[1][1].split()
        c3_words = chunks[2][1].split()

        self.assertEqual(len(c1_words), 60)
        self.assertEqual(len(c2_words), 60)
        self.assertEqual(len(c3_words), 60)

        # Check word bounds
        self.assertEqual(c1_words[0], "word1")
        self.assertEqual(c1_words[-1], "word60")

        self.assertEqual(c2_words[0], "word46")
        self.assertEqual(c2_words[-1], "word105")

        self.assertEqual(c3_words[0], "word91")
        self.assertEqual(c3_words[-1], "word150")

        # Check overlap
        c1_set = set(c1_words)
        c2_set = set(c2_words)
        c3_set = set(c3_words)
        self.assertEqual(len(c1_set.intersection(c2_set)), 15)
        self.assertEqual(len(c2_set.intersection(c3_set)), 15)

    def test_19_numpy_cosine_similarity(self):
        """Verify native NumPy cosine similarity: dot product, L2 norms, zero vectors, bounds."""
        # Test identical vectors -> 1.0
        vec = np.array([1.0, 2.0, 3.0, 4.0])
        sim = compute_cosine_similarity(vec, vec)
        self.assertAlmostEqual(float(sim[0]), 1.0, places=5)

        # Test orthogonal vectors -> 0.0
        v1 = np.array([1.0, 0.0])
        v2 = np.array([0.0, 1.0])
        sim_ortho = compute_cosine_similarity(v1, v2)
        self.assertAlmostEqual(float(sim_ortho[0]), 0.0, places=5)

        # Test zero query vector -> returns 0.0 without ZeroDivisionError
        zero_q = np.zeros(4)
        matrix = np.array([[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]])
        sim_zero_q = compute_cosine_similarity(zero_q, matrix)
        self.assertEqual(len(sim_zero_q), 2)
        self.assertEqual(list(sim_zero_q), [0.0, 0.0])

        # Test matrix row with zero vector -> returns 0.0 without ZeroDivisionError
        q = np.array([1.0, 1.0, 1.0, 1.0])
        mat_with_zero = np.array([[0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 1.0, 1.0]])
        sim_mat_zero = compute_cosine_similarity(q, mat_with_zero)
        self.assertEqual(sim_mat_zero[0], 0.0)
        self.assertAlmostEqual(float(sim_mat_zero[1]), 1.0, places=5)

    def test_20_15_seed_articles_and_kb_305_retrieval(self):
        """Verify all 15 articles are ingested, and KB-305 is retrieved accurately."""
        with self.app.app_context():
            articles = KBArticle.query.all()
            self.assertEqual(len(articles), 15)
            self.assertTrue(any(a.article_id == "KB-305" for a in articles))

            # Retrieve KB-305
            result = retrieve_relevant_chunks("forgotten password account lockout password reset link")
            self.assertEqual(result.retrieval_status, "success")
            self.assertEqual(result.article_id, "KB-305")
            self.assertGreater(result.similarity_score, 0.35)


if __name__ == "__main__":
    unittest.main()
