"""
SupportDeskAI - Audit Log Model
-------------------------------
Records administrative activity for compliance, audit trails, and security monitoring.
Stores acting administrator, action type, target entity, timestamp, and non-sensitive details.
Sensitive authentication data (passwords, tokens, API keys) must NEVER be recorded here.
"""

from datetime import datetime
from app.extensions import db


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action_type = db.Column(db.String(64), nullable=False, index=True)
    target_entity_type = db.Column(db.String(64), nullable=False, index=True)
    target_entity_id = db.Column(db.String(64), nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    # Relationships
    admin = db.relationship("User", foreign_keys=[admin_id], backref=db.backref("audit_logs", lazy="dynamic"))

    def __repr__(self) -> str:
        return f"<AuditLog id={self.id} action={self.action_type} target={self.target_entity_type}:{self.target_entity_id}>"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "admin_id": self.admin_id,
            "admin_email": self.admin.email if self.admin else "System",
            "admin_name": self.admin.full_name if self.admin else "System",
            "action_type": self.action_type,
            "target_entity_type": self.target_entity_type,
            "target_entity_id": self.target_entity_id,
            "details": self.details,
            "created_at": self.created_at.strftime("%b %d, %Y %I:%M %p") if self.created_at else None,
        }
