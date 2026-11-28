"""
SupportDeskAI - Routes Package
------------------------------
Exports Blueprints for public pages, authentication, and portals.
"""

from app.routes.public_routes import public_bp
from app.routes.auth_routes import (
    auth_bp,
    role_required,
    admin_required,
    agent_required,
    customer_required,
)
from app.routes.portal_placeholders import portal_bp
from app.routes.customer_routes import customer_bp
from app.routes.agent_routes import agent_bp
from app.routes.admin_routes import admin_bp
from app.routes.api_routes import api_bp

__all__ = [
    "public_bp",
    "auth_bp",
    "portal_bp",
    "customer_bp",
    "agent_bp",
    "admin_bp",
    "api_bp",
    "role_required",
    "admin_required",
    "agent_required",
    "customer_required",
]
