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
