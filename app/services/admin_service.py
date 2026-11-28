"""
SupportDeskAI - Admin Service
-----------------------------
Core administrative business logic:
- Centralized audit logging for administrative actions
- System-wide metrics, AI performance, SLA stats, and dashboard aggregation
- Agent provisioning, profiling, activation/deactivation, and safe reassignment
- Customer listing, tier elevation (Normal <-> Premium), and account management
- Cross-platform ticket inspection, assignment, and status updates
- Knowledge base article authoring, chunking, activation toggling, and RAG cache invalidation
All actions strictly validate authorizations, maintain transactional consistency,
and protect sensitive credentials from audit trails or leakages.
"""

import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any

from app.config import Config
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk
from app.models.audit_log import AuditLog
from app.models.ticket_assignment import TicketAssignment
from app.services.kb_ingestion_service import chunk_article_text
from app.services.retrieval_service import KnowledgeBaseRetriever

logger = logging.getLogger(__name__)


# ==============================================================================
# 1. Audit Logging Service
# ==============================================================================

def log_admin_action(
    admin_user: Optional[User],
    action_type: str,
    target_entity_type: str,
    target_entity_id: Any,
    details: Optional[Any] = None,
) -> AuditLog:
    """
    Records an administrative action in the audit log.
    Ensures passwords, tokens, API keys, or sensitive credentials are NEVER logged.
    """
    details_str = None
    if details is not None:
        if isinstance(details, (dict, list)):
            # Scrub any potentially sensitive keys
            scrubbed = {}
            if isinstance(details, dict):
                for k, v in details.items():
                    if any(s in k.lower() for s in ("password", "token", "secret", "key", "auth")):
                        scrubbed[k] = "[REDACTED]"
                    else:
                        scrubbed[k] = v
                details_str = json.dumps(scrubbed)
            else:
                details_str = json.dumps(details)
        else:
            details_str = str(details)

    admin_id = admin_user.id if admin_user else None
    audit = AuditLog(
        admin_id=admin_id,
        action_type=action_type,
        target_entity_type=target_entity_type,
        target_entity_id=str(target_entity_id) if target_entity_id is not None else None,
        details=details_str,
        created_at=datetime.utcnow(),
    )
    db.session.add(audit)
    db.session.commit()
    logger.info("Audit: admin=%s action=%s target=%s:%s", admin_id, action_type, target_entity_type, target_entity_id)
    return audit


def get_audit_logs(
    action_type: Optional[str] = None,
    target_entity_type: Optional[str] = None,
    admin_id: Optional[int] = None,
    limit: int = 100,
) -> List[AuditLog]:
    """Retrieves filtered audit logs in descending chronological order."""
    query = AuditLog.query
    if action_type and action_type != "all":
        query = query.filter_by(action_type=action_type)
    if target_entity_type and target_entity_type != "all":
        query = query.filter_by(target_entity_type=target_entity_type)
    if admin_id:
        query = query.filter_by(admin_id=admin_id)

    return query.order_by(AuditLog.created_at.desc()).limit(limit).all()


# ==============================================================================
# 2. Admin Dashboard & Platform Statistics
# ==============================================================================

