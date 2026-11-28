"""
SupportDeskAI - Services Package
--------------------------------
Exports core business logic, Custom RAG, AI classifier, LLM grounding, and database ingestion services.
"""

from app.services.kb_ingestion_service import ingest_seed_articles
from app.services.admin_init_service import init_first_admin
from app.services.text_preprocessing_service import clean_text, prepare_for_tfidf
from app.services.classifier_service import classify_ticket
from app.services.retrieval_service import retrieve_relevant_chunks
from app.services.llm_service import generate_grounded_response
from app.services.ai_pipeline_service import process_ticket_ai_pipeline

__all__ = [
    "ingest_seed_articles",
    "init_first_admin",
    "clean_text",
    "prepare_for_tfidf",
    "classify_ticket",
    "retrieve_relevant_chunks",
    "generate_grounded_response",
    "process_ticket_ai_pipeline",
]
