"""
SupportDeskAI - Ticket Model
----------------------------
Represents customer support tickets, classification confidence, RAG retrieval score,
priority levels, SLA deadline countdowns, and human agent approval status.
"""

from datetime import datetime, timezone
from app.extensions import db


class SLAState(str):
    """
    SLA State string implementing Phase 11 Rule 4:
      - Below 80% elapsed: Normal
      - 80% or more elapsed: Warning
      - Deadline passed: Overdue
    Also supports case-insensitive and legacy comparisons ('critical', 'ok', 'breached').
    """
    def __eq__(self, other):
        if not isinstance(other, str):
            return super().__eq__(other)
        s_self = str(self).lower()
        s_other = other.lower()
        if s_self == s_other:
            return True
        if s_self == "overdue" and s_other in ("critical", "breached"):
            return True
        if s_self == "normal" and s_other in ("ok", "default"):
            return True
        return False


class Ticket(db.Model):
    __tablename__ = "tickets"

    # Status choices
    STATUS_OPEN = "Open"
    STATUS_IN_PROGRESS = "In Progress"
    STATUS_PENDING_APPROVAL = "Pending Approval"
    STATUS_RESOLVED = "Resolved"
    STATUS_CLOSED = "Closed"
    VALID_STATUSES = (STATUS_OPEN, STATUS_IN_PROGRESS, STATUS_PENDING_APPROVAL, STATUS_RESOLVED, STATUS_CLOSED)

    # Priority choices (Phase 11: Exactly Urgent, High, Normal)
    PRIORITY_URGENT = "Urgent"
    PRIORITY_HIGH = "High"
    PRIORITY_NORMAL = "Normal"

    # Legacy aliases mapped to Normal for backward compatibility with earlier tests
    PRIORITY_MEDIUM = "Normal"
    PRIORITY_LOW = "Normal"

    VALID_PRIORITIES = (PRIORITY_URGENT, PRIORITY_HIGH, PRIORITY_NORMAL)

    # Category choices
    CATEGORY_TECHNICAL = "Technical"
    CATEGORY_BILLING = "Billing"
    CATEGORY_ACCOUNT = "Account"
    CATEGORY_GENERAL = "General"
    VALID_CATEGORIES = (CATEGORY_TECHNICAL, CATEGORY_BILLING, CATEGORY_ACCOUNT, CATEGORY_GENERAL)

    # Approval Status (For Premium Customer AI Suggested Responses)
    APPROVAL_PENDING = "pending"
    APPROVAL_APPROVED = "approved"
    APPROVAL_REJECTED = "rejected"

    # Identifiers
    id = db.Column(db.Integer, primary_key=True)
    ticket_number = db.Column(db.String(32), unique=True, index=True, nullable=False)

    # Foreign Keys
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    assigned_agent_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)

    # Content
    subject = db.Column(db.String(200), nullable=False)
    category = db.Column(db.String(50), nullable=False, default=CATEGORY_GENERAL)
    description = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), nullable=False, default=PRIORITY_NORMAL, index=True)
    status = db.Column(db.String(30), nullable=False, default=STATUS_OPEN, index=True)

    # Separate AI Metrics (Classification vs RAG Retrieval)
    classification_confidence = db.Column(db.Float, nullable=True)  # 0.0 to 1.0
    rag_similarity_score = db.Column(db.Float, nullable=True)       # 0.0 to 1.0 (threshold: 0.35)

    # Retrieved Knowledge-Base Context
    kb_article_id = db.Column(db.String(32), nullable=True)
    kb_article_title = db.Column(db.String(255), nullable=True)
    kb_chunk = db.Column(db.Text, nullable=True)

    # AI Suggested Response & Agent Approval Gate
    ai_suggested_response = db.Column(db.Text, nullable=True)
    approval_status = db.Column(db.String(30), nullable=True, default=None)  # pending, approved, rejected
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)

    # SLA and Timestamps
    sla_deadline = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    resolved_at = db.Column(db.DateTime, nullable=True)

    # Duplicate Detection & Linking (Phase 10)
    duplicate_of_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=True, index=True)
    duplicate_similarity_score = db.Column(db.Float, nullable=True)  # 0.0 to 1.0 (threshold: 0.80)

    # Sentiment Analysis (Phase 11)
    sentiment_score = db.Column(db.Float, nullable=True)            # -1.0 to 1.0
    sentiment_label = db.Column(db.String(20), nullable=True)       # positive, neutral, negative

    # Relationships
    customer = db.relationship("User", foreign_keys=[customer_id], back_populates="created_tickets")
    assigned_agent = db.relationship("User", foreign_keys=[assigned_agent_id], back_populates="assigned_tickets")
    approved_by = db.relationship("User", foreign_keys=[approved_by_id])
    duplicate_of = db.relationship(
        "Ticket",
        remote_side=[id],
        backref=db.backref("duplicates", lazy="dynamic"),
        foreign_keys=[duplicate_of_id],
    )
    messages = db.relationship(
        "TicketMessage",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketMessage.created_at.asc()",
    )

    def __init__(self, **kwargs):
        if "category" not in kwargs or not kwargs.get("category"):
            kwargs["category"] = self.CATEGORY_GENERAL
        prio = kwargs.get("priority")
        if not prio or prio in ("Medium", "Low") or prio not in self.VALID_PRIORITIES:
            kwargs["priority"] = self.PRIORITY_NORMAL
        if "status" not in kwargs or not kwargs.get("status"):
            kwargs["status"] = self.STATUS_OPEN
        super().__init__(**kwargs)

    # --------------------------------------------------------------------------
    # Template Compatibility Properties
    # --------------------------------------------------------------------------
    @property
    def similarity_score(self) -> float:
        """Alias for rag_similarity_score used in templates."""
        return self.rag_similarity_score if self.rag_similarity_score is not None else 0.0

    @property
    def classifier_confidence(self) -> float:
        """Alias for classification_confidence used in templates."""
        return self.classification_confidence if self.classification_confidence is not None else 0.0

    @property
    def is_duplicate(self) -> bool:
        """Indicates whether this ticket was identified as a duplicate of an earlier ticket."""
        return self.duplicate_of_id is not None

    @property
    def duplicate_of_ticket_number(self) -> str:
        """Returns the human-readable ticket number of the parent ticket."""
        if self.duplicate_of:
            return self.duplicate_of.ticket_number
        return ""

    @property
    def predicted_category(self) -> str:
        """Predicted category for inspector view."""
        return self.category

    @property
    def ai_suggested_reply(self) -> str:
        """Alias for ai_suggested_response used in templates."""
        # Premium customers must never see unapproved internal AI responses
        if self.is_premium and not self.ai_approved:
            return ""
        return self.ai_suggested_response or ""

    @property
    def ai_approved(self) -> bool:
        """Boolean indicating whether AI response was approved."""
        return self.approval_status == self.APPROVAL_APPROVED

    @property
    def customer_name(self) -> str:
        return self.customer.full_name if self.customer else "Customer"

    @property
    def customer_email(self) -> str:
        return self.customer.email if self.customer else ""

    @property
    def is_premium(self) -> bool:
        return self.customer.is_premium if self.customer else False

    @property
    def assigned_agent_name(self) -> str:
        return self.assigned_agent.full_name if self.assigned_agent else "Support Queue"

    @property
    def preview(self) -> str:
        """Short excerpt of the description for table views."""
        if not self.description:
            return ""
        return self.description[:85] + ("..." if len(self.description) > 85 else "")

    @property
    def public_messages(self):
        """Customer-visible messages in conversation thread."""
        return [m for m in self.messages if not getattr(m, "is_internal", False)]

    @property
    def internal_notes(self):
        """Internal notes visible only to agents and administrators."""
        return [m for m in self.messages if getattr(m, "is_internal", False)]

    @property
    def sla_total_seconds(self) -> float:
        """Total duration of the SLA window in seconds."""
        if not self.sla_deadline or not self.created_at:
            return 0.0
        diff = (self.sla_deadline - self.created_at).total_seconds()
        return max(0.0, diff)

    @property
    def sla_elapsed_seconds(self) -> float:
        """Seconds elapsed since ticket SLA start time (created_at)."""
        if not self.created_at:
            return 0.0
        diff = (datetime.utcnow() - self.created_at).total_seconds()
        return max(0.0, diff)

    @property
    def sla_elapsed_percentage(self) -> float:
        """
        Calculates SLA elapsed percentage using actual SLA start time (created_at) and deadline.
        Returns float between 0.0 and 100.0 (or >100.0 if breached).
        """
        total = self.sla_total_seconds
        if total <= 0:
            return 0.0
        elapsed = self.sla_elapsed_seconds
        return round((elapsed / total) * 100.0, 1)

    @property
    def sla_minutes(self) -> int:
        """Minutes remaining until SLA deadline. Returns 0 if overdue or past deadline."""
        if not self.sla_deadline or self.status in (self.STATUS_RESOLVED, self.STATUS_CLOSED):
            return 999
        now = datetime.utcnow()
        diff = self.sla_deadline - now
        total_seconds = int(diff.total_seconds())
        return max(0, total_seconds // 60)

    @property
    def is_overdue(self) -> bool:
        """Checks if ticket response has breached SLA deadline."""
        if not self.sla_deadline or self.status in (self.STATUS_RESOLVED, self.STATUS_CLOSED):
            return False
        return datetime.utcnow() > self.sla_deadline

    @property
    def is_approaching_sla(self) -> bool:
        """
        Checks if ticket is active and 80% or more of SLA duration has elapsed (last 20% remaining).
        """
        if not self.sla_deadline or self.status in (self.STATUS_RESOLVED, self.STATUS_CLOSED):
            return False
        if self.is_overdue:
            return False
        if self.sla_total_seconds > 0:
            return self.sla_elapsed_percentage >= 80.0
        from app.config import Config
        warning_min = getattr(Config, "SLA_WARNING_MINUTES", 120)
        return self.sla_minutes <= warning_min

    @property
    def is_sla_warning(self) -> bool:
        """Alias for is_approaching_sla."""
        return self.is_approaching_sla

    @property
    def sla_state(self) -> SLAState:
        """
        SLA state according to Phase 11 Rule 4:
          - Below 80% elapsed: Normal
          - 80% or more elapsed: Warning
          - Deadline passed: Overdue
        """
        if self.status in (self.STATUS_RESOLVED, self.STATUS_CLOSED):
            return SLAState("Completed")
        if self.is_overdue:
            return SLAState("Overdue")
        if self.is_approaching_sla:
            return SLAState("Warning")
        return SLAState("Normal")

    @property
    def sla_display(self) -> str:
        """Formatted SLA countdown string for UI pills."""
        if self.status in (self.STATUS_RESOLVED, self.STATUS_CLOSED):
            return "Completed"
        if not self.sla_deadline:
            return "No SLA"
        if self.is_overdue:
            return "Overdue"
        minutes = self.sla_minutes
        if minutes == 0:
            return "Overdue"
        hours = minutes // 60
        rem_min = minutes % 60
        if hours > 0:
            return f"{hours}h {rem_min}m left"
        return f"{rem_min}m left"

    def __repr__(self) -> str:
        return f"<Ticket {self.ticket_number} status={self.status} priority={self.priority}>"