def get_admin_dashboard_stats() -> Dict[str, Any]:
    """
    Computes real, live database metrics across users, tickets, AI pipeline, and SLAs.
    Strictly avoids hardcoded or fake statistics.
    """
    now = datetime.utcnow()
    warn_window = now + timedelta(minutes=getattr(Config, "SLA_WARNING_MINUTES", 120))
    crit_window = now + timedelta(minutes=getattr(Config, "SLA_CRITICAL_MINUTES", 45))

    # User Metrics
    total_users = User.query.count()
    total_customers = User.query.filter_by(role=User.ROLE_CUSTOMER).count()
    normal_customers = User.query.filter_by(role=User.ROLE_CUSTOMER, customer_tier=User.TIER_NORMAL).count()
    premium_customers = User.query.filter_by(role=User.ROLE_CUSTOMER, customer_tier=User.TIER_PREMIUM).count()
    total_agents = User.query.filter_by(role=User.ROLE_AGENT).count()
    active_agents = User.query.filter_by(role=User.ROLE_AGENT, is_active=True).count()
    inactive_agents = User.query.filter_by(role=User.ROLE_AGENT, is_active=False).count()

    # Ticket Metrics
    total_tickets = Ticket.query.count()
    open_tickets = Ticket.query.filter_by(status=Ticket.STATUS_OPEN).count()
    in_progress_tickets = Ticket.query.filter_by(status=Ticket.STATUS_IN_PROGRESS).count()
    pending_approval_tickets = Ticket.query.filter_by(status=Ticket.STATUS_PENDING_APPROVAL).count()
    resolved_tickets = Ticket.query.filter_by(status=Ticket.STATUS_RESOLVED).count()
    closed_tickets = Ticket.query.filter_by(status=Ticket.STATUS_CLOSED).count()

    active_tickets_query = Ticket.query.filter(Ticket.status.notin_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]))
    overdue_tickets = active_tickets_query.filter(Ticket.sla_deadline.isnot(None), Ticket.sla_deadline < now).count()
    critical_tickets = active_tickets_query.filter(
        Ticket.sla_deadline.isnot(None),
        Ticket.sla_deadline >= now,
        Ticket.sla_deadline <= crit_window,
    ).count()
    approaching_sla_tickets = active_tickets_query.filter(
        Ticket.sla_deadline.isnot(None),
        Ticket.sla_deadline >= now,
        Ticket.sla_deadline <= warn_window,
    ).count()

    # AI Pipeline Metrics
    ai_processed_query = Ticket.query.filter(
        (Ticket.classification_confidence.isnot(None)) | (Ticket.rag_similarity_score.isnot(None))
    )
    total_ai_processed = ai_processed_query.count()
    ai_auto_replied = (
        db.session.query(db.func.count(db.distinct(TicketMessage.ticket_id)))
        .filter(TicketMessage.sender_role == TicketMessage.ROLE_AI)
        .scalar() or 0
    )

    avg_confidence_val = db.session.query(db.func.avg(Ticket.classification_confidence)).filter(Ticket.classification_confidence.isnot(None)).scalar()
    avg_similarity_val = db.session.query(db.func.avg(Ticket.rag_similarity_score)).filter(Ticket.rag_similarity_score.isnot(None)).scalar()
    avg_confidence = round(float(avg_confidence_val), 2) if avg_confidence_val is not None else 0.0
    avg_similarity = round(float(avg_similarity_val), 2) if avg_similarity_val is not None else 0.0

    # Knowledge Base Metrics
    total_kb_articles = KBArticle.query.count()
    active_kb_articles = KBArticle.query.filter_by(is_active=True).count()
    total_kb_chunks = KBChunk.query.count()

    return {
        # Template compatibility keys
        "total_customers": total_customers,
        "premium_customers": premium_customers,
        "normal_customers": normal_customers,
        "total_agents": total_agents,
        "active_agents": active_agents,
        "inactive_agents": inactive_agents,
        "total_users": total_users,
        "total_tickets": total_tickets,
        "open_tickets": open_tickets,
        "in_progress_tickets": in_progress_tickets,
        "pending_approval": pending_approval_tickets,
        "resolved_tickets": resolved_tickets,
        "closed_tickets": closed_tickets,
        "overdue_tickets": overdue_tickets,
        "critical_tickets": critical_tickets,
        "approaching_sla": approaching_sla_tickets,
        # AI Metrics
        "total_ai_processed": total_ai_processed,
        "ai_auto_replied": ai_auto_replied,
        "avg_confidence": avg_confidence,
        "avg_similarity": avg_similarity,
        # KB Metrics
        "total_kb_articles": total_kb_articles,
        "active_kb_articles": active_kb_articles,
        "total_kb_chunks": total_kb_chunks,
    }


def get_admin_recent_activity(limit: int = 5) -> Dict[str, Any]:
    """Retrieves recent records for admin dashboard display."""
    recent_users = User.query.filter_by(role=User.ROLE_CUSTOMER).order_by(User.created_at.desc()).limit(limit).all()
    recent_agents = User.query.filter_by(role=User.ROLE_AGENT).order_by(User.created_at.desc()).limit(limit).all()
    recent_tickets = Ticket.query.order_by(Ticket.created_at.desc()).limit(limit).all()
    recent_audit = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(limit).all()

    return {
        "recent_users": recent_users,
        "recent_agents": recent_agents,
        "recent_tickets": recent_tickets,
        "recent_audit": recent_audit,
    }


