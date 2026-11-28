"""
SupportDeskAI - Text Preprocessing Service
------------------------------------------
Handles text normalization, cleaning, and tokenization for classification and RAG retrieval.
Preserves technical identifiers (e.g. error codes, HTTP statuses, HMAC-SHA256, SAML, version numbers).
Native Python implementation (No LangChain).
"""

import re
import unicodedata
from typing import List

# Regular expression to preserve technical alphanumeric tokens, hyphenated words, error codes, and versions
TOKEN_PATTERN = re.compile(r"\b[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*\b")


def clean_text(text: str) -> str:
    """
    Normalizes whitespace, lowercases, handles unicode normalization,
    and strips noise while preserving technical jargon.
    """
    if not text or not isinstance(text, str):
        return ""

    # Normalize unicode characters (NFKD)
    normalized = unicodedata.normalize("NFKD", text)

    # Convert to lowercase
    lowered = normalized.lower()

    # Replace newlines, tabs, and excess spaces with single space
    cleaned = re.sub(r"[\r\n\t]+", " ", lowered)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    return cleaned


def extract_search_tokens(text: str) -> List[str]:
    """
    Extracts tokens suitable for vocabulary matching, preserving
    technical terms like 'sha256', 'v3.2.1', 'http-429', 'sso', etc.
    """
    cleaned = clean_text(text)
    if not cleaned:
        return []

    tokens = TOKEN_PATTERN.findall(cleaned)
    return [t for t in tokens if len(t) > 1 or t.isdigit()]


def prepare_for_tfidf(text: str) -> str:
    """
    Prepares input text for Scikit-learn TF-IDF vectorization.
    Combines cleaning and token normalization.
    """
    cleaned = clean_text(text)
    tokens = extract_search_tokens(cleaned)
    return " ".join(tokens)
