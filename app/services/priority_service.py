"""
SupportDeskAI - Priority & SLA Management Service (Phase 11)
------------------------------------------------------------
Implements deterministic, rule-based priority and sentiment detection in native Python.
Zero external library dependencies (no NLTK, TextBlob, or cloud APIs).

Business & Academic Rules:
1. Support exactly three priorities: Urgent, High, Normal.
2. SLA targets:
   - Urgent: 2 hours
   - High: 8 hours
   - Normal: 24 hours
3. Keyword-based priority detection:
   - Scans subject and description for critical outage, emergency, or major failure terms.
4. Sentiment-based priority detection:
   - Deterministic rule-based polarity scoring [-1.0, 1.0] with negation and intensity handling.
   - Sentiment labels: 'positive', 'neutral', 'negative'.
5. Premium Customer Escalation Rule:
   - If a customer is Premium and the ticket has negative sentiment, assign Urgent priority.
6. Backend Authority:
   - Priority is always determined by backend logic; customer-submitted priority values are never trusted.
"""

import re
import logging
from datetime import datetime, timedelta
from typing import Tuple, Dict, Any, Optional

from app.config import Config

logger = logging.getLogger(__name__)

# ==============================================================================
# 1. Deterministic Sentiment Analysis Lexicons & Patterns
# ==============================================================================

# Words indicating negative sentiment in customer support contexts
NEGATIVE_WORDS = {
    # Severe dissatisfaction / anger
    "angry", "furious", "livid", "outraged", "mad", "disgusted",
    # Frustration / disappointment
    "frustrated", "frustrating", "annoyed", "annoying", "disappointed",
    "disappointing", "upset", "irritated", "dismayed",
    # Quality / performance complaints
    "terrible", "horrible", "awful", "unacceptable", "worst", "atrocious",
    "ridiculous", "pathetic", "useless", "worthless", "waste", "garbage",
    "rubbish", "poor", "bad", "shoddy", "inferior",
    # Failures / defects
    "broken", "broke", "crash", "crashed", "crashes", "crashing",
    "fail", "failed", "failing", "failure", "defect", "defective",
    "glitch", "buggy", "corrupt", "corrupted", "damaged",
    # Business / financial distress
    "scam", "fraud", "fraudulent", "rip-off", "ripoff", "stolen", "cheat",
    "overcharged", "dispute", "chargeback", "cancel", "cancelling", "cancelled",
    "lawyer", "legal", "lawsuit", "sue", "unauthorized", "stuck",
    # Service grievance
    "unhelpful", "unresponsive", "incompetent", "rude", "slow", "horrendous",
}

# Words indicating positive sentiment
POSITIVE_WORDS = {
    "great", "good", "excellent", "wonderful", "fantastic", "amazing",
    "happy", "pleased", "satisfied", "glad", "delighted", "content",
    "thank", "thanks", "thankful", "appreciate", "appreciated",
    "awesome", "perfect", "resolved", "helpful", "prompt", "fast",
    "efficient", "impressive", "love", "loved", "superb", "brilliant",
}

# Negation words that invert the following word's sentiment polarity
NEGATION_WORDS = {
    "not", "no", "never", "none", "neither", "nor", "cannot", "can't",
    "dont", "don't", "didnt", "didn't", "wont", "won't", "hardly",
    "scarcely", "barely", "isnt", "isn't", "arent", "aren't", "wasnt",
    "wasn't", "werent", "weren't", "havent", "haven't", "hasnt", "hasn't",
}

# Intensifier multipliers
INTENSIFIERS = {
    "very": 1.5,
    "extremely": 2.0,
    "completely": 1.8,
    "totally": 1.8,
    "absolutely": 2.0,
    "really": 1.4,
    "so": 1.3,
    "highly": 1.5,
    "deeply": 1.5,
}

# Clean punctuation regex
WORD_TOKEN_PATTERN = re.compile(r"\b[A-Za-z0-9]+(?:[-_'][A-Za-z0-9]+)*\b")