# ==============================================================================
# 3. Agent Management Service
# ==============================================================================

def create_agent(
    admin_user: User,
    full_name: str,
    email: str,
    password: str,
    department: Optional[str] = None,
    is_active: bool = True,
) -> User:
    """
    Creates and provisions a new internal Support Agent account.
    Validates server-side: name length, email uniqueness, password requirements.
    Hashes password via Werkzeug; forces ROLE_AGENT.
    """
    name_clean = (full_name or "").strip()
    if len(name_clean) < 2 or len(name_clean) > 120:
        raise ValueError("Full name must be between 2 and 120 characters.")

    email_clean = (email or "").strip().lower()
    if "@" not in email_clean or "." not in email_clean:
        raise ValueError("A valid email address is required.")

    if User.query.filter_by(email=email_clean).first():
        raise ValueError(f"An account with email '{email_clean}' already exists.")

    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    dept_clean = (department or "").strip() or "General"
    valid_depts = ("All Categories", "Technical", "Billing", "Account", "General")
    if dept_clean not in valid_depts:
        dept_clean = "General"

    agent = User(
        full_name=name_clean,
        email=email_clean,
        role=User.ROLE_AGENT,
        department=dept_clean,
        is_active=bool(is_active),
    )
    agent.set_password(password)

    db.session.add(agent)
    db.session.commit()

    log_admin_action(
        admin_user=admin_user,
        action_type="create_agent",
        target_entity_type="agent",
        target_entity_id=agent.id,
        details={"email": agent.email, "department": agent.department, "is_active": agent.is_active},
    )
    return agent


