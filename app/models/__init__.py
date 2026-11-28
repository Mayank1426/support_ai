"""
SupportDeskAI - Database Models Package
---------------------------------------
Exports all SQLAlchemy models for the application.
"""

from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk
from app.models.audit_log import AuditLog
from app.models.ticket_assignment import TicketAssignment

__all__ = [
    "User",
    "Ticket",
    "TicketMessage",
    "KBArticle",
    "KBChunk",
    "AuditLog",
    "TicketAssignment",
]