def analyze_sentiment(text: str) -> Tuple[float, str]:
    """
    Computes a deterministic sentiment polarity score and label for the given text.

    Parameters:
        text: Input string (subject and/or description).

    Returns:
        Tuple of (score, label):
            - score: float clamped between -1.0 and 1.0.
            - label: 'negative' (score <= -0.05), 'positive' (score >= 0.05), or 'neutral'.
    """
    if not text or not isinstance(text, str):
        return 0.0, "neutral"

    raw_tokens = WORD_TOKEN_PATTERN.findall(text.lower())
    if not raw_tokens:
        return 0.0, "neutral"

    total_score = 0.0
    matched_sentiment_tokens = 0

    for i, token in enumerate(raw_tokens):
        # Check if preceding token is an intensifier
        multiplier = 1.0
        if i > 0 and raw_tokens[i - 1] in INTENSIFIERS:
            multiplier = INTENSIFIERS[raw_tokens[i - 1]]

        # Check for negation within previous 3 words
        negated = False
        start_idx = max(0, i - 3)
        for prev_token in raw_tokens[start_idx:i]:
            if prev_token in NEGATION_WORDS:
                negated = True
                break

        if token in NEGATIVE_WORDS:
            val = -1.0 * multiplier
            if negated:
                # Negated negative becomes slightly positive (e.g., "not broken" -> +0.5)
                val = 0.5
            total_score += val
            matched_sentiment_tokens += 1

        elif token in POSITIVE_WORDS:
            val = 1.0 * multiplier
            if negated:
                # Negated positive becomes negative (e.g., "not good" -> -1.0)
                val = -1.0 * multiplier
            total_score += val
            matched_sentiment_tokens += 1

    if matched_sentiment_tokens == 0:
        return 0.0, "neutral"

    # Normalize by total matched sentiment words and clamp to [-1.0, 1.0]
    normalized_score = total_score / (matched_sentiment_tokens + 1.0)
    clamped_score = max(-1.0, min(1.0, round(normalized_score, 4)))

    if clamped_score <= -0.05:
        label = "negative"
    elif clamped_score >= 0.05:
        label = "positive"
    else:
        label = "neutral"

    return clamped_score, label


# ==============================================================================
# 2. Keyword-Based Priority Detection
# ==============================================================================

# Regex patterns matching urgent crisis, system-wide downtime, or security incidents
URGENT_KEYWORD_PATTERNS = [
    re.compile(r"\b(urgent|emergency|critical|asap|immediately)\b", re.IGNORECASE),
    re.compile(r"\b(system|server|site|service|production|api)\s+(down|outage|offline|crashed)\b", re.IGNORECASE),
    re.compile(r"\b(outage|downtime|data\s+loss|security\s+breach|fatal\s+error)\b", re.IGNORECASE),
    re.compile(r"\b(completely\s+broken|cannot\s+operate|business\s+halted)\b", re.IGNORECASE),
]

# Regex patterns matching high-severity issues (blocking, payment failure, account lock)
HIGH_KEYWORD_PATTERNS = [
    re.compile(r"\b(high\s+priority|important|major\s+bug|major\s+issue|severity\s*1)\b", re.IGNORECASE),
    re.compile(r"\b(cannot\s+access|can't\s+access|unable\s+to\s+access|unable\s+to\s+login|cannot\s+login|can't\s+login|locked\s+out)\b", re.IGNORECASE),
    re.compile(r"\b(charged\s+twice|double\s+charged|billing\s+dispute|unauthorized\s+charge|payment\s+failed)\b", re.IGNORECASE),
    re.compile(r"\b(failing\s+repeatedly|500\s+internal|error\s+500|500\s+error|data\s+corrupted|serious\s+issue)\b", re.IGNORECASE),
    re.compile(r"\b(escalate|escalation|deadline|time\s+sensitive)\b", re.IGNORECASE),
]


def detect_priority_by_keywords(text: str) -> str:
    """
    Evaluates text against deterministic regex patterns to detect keyword-based priority.

    Returns:
        'Urgent', 'High', or 'Normal'.
    """
    if not text:
        return "Normal"

    # Check Urgent patterns first
    for pattern in URGENT_KEYWORD_PATTERNS:
        if pattern.search(text):
            return "Urgent"

    # Check High patterns next
    for pattern in HIGH_KEYWORD_PATTERNS:
        if pattern.search(text):
            return "High"

    return "Normal"