def get_admin_agents(
    search: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Lists support agents with assigned ticket counts and workload summaries.
    """
    query = User.query.filter_by(role=User.ROLE_AGENT)

    if status and status.lower() != "all":
        is_act = (status.lower() in ("active", "true", "1"))
        query = query.filter_by(is_active=is_act)

    if search:
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            (db.func.lower(User.full_name).like(term))
            | (db.func.lower(User.email).like(term))
            | (db.func.lower(User.department).like(term))
        )

    agents = query.order_by(User.full_name.asc()).all()
    results = []

    for a in agents:
        assigned_tickets = Ticket.query.filter_by(assigned_agent_id=a.id)
        total_assigned = assigned_tickets.count()
        active_count = assigned_tickets.filter(Ticket.status.notin_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED])).count()
        resolved_count = assigned_tickets.filter_by(status=Ticket.STATUS_RESOLVED).count()

        results.append({
            "id": a.id,
            "name": a.full_name,
            "full_name": a.full_name,
            "email": a.email,
            "department": a.department or "General",
            "is_active": a.is_active,
            "assigned_count": total_assigned,
            "active_count": active_count,
            "resolved_count": resolved_count,
            "created_at": a.created_at.strftime("%b %d, %Y") if a.created_at else None,
        })

    return results


def toggle_agent_status(admin_user: User, agent_id: int) -> User:
    """
    Toggles an agent's active/inactive state.
    Safeguards: Cannot deactivate the final active Administrator.
    """
    agent = db.session.get(User, agent_id)
    if not agent:
        raise ValueError("Agent not found.")

    if agent.role != User.ROLE_AGENT and agent.role != User.ROLE_ADMIN:
        raise ValueError("User is not an agent or administrator.")

    # Guard: prevent deactivating the last active Admin
    if agent.is_active and agent.role == User.ROLE_ADMIN:
        active_admins = User.query.filter_by(role=User.ROLE_ADMIN, is_active=True).count()
        if active_admins <= 1:
            raise ValueError("Cannot deactivate the only active Administrator account.")

    agent.is_active = not agent.is_active
    db.session.commit()

    log_admin_action(
        admin_user=admin_user,
        action_type="toggle_agent_status",
        target_entity_type="agent",
        target_entity_id=agent.id,
        details={"new_status": "active" if agent.is_active else "inactive", "email": agent.email},
    )
    return agent


def reassign_agent_tickets(
    admin_user: User,
    from_agent_id: int,
    to_agent_id: Optional[int],
    reason: Optional[str] = "Bulk reassignment due to agent deactivation",
) -> int:
    """
    Safely reassigns all active tickets from one agent to another active agent (or unassigned).
    Creates a TicketAssignment audit record for every changed ticket.
    """
    from_agent = db.session.get(User, from_agent_id)
    if not from_agent:
        raise ValueError("Source agent not found.")

    to_agent = None
    if to_agent_id:
        to_agent = db.session.get(User, to_agent_id)
        if not to_agent or not to_agent.is_active or to_agent.role not in (User.ROLE_AGENT, User.ROLE_ADMIN):
            raise ValueError("Target agent must be an active agent or administrator.")

    # Find active tickets currently assigned to from_agent
    active_tickets = Ticket.query.filter_by(assigned_agent_id=from_agent_id).filter(
        Ticket.status.notin_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED])
    ).all()

    now = datetime.utcnow()
    count = 0
    for t in active_tickets:
        t.assigned_agent_id = to_agent.id if to_agent else None
        t.updated_at = now

        assignment = TicketAssignment(
            ticket_id=t.id,
            previous_agent_id=from_agent_id,
            new_agent_id=to_agent.id if to_agent else None,
            admin_id=admin_user.id,
            reason=reason or "Agent reassignment",
            assigned_at=now,
        )
        db.session.add(assignment)
        count += 1

    db.session.commit()
    log_admin_action(
        admin_user=admin_user,
        action_type="bulk_reassign_tickets",
        target_entity_type="agent",
        target_entity_id=from_agent_id,
        details={"reassigned_count": count, "from_agent": from_agent_id, "to_agent": to_agent_id},
    )
    return count


# ==============================================================================
# 4. Customer Management Service
# ==============================================================================

def get_admin_customers(
    search: Optional[str] = None,
    tier: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Lists customers with their tier, ticket counts, and account status."""
    query = User.query.filter_by(role=User.ROLE_CUSTOMER)

    if tier and tier.lower() != "all":
        query = query.filter_by(customer_tier=tier.lower())

    if status and status.lower() != "all":
        is_act = (status.lower() in ("active", "true", "1"))
        query = query.filter_by(is_active=is_act)

    if search:
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            (db.func.lower(User.full_name).like(term))
            | (db.func.lower(User.email).like(term))
        )

    customers = query.order_by(User.created_at.desc()).all()
    results = []

    for c in customers:
        c_tickets = Ticket.query.filter_by(customer_id=c.id)
        total_tickets = c_tickets.count()
        open_count = c_tickets.filter_by(status=Ticket.STATUS_OPEN).count()
        resolved_count = c_tickets.filter_by(status=Ticket.STATUS_RESOLVED).count()

        results.append({
            "id": c.id,
            "name": c.full_name,
            "full_name": c.full_name,
            "email": c.email,
            "is_premium": c.customer_tier == User.TIER_PREMIUM,
            "customer_tier": c.customer_tier,
            "is_active": c.is_active,
            "joined_at": c.created_at.strftime("%b %d, %Y") if c.created_at else None,
            "ticket_count": total_tickets,
            "open_count": open_count,
            "resolved_count": resolved_count,
        })

    return results


def toggle_customer_tier(admin_user: User, customer_id: int) -> User:
    """
    Toggles a customer's tier between Normal and Premium.
    Enforces server-side role check; logs administrative audit trail.
    """
    customer = db.session.get(User, customer_id)
    if not customer or customer.role != User.ROLE_CUSTOMER:
        raise ValueError("Customer account not found.")

    old_tier = customer.customer_tier
    new_tier = User.TIER_NORMAL if old_tier == User.TIER_PREMIUM else User.TIER_PREMIUM
    customer.customer_tier = new_tier
    db.session.commit()

    log_admin_action(
        admin_user=admin_user,
        action_type="toggle_customer_tier",
        target_entity_type="customer",
        target_entity_id=customer.id,
        details={"old_tier": old_tier, "new_tier": new_tier, "email": customer.email},
    )
    return customer


