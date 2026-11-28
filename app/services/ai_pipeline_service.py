"""
SupportDeskAI - AI Pipeline Orchestration Service
-------------------------------------------------
Coordinates ticket classification, Custom RAG retrieval, threshold gating,
Gemini grounded response generation, and customer-tier decision routing.
Strictly separates AI suggestions from customer-visible messages.
Ensures Premium customers NEVER receive unapproved automated responses.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from app.config import Config
from app.extensions import db
from app.models.message import TicketMessage
from app.models.ticket import Ticket
from app.services.classifier_service import classify_ticket
from app.services.llm_service import generate_grounded_response, validate_grounding
from app.services.retrieval_service import retrieve_relevant_chunks

logger = logging.getLogger(__name__)


@dataclass
class AIPipelineResult:
    ticket_id: int
    ticket_number: str
    category: str
    classification_confidence: float
    retrieval_similarity: float
    retrieved_article_id: Optional[str]
    retrieved_article_title: Optional[str]
    retrieved_chunk: Optional[str]
    generated_response: Optional[str]
    decision: str  # auto_answer, pending_approval, human_escalation, generation_failed
    escalation_reason: Optional[str] = None
    ai_status: str = "completed"


def process_ticket_ai_pipeline(ticket: Ticket) -> AIPipelineResult:
    """
    Executes the complete AI processing workflow for a given ticket:
    1. Classifies issue & calculates confidence.
    2. Retrieves top KB chunk via Custom RAG & calculates cosine similarity.
    3. Calculates SLA deadline based on priority.
    4. Evaluates thresholds (0.70 confidence, 0.35 similarity).
    5. Generates grounded response using Gemini (if similarity >= 0.35).
    6. Enforces Normal vs. Premium customer tier business rules.
    7. Commits updates safely to the database.
    """
    # 1. Classification & Confidence Scoring
    pred_cat, conf_score = classify_ticket(ticket.subject, ticket.description)
    ticket.classification_confidence = conf_score
    if not ticket.category or ticket.category == "General":
        ticket.category = pred_cat

    # 2. Custom RAG Retrieval & Similarity Scoring
    query_text = f"{ticket.subject} {ticket.description}".strip()
    retrieval = retrieve_relevant_chunks(query_text, top_k=3)
    ticket.rag_similarity_score = retrieval.similarity_score

    if retrieval.top_chunk:
        ticket.kb_article_id = retrieval.article_id
        ticket.kb_article_title = retrieval.article_title
        ticket.kb_chunk = retrieval.chunk_text

    # 3. SLA Deadline Assignment
    if not ticket.sla_deadline:
        sla_hours = Config.SLA_HOURS_BY_PRIORITY.get(ticket.priority, 24)
        ticket.sla_deadline = datetime.utcnow() + timedelta(hours=sla_hours)

    # 4. Threshold Conditions Evaluation
    conf_threshold = Config.CLASSIFIER_CONFIDENCE_THRESHOLD  # 0.70
    sim_threshold = Config.RAG_SIMILARITY_THRESHOLD          # 0.35

    confidence_met = bool(conf_score >= conf_threshold)
    similarity_met = bool(retrieval.similarity_score >= sim_threshold)

    # 5. Grounded Generation (Only when similarity meets threshold)
    llm_resp = None
    if similarity_met and retrieval.top_chunk:
        llm_resp = generate_grounded_response(
            query=ticket.description,
            retrieved_context=retrieval.chunk_text,
            article_title=retrieval.article_title,
        )

    # 6. Customer-Tier Business Logic & Decision Routing
    is_premium = bool(ticket.customer and ticket.customer.is_premium)

    decision = "human_escalation"
    escalation_reason = None
    generated_text = llm_resp.text if (llm_resp and llm_resp.success) else None

    # 6a. Post-generation Grounding Validation
    # Verify that the generated response has sufficient lexical overlap with
    # the retrieved KB context. This catches responses that diverge entirely
    # from the provided context. See llm_service.validate_grounding() for
    # methodology and documented limitations.
    grounding_threshold = Config.GROUNDING_VALIDATION_THRESHOLD  # 0.15
    if generated_text and retrieval.top_chunk:
        grounding_score = validate_grounding(generated_text, retrieval.chunk_text)
        if grounding_score < grounding_threshold:
            logger.warning(
                "Grounding validation failed for ticket %s: score=%.4f < threshold=%.2f. "
                "Escalating to human agent.",
                ticket.ticket_number, grounding_score, grounding_threshold,
            )
            generated_text = None  # Discard ungrounded response
            if llm_resp:
                llm_resp.is_grounded = False

    if ticket.is_duplicate:
        # Phase 10: Do not generate a separate customer-facing automated answer
        # for a duplicate until the workflow is explicitly handled.
        decision = "duplicate_linked"
        parent_num = ticket.duplicate_of.ticket_number if ticket.duplicate_of else "parent"
        escalation_reason = f"duplicate_of_{parent_num}"
        ticket.status = Ticket.STATUS_OPEN
        ticket.ai_suggested_response = None
        ticket.approval_status = None
    elif is_premium:
        # PREMIUM CUSTOMER: AI responses NEVER sent directly. Always placed in Approval Queue.
        if generated_text:
            decision = "pending_approval"
            ticket.ai_suggested_response = generated_text
            ticket.approval_status = Ticket.APPROVAL_PENDING
            ticket.status = Ticket.STATUS_PENDING_APPROVAL
        else:
            decision = "human_escalation"
            escalation_reason = (
                "low_retrieval_similarity" if not similarity_met
                else "generation_failed"
            )
            ticket.status = Ticket.STATUS_OPEN
    else:
        # NORMAL CUSTOMER: Automatic AI response when RAG threshold met and generation succeeds
        if similarity_met and generated_text:
            decision = "auto_answer"
            ticket.ai_suggested_response = generated_text
            ticket.status = Ticket.STATUS_OPEN

            # Check for existing AI message on this ticket to prevent duplicate replies on retry
            existing_ai_msg = TicketMessage.query.filter_by(
                ticket_id=ticket.id,
                sender_role=TicketMessage.ROLE_AI,
            ).first()

            if not existing_ai_msg:
                ai_message = TicketMessage(
                    ticket_id=ticket.id,
                    sender_id=None,
                    sender_role=TicketMessage.ROLE_AI,
                    sender_name="SupportDesk AI",
                    body=generated_text,
                )
                db.session.add(ai_message)
        else:
            # Escalation to Human Agent
            decision = "human_escalation"
            if not similarity_met:
                escalation_reason = f"low_retrieval_similarity ({retrieval.similarity_score:.2f} < {sim_threshold:.2f})"
            else:
                escalation_reason = "generation_failed"

            ticket.status = Ticket.STATUS_OPEN
            # Explicitly do NOT create a customer-visible AI message

    # 7. Safe Transaction Commit
    db.session.commit()

    return AIPipelineResult(
        ticket_id=ticket.id,
        ticket_number=ticket.ticket_number,
        category=ticket.category,
        classification_confidence=conf_score,
        retrieval_similarity=retrieval.similarity_score,
        retrieved_article_id=ticket.kb_article_id,
        retrieved_article_title=ticket.kb_article_title,
        retrieved_chunk=ticket.kb_chunk,
        generated_response=ticket.ai_suggested_response,
        decision=decision,
        escalation_reason=escalation_reason,
        ai_status="completed",
    )
