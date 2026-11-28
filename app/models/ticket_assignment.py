"""
SupportDeskAI - Ticket Assignment History Model
-----------------------------------------------
Maintains a historical record of all ticket assignments and reassignments performed
by administrators or agents, including timestamps, previous/new agents, and reasons.
"""

from datetime import datetime
from app.extensions import db


class TicketAssignment(db.Model):
    __tablename__ = "ticket_assignments"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_agent_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    new_agent_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reason = db.Column(db.String(255), nullable=True)
    assigned_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    # Relationships
    ticket = db.relationship(
        "Ticket",
        backref=db.backref("assignment_history", lazy="dynamic", cascade="all, delete-orphan", order_by="TicketAssignment.assigned_at.desc()"),
        foreign_keys=[ticket_id],
    )
    previous_agent = db.relationship("User", foreign_keys=[previous_agent_id])
    new_agent = db.relationship("User", foreign_keys=[new_agent_id])
    admin = db.relationship("User", foreign_keys=[admin_id])

    def __repr__(self) -> str:
        return f"<TicketAssignment id={self.id} ticket_id={self.ticket_id} {self.previous_agent_id}->{self.new_agent_id}>"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ticket_id": self.ticket_id,
            "previous_agent_id": self.previous_agent_id,
            "previous_agent_name": self.previous_agent.full_name if self.previous_agent else "Unassigned",
            "new_agent_id": self.new_agent_id,
            "new_agent_name": self.new_agent.full_name if self.new_agent else "Unassigned",
            "admin_id": self.admin_id,
            "admin_name": self.admin.full_name if self.admin else "System",
            "reason": self.reason,
            "assigned_at": self.assigned_at.strftime("%b %d, %Y %I:%M %p") if self.assigned_at else None,
        }