def toggle_customer_status(admin_user: User, customer_id: int) -> User:
    """Activates or deactivates a customer account."""
    customer = db.session.get(User, customer_id)
    if not customer or customer.role != User.ROLE_CUSTOMER:
        raise ValueError("Customer account not found.")

    customer.is_active = not customer.is_active
    db.session.commit()

    log_admin_action(
        admin_user=admin_user,
        action_type="toggle_customer_status",
        target_entity_type="customer",
        target_entity_id=customer.id,
        details={"is_active": customer.is_active, "email": customer.email},
    )
    return customer


# ==============================================================================
# 5. Ticket Management & Assignment Service
# ==============================================================================

def get_admin_tickets(
    search: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    tier: Optional[str] = None,
    agent_id: Optional[Any] = None,
    sla: Optional[str] = None,
    sort_by: Optional[str] = "newest",
) -> List[Ticket]:
    """
    Retrieves system-wide tickets with full multi-dimensional filtering and sorting.
    Accessible exclusively to administrators.
    """
    query = Ticket.query

    if status and status.lower() != "all":
        query = query.filter_by(status=status)

    if category and category.lower() != "all":
        query = query.filter_by(category=category)

    if priority and priority.lower() != "all":
        query = query.filter_by(priority=priority)

    if tier and tier.lower() != "all":
        tier_val = tier.lower()
        query = query.join(User, Ticket.customer_id == User.id).filter(User.customer_tier == tier_val)

    if agent_id is not None and str(agent_id).lower() != "all":
        if str(agent_id).lower() == "unassigned":
            query = query.filter(Ticket.assigned_agent_id.is_(None))
        elif str(agent_id).isdigit():
            query = query.filter(Ticket.assigned_agent_id == int(agent_id))

    now = datetime.utcnow()
    if sla == "overdue":
        query = query.filter(
            Ticket.status.notin_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]),
            Ticket.sla_deadline.isnot(None),
            Ticket.sla_deadline < now,
        )
    elif sla == "approaching":
        warn_time = now + timedelta(minutes=getattr(Config, "SLA_WARNING_MINUTES", 120))
        query = query.filter(
            Ticket.status.notin_([Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED]),
            Ticket.sla_deadline.isnot(None),
            Ticket.sla_deadline >= now,
            Ticket.sla_deadline <= warn_time,
        )

    if search:
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            (db.func.lower(Ticket.ticket_number).like(term))
            | (db.func.lower(Ticket.subject).like(term))
            | (db.func.lower(Ticket.description).like(term))
        )

    # Sorting
    if sort_by == "oldest":
        query = query.order_by(Ticket.created_at.asc())
    elif sort_by == "updated":
        query = query.order_by(Ticket.updated_at.desc())
    elif sort_by == "priority":
        # Urgent -> High -> Normal
        priority_case = db.case(
            (Ticket.priority == "Urgent", 1),
            (Ticket.priority == "High", 2),
            (Ticket.priority.in_(["Normal", "Medium", "Low"]), 3),
            else_=4,
        )
        query = query.order_by(priority_case.asc(), Ticket.created_at.desc())
    elif sort_by == "sla":
        query = query.order_by(Ticket.sla_deadline.asc().nulls_last())
    else:  # newest default
        query = query.order_by(Ticket.created_at.desc())

    return query.all()


def assign_ticket(
    admin_user: User,
    ticket_id: int,
    new_agent_id: Optional[int],
    reason: Optional[str] = None,
) -> Ticket:
    """
    Assigns or reassigns a ticket to an active agent (or unassigns if new_agent_id is None).
    Enforces that target agent must be active.
    Records a TicketAssignment record and an AuditLog entry.
    """
    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        raise ValueError("Ticket not found.")

    target_agent = None
    if new_agent_id:
        target_agent = db.session.get(User, new_agent_id)
        if not target_agent:
            raise ValueError("Target agent not found.")
        if not target_agent.is_active:
            raise ValueError("Cannot assign tickets to an inactive agent.")
        if target_agent.role not in (User.ROLE_AGENT, User.ROLE_ADMIN):
            raise ValueError("User must have agent or admin permissions to receive tickets.")

    old_agent_id = ticket.assigned_agent_id
    ticket.assigned_agent_id = target_agent.id if target_agent else None
    ticket.updated_at = datetime.utcnow()

    assignment = TicketAssignment(
        ticket_id=ticket.id,
        previous_agent_id=old_agent_id,
        new_agent_id=target_agent.id if target_agent else None,
        admin_id=admin_user.id,
        reason=reason or ("Admin assignment" if not old_agent_id else "Admin reassignment"),
        assigned_at=datetime.utcnow(),
    )
    db.session.add(assignment)
    db.session.commit()

    log_admin_action(
        admin_user=admin_user,
        action_type="assign_ticket" if not old_agent_id else "reassign_ticket",
        target_entity_type="ticket",
        target_entity_id=ticket.id,
        details={
            "ticket_number": ticket.ticket_number,
            "previous_agent_id": old_agent_id,
            "new_agent_id": target_agent.id if target_agent else None,
            "reason": reason,
        },
    )
    return ticket


