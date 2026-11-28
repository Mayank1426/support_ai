"""
SupportDeskAI - Ticket Service
------------------------------
Core business logic for customer support ticket creation, retrieval, filtering,
conversation replies, and lifecycle state management.
Coordinates seamlessly with the Phase 4 AI Pipeline (ai_pipeline_service).
Enforces customer data isolation, input validation, and safe database transactions.
"""

import logging
import secrets
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any
from app.config import Config
from app.extensions import db
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.user import User
from app.services.ai_pipeline_service import process_ticket_ai_pipeline, AIPipelineResult
from app.services.duplicate_service import detect_duplicate_ticket
from app.services.priority_service import (
    determine_ticket_priority,
    calculate_sla_deadline,
    normalize_priority_string,
    analyze_sentiment,
)

logger = logging.getLogger(__name__)


def generate_unique_ticket_number() -> str:
    """
    Generates a unique, human-readable ticket number in the format TKT-YYYY-XXXX.
    Ensures collision-free assignment against the SQLite database.
    """
    year = datetime.utcnow().year
    for _ in range(100):
        random_suffix = secrets.token_hex(2).upper()  # 4 hex chars e.g. A3F8
        candidate = f"TKT-{year}-{random_suffix}"
        if not Ticket.query.filter_by(ticket_number=candidate).first():
            return candidate
    # Fallback timestamp-based suffix if loop somehow exhausts
    return f"TKT-{year}-{int(datetime.utcnow().timestamp())}"


def create_customer_ticket(
    customer_id: int,
    subject: str,
    description: str,
    category: str = Ticket.CATEGORY_GENERAL,
    priority: Optional[str] = None,
    override_priority: bool = False,
) -> Tuple[Ticket, Optional[AIPipelineResult]]:
    """
    Validates, creates, persists, and triggers AI processing for a new support ticket.

    Server-side Validation:
    - Subject: 5 to 140 chars, non-empty.
    - Description: 15 to 2000 chars, non-empty.
    - Category: must be in VALID_CATEGORIES.
    - Customer identity: verified against existing active User record.
    - Priority: determined by backend logic (keywords, sentiment, customer tier). Customer-submitted
      values are never trusted unless override_priority=True is explicitly set by an authorized caller.

    Workflow:
    1. Validate input fields.
    2. Determine priority and sentiment via backend logic.
    3. Calculate exact SLA deadline (Urgent=2h, High=8h, Normal=24h).
    4. Persist new Ticket in database.
    5. Execute Phase 10 duplicate detection.
    6. Execute Phase 4 AI processing pipeline.
    """
    # 1. Input Validation
    subject_clean = (subject or "").strip()
    if len(subject_clean) < 5 or len(subject_clean) > 140:
        raise ValueError("Subject must be between 5 and 140 characters.")

    desc_clean = (description or "").strip()
    if len(desc_clean) < 15 or len(desc_clean) > 2000:
        raise ValueError("Description must be between 15 and 2000 characters.")

    category_clean = (category or "").strip()
    if category_clean not in Ticket.VALID_CATEGORIES:
        category_clean = Ticket.CATEGORY_GENERAL

    # 2. Customer Verification
    customer = db.session.get(User, customer_id)
    if not customer or not customer.is_active:
        raise ValueError("Invalid or inactive customer account.")

    # 3. Phase 11: Backend Priority & Sentiment Determination
    # Rule 5 & 6: Never trust customer-submitted priority. Premium + negative sentiment = Urgent.
    if override_priority and priority:
        final_priority = normalize_priority_string(priority)
        sent_score, sent_lbl = analyze_sentiment(f"{subject_clean} {desc_clean}")
    else:
        final_priority, sent_score, sent_lbl, reason = determine_ticket_priority(
            subject=subject_clean,
            description=desc_clean,
            is_premium=customer.is_premium,
        )

    # 4. Create Ticket Record & Calculate SLA
    ticket_num = generate_unique_ticket_number()
    created_now = datetime.utcnow()
    sla_deadline = calculate_sla_deadline(final_priority, start_time=created_now)

    ticket = Ticket(
        ticket_number=ticket_num,
        customer_id=customer.id,
        subject=subject_clean,
        description=desc_clean,
        category=category_clean,
        priority=final_priority,
        sentiment_score=sent_score,
        sentiment_label=sent_lbl,
        status=Ticket.STATUS_OPEN,
        created_at=created_now,
        sla_deadline=sla_deadline,
    )

    db.session.add(ticket)
    db.session.commit()
    logger.info(
        "Created ticket #%s (ID=%d, priority=%s, sentiment=%s/%.2f) for customer %s",
        ticket.ticket_number,
        ticket.id,
        ticket.priority,
        ticket.sentiment_label,
        ticket.sentiment_score or 0.0,
        customer.email,
    )

    # 4. Phase 10: Duplicate Ticket Detection (Runs BEFORE AI Pipeline)
    try:
        matched_ticket, sim_score = detect_duplicate_ticket(
            customer_id=customer.id,
            subject=subject_clean,
            description=desc_clean,
            exclude_ticket_id=ticket.id,
        )
        if matched_ticket is not None:
            ticket.duplicate_of_id = matched_ticket.id
            ticket.duplicate_similarity_score = sim_score
            db.session.commit()
            logger.info(
                "Ticket #%s marked as duplicate of Ticket #%s (similarity=%.4f)",
                ticket.ticket_number,
                matched_ticket.ticket_number,
                sim_score,
            )
    except Exception as dup_err:
        logger.error(
            "Duplicate ticket detection failed for ticket #%s: %s. Continuing ticket workflow.",
            ticket.ticket_number,
            dup_err,
        )

    # 5. Trigger Phase 4 AI Pipeline Execution
    ai_result: Optional[AIPipelineResult] = None
    try:
        ai_result = process_ticket_ai_pipeline(ticket)
        logger.info("AI Pipeline completed for ticket #%s with decision='%s'", ticket.ticket_number, ai_result.decision)
    except Exception as exc:
        logger.error("AI pipeline execution failed for ticket #%s: %s. Preserving ticket for human support.", ticket.ticket_number, exc)
        # Ensure ticket remains safely in database with Open status for human assistance
        ticket.status = Ticket.STATUS_OPEN
        db.session.commit()

    return ticket, ai_result


