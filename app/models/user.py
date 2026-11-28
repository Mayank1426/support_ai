"""
SupportDeskAI - User Model
--------------------------
Handles User authentication, role-based authorization, and tier classification.
Compatible with Flask-Login (UserMixin) and secured with Werkzeug password hashing.
"""

from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from app.extensions import db


class User(UserMixin, db.Model):
    __tablename__ = "users"

    # Valid Role and Tier choices
    ROLE_ADMIN = "admin"
    ROLE_AGENT = "agent"
    ROLE_CUSTOMER = "customer"
    VALID_ROLES = (ROLE_ADMIN, ROLE_AGENT, ROLE_CUSTOMER)

    TIER_NORMAL = "normal"
    TIER_PREMIUM = "premium"
    VALID_TIERS = (TIER_NORMAL, TIER_PREMIUM)

    # Core Identifiers
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, index=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=True)

    # Role & Permissions
    role = db.Column(db.String(20), nullable=False, default=ROLE_CUSTOMER, index=True)
    customer_tier = db.Column(db.String(20), nullable=False, default=TIER_NORMAL, index=True)
    department = db.Column(db.String(50), nullable=True)  # Applicable for Agents (e.g. Technical, Billing)

    # External OAuth
    google_id = db.Column(db.String(100), unique=True, nullable=True, index=True)

    # Account State & Timestamps
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    last_login_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    created_tickets = db.relationship(
        "Ticket",
        foreign_keys="Ticket.customer_id",
        back_populates="customer",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    assigned_tickets = db.relationship(
        "Ticket",
        foreign_keys="Ticket.assigned_agent_id",
        back_populates="assigned_agent",
        lazy="dynamic",
    )
    sent_messages = db.relationship(
        "TicketMessage",
        back_populates="sender",
        lazy="dynamic",
    )

    def __init__(self, **kwargs):
        if "name" in kwargs and "full_name" not in kwargs:
            kwargs["full_name"] = kwargs.pop("name")
        if "customer_tier" not in kwargs or kwargs.get("customer_tier") is None:
            kwargs["customer_tier"] = self.TIER_NORMAL
        if "role" not in kwargs or kwargs.get("role") is None:
            kwargs["role"] = self.ROLE_CUSTOMER
        super().__init__(**kwargs)
        self.validate()

    def validate(self):
        """Validates role and tier constraints."""
        if self.role not in self.VALID_ROLES:
            raise ValueError(f"Invalid role '{self.role}'. Must be one of {self.VALID_ROLES}")
        if self.customer_tier not in self.VALID_TIERS:
            raise ValueError(f"Invalid customer_tier '{self.customer_tier}'. Must be one of {self.VALID_TIERS}")

    def set_password(self, password: str):
        """Hashes password with Werkzeug secure hashing. Plaintext is never stored."""
        if not password or len(password) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Verifies supplied password against stored hash."""
        if not self.password_hash or not password:
            return False
        return check_password_hash(self.password_hash, password)

    # --------------------------------------------------------------------------
    # Template & Helper Properties
    # --------------------------------------------------------------------------
    @property
    def name(self) -> str:
        """Alias for full_name to match Jinja2 templates."""
        return self.full_name

    @name.setter
    def name(self, value: str):
        self.full_name = value

    @property
    def is_premium(self) -> bool:
        """Boolean flag indicating Premium customer status."""
        return self.customer_tier == self.TIER_PREMIUM

    @property
    def is_customer(self) -> bool:
        return self.role == self.ROLE_CUSTOMER

    @property
    def is_agent(self) -> bool:
        return self.role == self.ROLE_AGENT

    @property
    def is_admin(self) -> bool:
        return self.role == self.ROLE_ADMIN

    @property
    def role_label(self) -> str:
        """Human-readable role label for dashboard headers."""
        if self.role == self.ROLE_ADMIN:
            return "Administrator"
        if self.role == self.ROLE_AGENT:
            return "Support Agent"
        return "Customer (Premium)" if self.is_premium else "Customer"

    @property
    def avatar(self) -> str:
        """Returns relative avatar asset path matching portal themes."""
        if self.role == self.ROLE_ADMIN:
            return "images/avatars/admin.svg"
        if self.role == self.ROLE_AGENT:
            return "images/avatars/agent.svg"
        return "images/avatars/customer.svg"

    @property
    def ticket_count(self) -> int:
        """Total tickets count for this user."""
        if self.role == self.ROLE_CUSTOMER:
            return self.created_tickets.count()
        if self.role == self.ROLE_AGENT:
            return self.assigned_tickets.count()
        return 0

    @property
    def joined_at(self) -> str:
        """Formatted join date for admin tables."""
        return self.created_at.strftime("%b %d, %Y")

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email} role={self.role}>"
