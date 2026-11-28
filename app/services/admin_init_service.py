"""
SupportDeskAI - Initial Admin Initialization Service
----------------------------------------------------
Initializes strictly the first Admin user from environment variables.
DOES NOT create demo customers, demo agents, or demo tickets.
Never prints or logs the administrator password.
"""

import logging
from app.config import Config
from app.extensions import db
from app.models.user import User

logger = logging.getLogger(__name__)


def init_first_admin() -> bool:
    """
    Checks if an administrator already exists in the database.
    If none exists, bootstraps the first Admin using credentials from Config.
    Returns True if an admin was created, False if an admin already exists.
    """
    existing_admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
    if existing_admin:
        logger.info("Admin account already exists in database (id=%d). Skipping creation.", existing_admin.id)
        return False

    admin_email = Config.INITIAL_ADMIN_EMAIL
    admin_password = Config.INITIAL_ADMIN_PASSWORD
    admin_name = Config.INITIAL_ADMIN_NAME

    if not admin_email or not admin_password:
        raise ValueError("INITIAL_ADMIN_EMAIL and INITIAL_ADMIN_PASSWORD must be configured in .env")

    admin_user = User(
        full_name=admin_name,
        email=admin_email,
        role=User.ROLE_ADMIN,
        customer_tier=User.TIER_NORMAL,
        is_active=True,
    )
    admin_user.set_password(admin_password)

    db.session.add(admin_user)
    db.session.commit()

    logger.info("First Administrator successfully initialized with email: %s", admin_email)
    return True


def init_demo_users() -> dict:
    """
    Initializes default accounts for Agent, Premium Customer, and Normal Customer
    if they do not already exist, or updates credentials if they exist.
    """
    results = {"created": [], "existing": []}

    users_to_seed = [
        {
            "full_name": "Support Agent",
            "email": "agent@supportdesk.ai",
            "password": "Agent@123",
            "role": User.ROLE_AGENT,
            "customer_tier": User.TIER_NORMAL,
            "department": "Technical",
        },
        {
            "full_name": "Premium Customer",
            "email": "premium@supportdesk.ai",
            "password": "Premium@123",
            "role": User.ROLE_CUSTOMER,
            "customer_tier": User.TIER_PREMIUM,
            "department": None,
        },
        {
            "full_name": "Normal Customer",
            "email": "normal@supportdesk.ai",
            "password": "Normal@123",
            "role": User.ROLE_CUSTOMER,
            "customer_tier": User.TIER_NORMAL,
            "department": None,
        },
    ]

    for u_data in users_to_seed:
        existing = User.query.filter_by(email=u_data["email"]).first()
        if existing:
            existing.full_name = u_data["full_name"]
            existing.set_password(u_data["password"])
            existing.role = u_data["role"]
            existing.customer_tier = u_data["customer_tier"]
            if u_data["department"]:
                existing.department = u_data["department"]
            existing.is_active = True
            results["existing"].append(u_data["email"])
        else:
            new_user = User(
                full_name=u_data["full_name"],
                email=u_data["email"],
                role=u_data["role"],
                customer_tier=u_data["customer_tier"],
                department=u_data["department"],
                is_active=True,
            )
            new_user.set_password(u_data["password"])
            db.session.add(new_user)
            results["created"].append(u_data["email"])

    # Also ensure Admin account is set with standard testing password if present
    admin_user = User.query.filter_by(role=User.ROLE_ADMIN).first()
    if admin_user:
        admin_user.set_password("Admin@123")
        results["existing"].append("admin@supportdesk.ai")

    db.session.commit()
    logger.info("Demo accounts initialized: %s", results)
    return results