def get_customer_tickets(
    customer_id: int,
    status: Optional[str] = None,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Ticket]:
    """
    Retrieves all tickets belonging strictly to the authenticated customer.
    Supports server-side filtering by status, category, priority, and search terms.
    """
    query = Ticket.query.filter(Ticket.customer_id == customer_id)

    if status and status != "all":
        query = query.filter(Ticket.status == status)

    if category and category != "all":
        query = query.filter(Ticket.category == category)

    if priority and priority != "all":
        query = query.filter(Ticket.priority == priority)

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            db.or_(
                Ticket.subject.ilike(term),
                Ticket.ticket_number.ilike(term),
                Ticket.description.ilike(term),
            )
        )

    return query.order_by(Ticket.created_at.desc()).all()


def get_customer_dashboard_stats(customer_id: int) -> Dict[str, int]:
    """
    Calculates summary ticket counts strictly for the specified customer.
    Total: all customer tickets.
    Open: tickets in Open, In Progress, or Pending Approval.
    Resolved: tickets in Resolved or Closed.
    """
    total = Ticket.query.filter_by(customer_id=customer_id).count()

    open_count = Ticket.query.filter(
        Ticket.customer_id == customer_id,
        Ticket.status.in_([Ticket.STATUS_OPEN, Ticket.STATUS_IN_PROGRESS, Ticket.STATUS_PENDING_APPROVAL]),
    ).count()

    resolved_count = Ticket.query.filter(
        Ticket.customer_id == customer_id,
        Ticket.status.in_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]),
    ).count()

    return {
        "total": total,
        "open": open_count,
        "resolved": resolved_count,
    }


def get_customer_ticket_by_id_or_number(
    ticket_identifier: Any,
    customer_id: int,
) -> Optional[Ticket]:
    """
    Finds a ticket by either numeric ID or ticket_number string.
    Enforces customer ownership: returns None if the ticket belongs to another customer.
    """
    ticket: Optional[Ticket] = None

    ident_str = str(ticket_identifier).strip()
    if ident_str.isdigit():
        ticket = db.session.get(Ticket, int(ident_str))

    if not ticket:
        ticket = Ticket.query.filter_by(ticket_number=ident_str).first()

    # Strict customer isolation check
    if ticket and ticket.customer_id != customer_id:
        logger.warning(
            "Access violation attempt: customer %d tried to access ticket %s belonging to customer %d",
            customer_id, ticket.ticket_number, ticket.customer_id,
        )
        return None

    return ticket


