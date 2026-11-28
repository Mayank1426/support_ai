"""
SupportDeskAI - Ticket Message Model
------------------------------------
Represents conversation replies between Customers, Agents, and automated AI.
"""

from datetime import datetime
from app.extensions import db


class TicketMessage(db.Model):
    __tablename__ = "ticket_messages"

    ROLE_CUSTOMER = "customer"
    ROLE_AGENT = "agent"
    ROLE_AI = "ai"
    VALID_ROLES = (ROLE_CUSTOMER, ROLE_AGENT, ROLE_AI)

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)  # Null for automated AI

    sender_role = db.Column(db.String(20), nullable=False)  # customer, agent, ai
    sender_name = db.Column(db.String(120), nullable=False)
    body = db.Column(db.Text, nullable=False)
    is_internal = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    ticket = db.relationship("Ticket", back_populates="messages")
    sender = db.relationship("User", back_populates="sent_messages")

    @property
    def timestamp(self) -> str:
        """Formatted timestamp matching Jinja2 template expectations."""
        return self.created_at.strftime("%b %d, %Y %I:%M %p")

    def __repr__(self) -> str:
        return f"<TicketMessage id={self.id} role={self.sender_role} ticket_id={self.ticket_id}>"