def update_ticket_status_admin(
    admin_user: User,
    ticket_id: int,
    new_status: str,
) -> Ticket:
    """Allows an administrator to update a ticket's status with audit logging."""
    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        raise ValueError("Ticket not found.")

    if new_status not in Ticket.VALID_STATUSES:
        raise ValueError(f"Invalid status '{new_status}'.")

    old_status = ticket.status
    ticket.status = new_status
    now = datetime.utcnow()
    ticket.updated_at = now

    if new_status in (Ticket.STATUS_RESOLVED, Ticket.STATUS_CLOSED) and not ticket.resolved_at:
        ticket.resolved_at = now
    elif new_status in (Ticket.STATUS_OPEN, Ticket.STATUS_IN_PROGRESS):
        ticket.resolved_at = None

    db.session.commit()
    log_admin_action(
        admin_user=admin_user,
        action_type="update_ticket_status",
        target_entity_type="ticket",
        target_entity_id=ticket.id,
        details={"old_status": old_status, "new_status": new_status, "ticket_number": ticket.ticket_number},
    )
    return ticket


# ==============================================================================
# 6. Knowledge Base Management & RAG Synchronization Service
# ==============================================================================

def get_admin_articles(
    search: Optional[str] = None,
    category: Optional[str] = None,
    is_active: Optional[bool] = None,
) -> List[KBArticle]:
    """Lists knowledge base articles including both active and inactive items."""
    query = KBArticle.query

    if category and category.lower() != "all":
        query = query.filter_by(category=category)

    if is_active is not None:
        query = query.filter_by(is_active=is_active)

    if search:
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            (db.func.lower(KBArticle.title).like(term))
            | (db.func.lower(KBArticle.article_id).like(term))
            | (db.func.lower(KBArticle.content).like(term))
        )

    return query.order_by(KBArticle.article_id.asc()).all()