def add_customer_reply(
    ticket: Ticket,
    customer: User,
    body: str,
) -> TicketMessage:
    """
    Adds a follow-up reply message to an existing ticket from the customer.
    Enforces ownership, validates message length, rejects closed tickets,
    and updates the ticket status appropriately.
    """
    if ticket.customer_id != customer.id:
        raise PermissionError("You do not have permission to reply to this ticket.")

    if ticket.status == Ticket.STATUS_CLOSED:
        raise ValueError("Cannot reply to a closed ticket. Please create a new ticket.")

    clean_body = (body or "").strip()
    if len(clean_body) < 3 or len(clean_body) > 2000:
        raise ValueError("Reply message must be between 3 and 2000 characters.")

    message = TicketMessage(
        ticket_id=ticket.id,
        sender_id=customer.id,
        sender_role=TicketMessage.ROLE_CUSTOMER,
        sender_name=customer.full_name,
        body=clean_body,
    )
    db.session.add(message)

    # If the ticket was Resolved, customer reply reopens it
    if ticket.status == Ticket.STATUS_RESOLVED:
        ticket.status = Ticket.STATUS_OPEN
        ticket.resolved_at = None

    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    logger.info("Customer %s added reply to ticket #%s", customer.email, ticket.ticket_number)

    return message


def close_customer_ticket(ticket: Ticket, customer: User) -> Ticket:
    """
    Allows a customer to close their own open or resolved support ticket.
    Enforces ownership and records closure timestamp.
    """
    if ticket.customer_id != customer.id:
        raise PermissionError("You do not have permission to close this ticket.")

    if ticket.status == Ticket.STATUS_CLOSED:
        return ticket

    ticket.status = Ticket.STATUS_CLOSED
    if not ticket.resolved_at:
        ticket.resolved_at = datetime.utcnow()
    ticket.updated_at = datetime.utcnow()

    db.session.commit()
    logger.info("Customer %s closed ticket #%s", customer.email, ticket.ticket_number)

    return ticket


# ------------------------------------------------------------------------------
# Agent Portal Service Functions
# ------------------------------------------------------------------------------

