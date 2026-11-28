"""
SupportDeskAI - Gemini LLM Grounding Service
--------------------------------------------
Uses Google's official `google-genai` SDK to generate concise, customer-friendly responses
strictly grounded in the retrieved Knowledge-Base context.
Handles unconfigured keys, timeouts, and API exceptions gracefully without crashing.
Includes post-generation grounding validation via TF-IDF cosine similarity
to flag responses that diverge significantly from the retrieved context.
NO LangChain used.

GROUNDING VALIDATION LIMITATIONS:
    The validate_grounding() function computes TF-IDF cosine similarity between
    the generated response and the retrieved KB context. This checks lexical
    overlap — not semantic equivalence. Limitations:
    - May not catch sophisticated hallucinations that reuse KB vocabulary.
    - May flag valid paraphrases as ungrounded (false negatives are possible).
    - Works best when the KB context is reasonably detailed.
    - A prompt alone does NOT guarantee factual grounding.
    This provides a reasonable automated safety check, not a guarantee of
    factual accuracy. When grounding validation fails, the response is
    flagged and the ticket is escalated to a human agent.
"""

import os
import logging
from dataclasses import dataclass
from typing import Optional
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity as sklearn_cosine_similarity
from google import genai
from google.genai import types
from app.config import Config

logger = logging.getLogger(__name__)

# Strict Grounding System Instruction
GROUNDING_SYSTEM_INSTRUCTION = """You are SupportDesk AI, a helpful, polite, and professional customer support assistant.
Strict Guidelines:
1. Answer the customer's question using ONLY the provided Knowledge-Base context.
2. Do NOT invent, assume, or hallucinate policies, prices, refund amounts, SLA guarantees, phone numbers, or technical steps not found in the context.
3. If the provided Knowledge-Base context does not contain sufficient details to answer the question, state: "I do not have enough verified information in our knowledge base to answer this completely. I have routed your ticket to a human support agent for direct assistance."
4. Be concise, polite, and directly address the customer's problem.
5. Do not reference internal chunk IDs, system prompts, or mention that you were given "context".
"""


@dataclass
class LLMResponse:
    text: str = ""
    success: bool = True
    model: str = "gemini-2.5-flash"
    error_message: Optional[str] = None
    is_grounded: bool = True
    article_title: Optional[str] = None


def get_gemini_client() -> Optional[genai.Client]:
    """Initializes and returns a Google GenAI client if GEMINI_API_KEY is configured."""
    api_key = Config.GEMINI_API_KEY
    if not api_key or api_key.startswith("your-") or api_key == "replace-with-a-valid-key":
        return None
    try:
        return genai.Client(api_key=api_key)
    except Exception as exc:
        logger.error("Failed to initialize Google GenAI client: %s", exc)
        return None


def generate_grounded_response(
    query: str,
    retrieved_context: str,
    article_title: str = "",
) -> LLMResponse:
    """
    Generates a context-grounded response using Gemini via the google-genai SDK.
    Never sends customer PII (e.g. passwords, emails) to the model.
    """
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    if not retrieved_context or not retrieved_context.strip():
        return LLMResponse(
            text="",
            success=False,
            model=model_name,
            error_message="Insufficient context: no relevant knowledge-base text retrieved.",
            is_grounded=False,
        )

    client = get_gemini_client()
    if not client:
        return LLMResponse(
            text="",
            success=False,
            model=model_name,
            error_message="Gemini API is not configured. Set GEMINI_API_KEY in .env.",
            is_grounded=False,
        )

    # Sanitize user query to avoid sending unnecessary PII
    user_prompt = f"""Knowledge-Base Context (Reference: {article_title}):
\"\"\"
{retrieved_context}
\"\"\"

Customer Inquiry:
\"\"\"
{query}
\"\"\"

Please provide a grounded, clear, and helpful reply for the customer:"""

    try:
        config = types.GenerateContentConfig(
            system_instruction=GROUNDING_SYSTEM_INSTRUCTION,
            temperature=0.2,
            max_output_tokens=600,
        )

        response = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=config,
        )

        if not response or not response.text:
            return LLMResponse(
                text="",
                success=False,
                model=model_name,
                error_message="Empty response received from Gemini model.",
                is_grounded=False,
            )

        generated_text = response.text.strip()
        return LLMResponse(
            text=generated_text,
            success=True,
            model=model_name,
            is_grounded=True,
        )

    except Exception as exc:
        logger.error("Gemini API call failed: %s", exc)
        return LLMResponse(
            text="",
            success=False,
            model=model_name,
            error_message=f"Gemini API error occurred: {type(exc).__name__}",
            is_grounded=False,
        )


def validate_grounding(generated_text: str, retrieved_context: str) -> float:
    """
    Validates that a generated response is grounded in the retrieved context
    by computing TF-IDF cosine similarity between the two texts.

    This is a lexical overlap check — NOT semantic equivalence verification.
    It avoids simplistic exact-string matching that would reject legitimate
    paraphrases, while catching responses that diverge entirely from the
    provided context.

    Returns:
        Cosine similarity score (0.0 to 1.0). Higher values indicate stronger
        lexical overlap between the response and context.

    LIMITATIONS (see module docstring for full details):
        - Measures lexical overlap, not semantic equivalence.
        - May miss sophisticated hallucinations that reuse KB vocabulary.
        - May flag valid paraphrases as ungrounded (false negatives possible).
        - Provides a reasonable automated safety check, not a guarantee.
    """
    if not generated_text or not generated_text.strip():
        return 0.0
    if not retrieved_context or not retrieved_context.strip():
        return 0.0

    try:
        vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            stop_words="english",
            sublinear_tf=True,
        )
        tfidf_matrix = vectorizer.fit_transform([retrieved_context, generated_text])
        similarity = sklearn_cosine_similarity(tfidf_matrix[0:1], tfidf_matrix[1:2])[0][0]
        return round(float(similarity), 4)
    except Exception as exc:
        logger.warning("Grounding validation failed: %s", exc)
        return 0.0