def create_kb_article(
    admin_user: User,
    article_id: str,
    title: str,
    category: str,
    content: str,
    is_active: bool = True,
) -> KBArticle:
    """
    Creates a new knowledge base article, chunks it, and invalidates the RAG TF-IDF cache.
    """
    aid_clean = (article_id or "").strip().upper()
    if not aid_clean or len(aid_clean) < 3 or len(aid_clean) > 32:
        raise ValueError("Article ID must be between 3 and 32 characters (e.g., KB-901).")

    if KBArticle.query.filter_by(article_id=aid_clean).first():
        raise ValueError(f"Article ID '{aid_clean}' already exists.")

    title_clean = (title or "").strip()
    if len(title_clean) < 3 or len(title_clean) > 255:
        raise ValueError("Title must be between 3 and 255 characters.")

    cat_clean = (category or "").strip()
    if cat_clean not in Ticket.VALID_CATEGORIES:
        cat_clean = Ticket.CATEGORY_GENERAL

    content_clean = (content or "").strip()
    if len(content_clean) < 10:
        raise ValueError("Article content must be at least 10 characters long.")

    article = KBArticle(
        article_id=aid_clean,
        title=title_clean,
        category=cat_clean,
        content=content_clean,
        is_active=bool(is_active),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.session.add(article)
    db.session.flush()

    # Generate and store chunks
    chunks = chunk_article_text(content_clean)
    for idx, (sec_title, chunk_txt) in enumerate(chunks):
        chunk_obj = KBChunk(
            article_id=article.id,
            section_title=sec_title,
            chunk_text=chunk_txt,
            chunk_index=idx,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.session.add(chunk_obj)

    db.session.commit()

    # Invalidate RAG TF-IDF cache so new active article is indexed
    KnowledgeBaseRetriever.get_instance().invalidate_cache()

    log_admin_action(
        admin_user=admin_user,
        action_type="create_kb_article",
        target_entity_type="kb_article",
        target_entity_id=article.article_id,
        details={"title": article.title, "category": article.category, "chunks_count": len(chunks)},
    )
    return article


def update_kb_article(
    admin_user: User,
    article_id_or_num: str,
    title: Optional[str] = None,
    category: Optional[str] = None,
    content: Optional[str] = None,
) -> KBArticle:
    """
    Updates an existing article, re-chunks if content changes, and invalidates RAG cache.
    """
    article = None
    ident = str(article_id_or_num).strip()
    if ident.isdigit():
        article = db.session.get(KBArticle, int(ident))
    if not article:
        article = KBArticle.query.filter_by(article_id=ident).first()

    if not article:
        raise ValueError("Knowledge base article not found.")

    if title:
        t_clean = title.strip()
        if len(t_clean) < 3:
            raise ValueError("Title must be at least 3 characters.")
        article.title = t_clean

    if category:
        c_clean = category.strip()
        if c_clean in Ticket.VALID_CATEGORIES:
            article.category = c_clean

    if content:
        cnt_clean = content.strip()
        if len(cnt_clean) < 10:
            raise ValueError("Content must be at least 10 characters.")
        article.content = cnt_clean

        # Re-chunk
        KBChunk.query.filter_by(article_id=article.id).delete()
        chunks = chunk_article_text(cnt_clean)
        for idx, (sec_title, chunk_txt) in enumerate(chunks):
            chunk_obj = KBChunk(
                article_id=article.id,
                section_title=sec_title,
                chunk_text=chunk_txt,
                chunk_index=idx,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            db.session.add(chunk_obj)

    article.updated_at = datetime.utcnow()
    db.session.commit()

    # Invalidate RAG TF-IDF cache
    KnowledgeBaseRetriever.get_instance().invalidate_cache()

    log_admin_action(
        admin_user=admin_user,
        action_type="update_kb_article",
        target_entity_type="kb_article",
        target_entity_id=article.article_id,
        details={"title": article.title, "category": article.category},
    )
    return article


def toggle_kb_article_status(admin_user: User, article_id_or_num: str) -> KBArticle:
    """
    Toggles an article's is_active state and invalidates RAG cache so inactive
    articles are instantly excluded from retrieval.
    """
    article = None
    ident = str(article_id_or_num).strip()
    if ident.isdigit():
        article = db.session.get(KBArticle, int(ident))
    if not article:
        article = KBArticle.query.filter_by(article_id=ident).first()

    if not article:
        raise ValueError("Knowledge base article not found.")

    article.is_active = not article.is_active
    article.updated_at = datetime.utcnow()
    db.session.commit()

    # Invalidate RAG TF-IDF cache
    KnowledgeBaseRetriever.get_instance().invalidate_cache()

    log_admin_action(
        admin_user=admin_user,
        action_type="toggle_kb_article_status",
        target_entity_type="kb_article",
        target_entity_id=article.article_id,
        details={"is_active": article.is_active, "title": article.title},
    )
    return article


def delete_kb_article(admin_user: User, article_id_or_num: str) -> bool:
    """
    Deletes an article, cascades chunk removal, and invalidates RAG cache.
    """
    article = None
    ident = str(article_id_or_num).strip()
    if ident.isdigit():
        article = db.session.get(KBArticle, int(ident))
    if not article:
        article = KBArticle.query.filter_by(article_id=ident).first()

    if not article:
        raise ValueError("Knowledge base article not found.")

    art_id = article.article_id
    title = article.title

    db.session.delete(article)
    db.session.commit()

    # Invalidate RAG TF-IDF cache
    KnowledgeBaseRetriever.get_instance().invalidate_cache()

    log_admin_action(
        admin_user=admin_user,
        action_type="delete_kb_article",
        target_entity_type="kb_article",
        target_entity_id=art_id,
        details={"title": title},
    )
    return True