def get_agent_dashboard_stats(agent_id: int) -> Dict[str, int]:
    """
    Calculates summary ticket metrics strictly for the authenticated agent's authorized scope
    (tickets assigned to this agent plus unassigned tickets in the active pool).
    """
    scope_filter = db.or_(Ticket.assigned_agent_id == agent_id, Ticket.assigned_agent_id.is_(None))
    now = datetime.utcnow()
    warn_minutes = getattr(Config, "SLA_WARNING_MINUTES", 120)

    total = Ticket.query.filter(scope_filter).count()

    open_count = Ticket.query.filter(
        scope_filter,
        Ticket.status == Ticket.STATUS_OPEN,
    ).count()

    in_progress = Ticket.query.filter(
        scope_filter,
        Ticket.status == Ticket.STATUS_IN_PROGRESS,
    ).count()

    urgent = Ticket.query.filter(
        scope_filter,
        Ticket.priority == Ticket.PRIORITY_URGENT,
        ~Ticket.status.in_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]),
    ).count()

    pending_approval = Ticket.query.filter(
        scope_filter,
        Ticket.status == Ticket.STATUS_PENDING_APPROVAL,
    ).count()

    resolved = Ticket.query.filter(
        scope_filter,
        Ticket.status.in_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]),
    ).count()

    # Active tickets for SLA deadline metrics
    active_tickets = Ticket.query.filter(
        scope_filter,
        ~Ticket.status.in_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]),
        Ticket.sla_deadline.isnot(None),
    ).all()

    overdue = sum(1 for t in active_tickets if now > t.sla_deadline)
    approaching = sum(
        1 for t in active_tickets
        if now <= t.sla_deadline and 0 <= int((t.sla_deadline - now).total_seconds() // 60) <= warn_minutes
    )

    return {
        "total": total,
        "open": open_count,
        "in_progress": in_progress,
        "urgent": urgent,
        "pending_approval": pending_approval,
        "resolved": resolved,
        "overdue": overdue,
        "approaching_sla": approaching,
    }


def get_agent_tickets(
    agent_id: int,
    status: Optional[str] = None,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    tier: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = None,
) -> List[Ticket]:
    """
    Retrieves tickets within the agent's authorized scope (assigned to this agent or unassigned).
    Applies filters for status, category, priority, customer tier, and search keywords.
    Supports sorting by SLA urgency, creation date, update date, or priority.
    """
    scope_filter = db.or_(Ticket.assigned_agent_id == agent_id, Ticket.assigned_agent_id.is_(None))
    query = Ticket.query.join(User, Ticket.customer_id == User.id).filter(scope_filter)

    if status and status != "all":
        query = query.filter(Ticket.status == status)

    if category and category != "all":
        query = query.filter(Ticket.category == category)

    if priority and priority != "all":
        query = query.filter(Ticket.priority == priority)

    if tier and tier != "all":
        query = query.filter(User.customer_tier == tier)

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            db.or_(
                Ticket.ticket_number.ilike(term),
                Ticket.subject.ilike(term),
                Ticket.description.ilike(term),
                User.full_name.ilike(term),
                User.email.ilike(term),
            )
        )

    # Sorting
    if sort_by == "created_at":
        query = query.order_by(Ticket.created_at.desc())
    elif sort_by == "updated_at":
        query = query.order_by(Ticket.updated_at.desc())
    elif sort_by == "priority":
        # Order by priority weight: Urgent (1), High (2), Normal (3)
        priority_case = db.case(
            (Ticket.priority == Ticket.PRIORITY_URGENT, 1),
            (Ticket.priority == Ticket.PRIORITY_HIGH, 2),
            (Ticket.priority.in_([Ticket.PRIORITY_NORMAL, "Medium", "Low"]), 3),
            else_=4,
        )
        query = query.order_by(priority_case.asc(), Ticket.created_at.desc())
    else:
        # Default sort by SLA urgency (null deadlines last)
        query = query.order_by(Ticket.sla_deadline.asc().nullslast(), Ticket.created_at.desc())

    return query.all()


def get_agent_pending_approvals(agent_id: int) -> List[Ticket]:
    """
    Returns tickets in Pending Approval within the agent's authorized scope.
    """
    scope_filter = db.or_(Ticket.assigned_agent_id == agent_id, Ticket.assigned_agent_id.is_(None))
    return (
        Ticket.query.filter(
            scope_filter,
            Ticket.status == Ticket.STATUS_PENDING_APPROVAL,
            Ticket.approval_status == Ticket.APPROVAL_PENDING,
        )
        .order_by(Ticket.sla_deadline.asc().nullslast(), Ticket.created_at.asc())
        .all()
    )


def get_agent_ticket_by_id_or_number(
    ticket_identifier: Any,
    agent_id: int,
    allow_unassigned: bool = True,
) -> Optional[Ticket]:
    """
    Finds a ticket by ID or ticket number, enforcing agent scope authorization.
    Returns None if the ticket is assigned to a different agent.
    """
    ticket: Optional[Ticket] = None
    ident_str = str(ticket_identifier).strip()

    if ident_str.isdigit():
        ticket = db.session.get(Ticket, int(ident_str))
    if not ticket:
        ticket = Ticket.query.filter_by(ticket_number=ident_str).first()

    if not ticket:
        return None

    # Scope verification: ticket must be assigned to this agent, or unassigned (if allowed)
    if ticket.assigned_agent_id is not None and ticket.assigned_agent_id != agent_id:
        logger.warning(
            "Agent %d attempted unauthorized access to ticket %s assigned to agent %d",
            agent_id, ticket.ticket_number, ticket.assigned_agent_id,
        )
        return None

    if ticket.assigned_agent_id is None and not allow_unassigned:
        return None

    return ticket