# ==============================================================================
# 3. Comprehensive Priority Resolution (Keyword + Sentiment + Tier)
# ==============================================================================

def determine_ticket_priority(
    subject: str,
    description: str,
    is_premium: bool = False,
) -> Tuple[str, float, str, str]:
    """
    Determines the authoritative priority for a ticket using backend logic.
    Never relies on customer-submitted priority values.

    Rules:
    1. Keyword detection scans subject & description for Urgent and High patterns.
    2. Sentiment analysis evaluates polarity [-1.0, 1.0].
    3. RULE 5: If customer is Premium AND sentiment is 'negative', assign Urgent priority.
    4. Urgent keywords -> 'Urgent'.
    5. High keywords OR negative sentiment (for Normal customer) -> 'High'.
    6. Default / Neutral / Positive -> 'Normal'.

    Parameters:
        subject: Ticket subject line.
        description: Ticket body text.
        is_premium: True if the customer belongs to the Premium tier.

    Returns:
        Tuple of (priority, sentiment_score, sentiment_label, reason):
            - priority: 'Urgent', 'High', or 'Normal'.
            - sentiment_score: float in [-1.0, 1.0].
            - sentiment_label: 'positive', 'neutral', or 'negative'.
            - reason: Diagnostic description of why this priority was assigned.
    """
    combined_text = f"{subject or ''} {description or ''}".strip()

    # 1. Sentiment Analysis
    sentiment_score, sentiment_label = analyze_sentiment(combined_text)

    # 2. Keyword Detection
    keyword_priority = detect_priority_by_keywords(combined_text)

    # 3. Rule 5: Premium Customer + Negative Sentiment = Urgent
    if is_premium and sentiment_label == "negative":
        logger.info(
            "Priority assigned: Urgent (Rule 5: Premium customer with negative sentiment, score=%.4f)",
            sentiment_score,
        )
        return "Urgent", sentiment_score, sentiment_label, "premium_negative_sentiment"

    # 4. Keyword matches
    if keyword_priority == "Urgent":
        logger.info("Priority assigned: Urgent (Keyword match)")
        return "Urgent", sentiment_score, sentiment_label, "urgent_keywords"

    if keyword_priority == "High":
        logger.info("Priority assigned: High (Keyword match)")
        return "High", sentiment_score, sentiment_label, "high_keywords"

    # 5. Negative sentiment elevation for Normal customers
    if sentiment_label == "negative":
        logger.info(
            "Priority assigned: High (Normal customer with negative sentiment, score=%.4f)",
            sentiment_score,
        )
        return "High", sentiment_score, sentiment_label, "negative_sentiment_elevation"

    # 6. Default
    logger.info("Priority assigned: Normal (Default baseline)")
    return "Normal", sentiment_score, sentiment_label, "default_normal"


# ==============================================================================
# 4. SLA Calculation Engine
# ==============================================================================

def calculate_sla_deadline(priority: str, start_time: Optional[datetime] = None) -> datetime:
    """
    Calculates the exact SLA resolution deadline according to Phase 11 targets:
    - Urgent: 2 hours
    - High: 8 hours
    - Normal: 24 hours

    Parameters:
        priority: One of 'Urgent', 'High', 'Normal'.
        start_time: SLA start time (defaults to datetime.utcnow()).

    Returns:
        datetime representing the SLA deadline.
    """
    if start_time is None:
        start_time = datetime.utcnow()

    # Normalize priority
    prio_normalized = normalize_priority_string(priority)
    hours = Config.SLA_HOURS_BY_PRIORITY.get(prio_normalized, 24)
    return start_time + timedelta(hours=hours)


def normalize_priority_string(priority: Optional[str]) -> str:
    """
    Normalizes any priority string into one of the three supported values:
    'Urgent', 'High', or 'Normal'.
    Safely maps legacy 'Medium' and 'Low' values to 'Normal'.
    """
    if not priority or not isinstance(priority, str):
        return "Normal"

    prio_clean = priority.strip().capitalize()
    if prio_clean == "Urgent":
        return "Urgent"
    if prio_clean == "High":
        return "High"
    if prio_clean in ("Normal", "Medium", "Low"):
        return "Normal"

    return "Normal"
