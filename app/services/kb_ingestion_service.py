"""
SupportDeskAI - Knowledge Base Ingestion Service
------------------------------------------------
Native Python knowledge base ingestion & text chunker.
Loads seed articles, splits them into semantic chunks, and persists to SQLite.
NO LangChain used.
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple
from app.extensions import db
from app.models.knowledge_base import KBArticle, KBChunk

logger = logging.getLogger(__name__)

DEFAULT_SEED_FILE = Path(__file__).resolve().parent.parent.parent / "knowledge_base" / "seed_articles.json"


def chunk_article_text(
    content: str,
    chunk_size_words: int = 60,
    overlap_words: int = 15,
    step_words: int = 45,
    max_chunk_chars: int = 600,
    min_split_words: int = 80,
) -> List[Tuple[str, str]]:
    """
    Splits article content into clean, semantic chunks according to assignment requirements:
    - Approximately 60 words per chunk.
    - Exactly 15 words of overlap between consecutive full-size chunks.
    - Advance by 45 words per chunk (step_words = chunk_size_words - overlap_words = 45).
    - Preserves section titles and handles short sections without unnecessary splitting.
    - Handles empty or whitespace content safely.

    Example:
    - Chunk 1: words 1–60 (indices 0..60)
    - Chunk 2: words 46–105 (indices 45..105)
    - Chunk 3: words 91–150 (indices 90..150)

    Returns a list of (section_title, chunk_text) tuples.
    """
    if not content or not content.strip():
        return []

    sections = [s.strip() for s in content.split("\n\n") if s.strip()]
    if not sections:
        return []

    chunks: List[Tuple[str, str]] = []

    for idx, sec in enumerate(sections):
        lines = sec.split("\n")
        first_line = lines[0].strip()
        section_title = (
            first_line[:100]
            if len(first_line) < 100 and not first_line.endswith(".")
            else f"Section {idx + 1}"
        )

        words = sec.split()
        total_words = len(words)
        if total_words == 0:
            continue

        # Handle short sections (approximately 60 words) without unnecessary splitting
        if total_words <= min_split_words:
            chunks.append((section_title, sec))
            continue

        # Slide window across words: 60 words per chunk, advancing by 45 words
        start = 0
        sub_idx = 1
        while start < total_words:
            end = min(start + chunk_size_words, total_words)
            chunk_slice = words[start:end]
            chunk_text = " ".join(chunk_slice)
            sub_title = f"{section_title} (part {sub_idx})"
            chunks.append((sub_title, chunk_text))
            sub_idx += 1

            if end >= total_words:
                break
            start += step_words

    return chunks


def ingest_seed_articles(seed_file_path: Path = DEFAULT_SEED_FILE) -> Dict[str, int]:
    """
    Idempotent and complete ingestion of knowledge base seed articles.

    Guarantees:
    - Existing articles are preserved (updating title, category, content if changed).
    - Missing articles (such as KB-305) are inserted.
    - Existing chunks are replaced with newly generated chunks using the updated chunker.
    - All 15 seed articles are processed without duplicates.
    - Unrelated database records (users, tickets, messages, audit logs) remain untouched.
    - Executes in a transactional block with automatic rollback on error.
    - Re-synchronizes KnowledgeBaseRetriever cache after completion.
    """
    if not seed_file_path.exists():
        logger.error("Seed file not found at %s", seed_file_path)
        return {
            "articles_added": 0,
            "articles_updated": 0,
            "chunks_added": 0,
            "articles_skipped": 0,
            "total_articles": 0,
        }

    with open(seed_file_path, "r", encoding="utf-8") as f:
        articles_data = json.load(f)

    articles_added = 0
    articles_updated = 0
    chunks_added = 0

    try:
        for item in articles_data:
            art_id = item.get("article_id")
            title = item.get("title")
            category = item.get("category")
            content = item.get("content")

            if not art_id or not title or not content:
                continue

            # Check if article already exists
            existing = KBArticle.query.filter_by(article_id=art_id).first()
            if existing:
                # Preserve existing article entity, update fields
                existing.title = title
                existing.category = category
                existing.content = content
                if hasattr(existing, "is_active") and existing.is_active is None:
                    existing.is_active = True
                article = existing
                articles_updated += 1

                # Replace existing chunks for this article
                KBChunk.query.filter_by(article_id=article.id).delete()
            else:
                article = KBArticle(
                    article_id=art_id,
                    title=title,
                    category=category,
                    content=content,
                    is_active=True,
                )
                db.session.add(article)
                db.session.flush()  # Obtain article.id for chunk foreign keys
                articles_added += 1

            # Generate chunks with the 60-word / 15-word overlap chunker
            chunks = chunk_article_text(content)
            for idx, (section_title, chunk_text) in enumerate(chunks):
                kb_chunk = KBChunk(
                    article_id=article.id,
                    section_title=section_title,
                    chunk_text=chunk_text,
                    chunk_index=idx,
                )
                db.session.add(kb_chunk)
                chunks_added += 1

        db.session.commit()

        # Invalidate retrieval cache so newly generated chunks are immediately indexed
        try:
            from app.services.retrieval_service import KnowledgeBaseRetriever
            KnowledgeBaseRetriever.get_instance().invalidate_cache()
        except Exception as cache_exc:
            logger.warning("Retriever cache invalidation notice: %s", cache_exc)

        logger.info(
            "KB Ingestion complete: %d added, %d updated, %d chunks created.",
            articles_added,
            articles_updated,
            chunks_added,
        )
        return {
            "articles_added": articles_added,
            "articles_updated": articles_updated,
            "chunks_added": chunks_added,
            "articles_skipped": 0,
            "total_articles": len(articles_data),
        }
    except Exception as exc:
        db.session.rollback()
        logger.error("Failed to ingest seed articles; transaction rolled back: %s", exc)
        raise exc