def add_agent_reply(
    ticket: Ticket,
    agent: User,
    body: str,
    new_status: Optional[str] = None,
) -> TicketMessage:
    """
    Posts a customer-visible reply from an agent.
    Enforces scope, validates length, updates ticket status, and reopens resolved tickets if needed.
    """
    if ticket.assigned_agent_id is not None and ticket.assigned_agent_id != agent.id:
        raise PermissionError("You are not authorized to reply to a ticket assigned to another agent.")

    if ticket.status == Ticket.STATUS_CLOSED:
        raise ValueError("Cannot reply to a closed ticket.")

    clean_body = (body or "").strip()
    if len(clean_body) < 3 or len(clean_body) > 2000:
        raise ValueError("Reply message must be between 3 and 2000 characters.")

    # Auto-claim if unassigned
    if ticket.assigned_agent_id is None:
        ticket.assigned_agent_id = agent.id

    message = TicketMessage(
        ticket_id=ticket.id,
        sender_id=agent.id,
        sender_role=TicketMessage.ROLE_AGENT,
        sender_name=agent.full_name,
        body=clean_body,
        is_internal=False,
    )
    db.session.add(message)

    # Status handling
    if new_status and new_status in [Ticket.STATUS_IN_PROGRESS, Ticket.STATUS_RESOLVED]:
        ticket.status = new_status
        if new_status == Ticket.STATUS_RESOLVED:
            ticket.resolved_at = datetime.utcnow()
        else:
            ticket.resolved_at = None
    elif ticket.status == Ticket.STATUS_RESOLVED:
        ticket.status = Ticket.STATUS_IN_PROGRESS
        ticket.resolved_at = None
    elif ticket.status == Ticket.STATUS_OPEN:
        ticket.status = Ticket.STATUS_IN_PROGRESS

    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    logger.info("Agent %s posted customer reply to ticket #%s", agent.email, ticket.ticket_number)

    return message


def add_agent_internal_note(
    ticket: Ticket,
    agent: User,
    body: str,
) -> TicketMessage:
    """
    Adds an internal note visible ONLY to agents and administrators.
    """
    if ticket.assigned_agent_id is not None and ticket.assigned_agent_id != agent.id:
        raise PermissionError("You are not authorized to add notes to a ticket assigned to another agent.")

    clean_body = (body or "").strip()
    if len(clean_body) < 3 or len(clean_body) > 2000:
        raise ValueError("Internal note must be between 3 and 2000 characters.")

    # Auto-claim if unassigned
    if ticket.assigned_agent_id is None:
        ticket.assigned_agent_id = agent.id

    note = TicketMessage(
        ticket_id=ticket.id,
        sender_id=agent.id,
        sender_role=TicketMessage.ROLE_AGENT,
        sender_name=agent.full_name,
        body=clean_body,
        is_internal=True,
    )
    db.session.add(note)
    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    logger.info("Agent %s added internal note to ticket #%s", agent.email, ticket.ticket_number)

    return note


def approve_premium_suggestion(
    ticket: Ticket,
    agent: User,
    final_body: Optional[str] = None,
    new_status: str = Ticket.STATUS_IN_PROGRESS,
) -> TicketMessage:
    """
    Approves and dispatches the AI-drafted reply for a Premium customer ticket.
    - Atomically creates exactly ONE customer-visible TicketMessage under the agent's identity.
    - Updates approval status, approval timestamp, approving agent ID, and ticket status.
    - Prevents duplicate approvals and guarantees transaction integrity.
    """
    if ticket.assigned_agent_id is not None and ticket.assigned_agent_id != agent.id:
        raise PermissionError("You are not authorized to approve suggestions on another agent's ticket.")

    if not ticket.is_premium:
        raise ValueError("AI suggestion approval is only applicable to Premium customer tickets.")

    if ticket.approval_status != Ticket.APPROVAL_PENDING:
        raise ValueError("This ticket is not currently awaiting approval or has already been processed.")

    approved_text = (final_body or ticket.ai_suggested_response or "").strip()
    if len(approved_text) < 3 or len(approved_text) > 2000:
        raise ValueError("Approved response text must be between 3 and 2000 characters.")

    # Auto-claim if unassigned
    if ticket.assigned_agent_id is None:
        ticket.assigned_agent_id = agent.id

    # Create customer-visible response
    message = TicketMessage(
        ticket_id=ticket.id,
        sender_id=agent.id,
        sender_role=TicketMessage.ROLE_AGENT,
        sender_name=agent.full_name,
        body=approved_text,
        is_internal=False,
    )
    db.session.add(message)

    # Update approval and lifecycle metadata
    ticket.approval_status = Ticket.APPROVAL_APPROVED
    ticket.approved_at = datetime.utcnow()
    ticket.approved_by_id = agent.id
    ticket.status = new_status if new_status in Ticket.VALID_STATUSES else Ticket.STATUS_IN_PROGRESS
    if ticket.status == Ticket.STATUS_RESOLVED:
        ticket.resolved_at = datetime.utcnow()

    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    logger.info("Agent %s approved Premium suggestion for ticket #%s", agent.email, ticket.ticket_number)

    return message


