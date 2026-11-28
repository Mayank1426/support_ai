"""
SupportDeskAI - Portal Placeholders
-----------------------------------
All portals are now fully implemented:
- Customer Portal: app/routes/customer_routes.py
- Agent Portal: app/routes/agent_routes.py
- Admin Portal: app/routes/admin_routes.py
This module is retained for backward compatibility.
"""

from flask import Blueprint

portal_bp = Blueprint("portal", __name__)