def reject_premium_suggestion(
    ticket: Ticket,
    agent: User,
    reason_note: Optional[str] = None,
) -> Ticket:
    """
    Rejects the AI suggestion for a Premium ticket.
    The AI draft is discarded without sending any message to the customer.
    The ticket transitions to Open status for manual agent resolution.
    Optionally logs an internal note explaining the rejection reason.
    """
    if ticket.assigned_agent_id is not None and ticket.assigned_agent_id != agent.id:
        raise PermissionError("You are not authorized to reject suggestions on another agent's ticket.")

    if not ticket.is_premium:
        raise ValueError("AI suggestion rejection is only applicable to Premium customer tickets.")

    if ticket.approval_status != Ticket.APPROVAL_PENDING:
        raise ValueError("This ticket is not currently awaiting approval.")

    # Auto-claim if unassigned
    if ticket.assigned_agent_id is None:
        ticket.assigned_agent_id = agent.id

    ticket.approval_status = Ticket.APPROVAL_REJECTED
    ticket.status = Ticket.STATUS_OPEN
    ticket.updated_at = datetime.utcnow()

    if reason_note and reason_note.strip():
        note = TicketMessage(
            ticket_id=ticket.id,
            sender_id=agent.id,
            sender_role=TicketMessage.ROLE_AGENT,
            sender_name=agent.full_name,
            body=f"[AI Suggestion Rejected] {reason_note.strip()}",
            is_internal=True,
        )
        db.session.add(note)

    db.session.commit()
    logger.info("Agent %s rejected Premium suggestion for ticket #%s", agent.email, ticket.ticket_number)

    return ticket


def claim_agent_ticket(ticket: Ticket, agent: User) -> Ticket:
    """
    Atomically claims an unassigned ticket for the authenticated agent.
    """
    if ticket.assigned_agent_id is not None:
        if ticket.assigned_agent_id == agent.id:
            return ticket
        raise ValueError("This ticket is already assigned to another support agent.")

    ticket.assigned_agent_id = agent.id
    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    logger.info("Agent %s claimed ticket #%s", agent.email, ticket.ticket_number)

    return ticket


def update_agent_ticket_status(ticket: Ticket, agent: User, new_status: str) -> Ticket:
    """
    Updates ticket status following permitted lifecycle transitions.
    """
    if ticket.assigned_agent_id is not None and ticket.assigned_agent_id != agent.id:
        raise PermissionError("You are not authorized to update a ticket assigned to another agent.")

    if new_status not in Ticket.VALID_STATUSES:
        raise ValueError(f"Invalid ticket status: '{new_status}'.")

    if ticket.status == Ticket.STATUS_CLOSED:
        raise ValueError("Cannot modify the status of a closed ticket.")

    if ticket.status == Ticket.STATUS_PENDING_APPROVAL and new_status not in [Ticket.STATUS_PENDING_APPROVAL]:
        raise ValueError("Pending Approval tickets must be processed via the approval or rejection workflow.")

    ticket.status = new_status
    if new_status == Ticket.STATUS_RESOLVED:
        ticket.resolved_at = datetime.utcnow()
    elif new_status in (Ticket.STATUS_OPEN, Ticket.STATUS_IN_PROGRESS):
        ticket.resolved_at = None

    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    logger.info("Agent %s updated ticket #%s status to %s", agent.email, ticket.ticket_number, new_status)

    return ticket
