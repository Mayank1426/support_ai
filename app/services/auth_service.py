"""
SupportDeskAI - Authentication Service
--------------------------------------
Encapsulates business logic for customer registration, role-specific authentication,
password strength validation, Google OAuth account handling, and redirect safety.
"""

import re
import urllib.parse
from datetime import datetime
from typing import Dict, Optional, Tuple
from flask import request
from app.extensions import db
from app.models.user import User

# Email regex pattern
EMAIL_REGEX = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def validate_email_format(email: str) -> bool:
    """Validates basic email address structure."""
    if not email or len(email) > 255:
        return False
    return bool(EMAIL_REGEX.match(email.strip()))


def validate_password_strength(password: str) -> Tuple[bool, str]:
    """
    Validates password strength:
    - Minimum 8 characters.
    - Must contain at least one letter and at least one digit.
    """
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if not re.search(r"[A-Za-z]", password):
        return False, "Password must contain at least one letter."
    if not re.search(r"\d", password):
        return False, "Password must contain at least one number."
    return True, ""


def is_safe_redirect_url(target: str) -> bool:
    """
    Ensures a redirect target is a safe local relative URL to prevent open redirect vulnerabilities.
    Rejects external hostnames, scheme changes, and protocol-relative URLs (e.g. //evil.com).
    """
    if not target or not isinstance(target, str):
        return False
    target = target.strip()
    if not target.startswith("/") or target.startswith("//") or target.startswith("/\\"):
        return False
    
    from flask import has_request_context
    if has_request_context():
        try:
            ref_url = urllib.parse.urlsplit(request.host_url)
            test_url = urllib.parse.urlsplit(urllib.parse.urljoin(request.host_url, target))
            return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc
        except Exception:
            pass
    test_url = urllib.parse.urlsplit(target)
    return test_url.netloc == "" and test_url.scheme == ""


def register_customer(
    full_name: str,
    email: str,
    password: str,
    confirm_password: str,
    accept_terms: bool,
) -> Tuple[Optional[User], Dict[str, str]]:
    """
    Registers a new Customer account with strict server-side validation.
    Enforces customer role and normal tier exclusively on the server.
    """
    errors = {}

    name_clean = (full_name or "").strip()
    if len(name_clean) < 2:
        errors["full_name"] = "Full name must be at least 2 characters long."

    email_clean = (email or "").strip().lower()
    if not validate_email_format(email_clean):
        errors["email"] = "Please enter a valid email address."
    else:
        existing = User.query.filter_by(email=email_clean).first()
        if existing:
            errors["email"] = "An account with this email address already exists."

    pwd_valid, pwd_msg = validate_password_strength(password)
    if not pwd_valid:
        errors["password"] = pwd_msg

    if password != confirm_password:
        errors["confirm_password"] = "Passwords do not match."

    if not accept_terms:
        errors["accept_terms"] = "You must accept the terms of service to create an account."

    if errors:
        return None, errors

    # Server-side role assignment: STRICTLY Customer, Normal tier
    user = User(
        full_name=name_clean,
        email=email_clean,
        role=User.ROLE_CUSTOMER,
        customer_tier=User.TIER_NORMAL,
        is_active=True,
    )
    user.set_password(password)

    db.session.add(user)
    db.session.commit()

    return user, {}


def authenticate_user(
    email: str,
    password: str,
    expected_role: str,
) -> Tuple[Optional[User], str]:
    """
    Authenticates user credentials against the database.
    Verifies that the user's actual stored role matches the selected portal role.
    Rejects inactive users and returns generic error messages.
    """
    email_clean = (email or "").strip().lower()
    if not email_clean or not password:
        return None, "Invalid email or password."

    user = User.query.filter_by(email=email_clean).first()
    if not user or not user.check_password(password):
        # Generic message avoids email enumeration
        return None, "Invalid email or password."

    if not user.is_active:
        return None, "This account is inactive. Please contact support."

    # Verify that user has the role required by the portal selector
    role_clean = (expected_role or "").strip().lower()
    if role_clean and user.role != role_clean:
        return None, "Invalid credentials for the selected portal."

    # Update login timestamp
    user.last_login_at = datetime.utcnow()
    db.session.commit()

    return user, ""


def handle_google_oauth_user(userinfo: dict) -> Tuple[Optional[User], str]:
    """
    Processes authenticated Google user information.
    - Requires verified email.
    - Only allows Customer role.
    - Rejects inactive accounts.
    - Safely links or creates new customer accounts.
    """
    if not userinfo:
        return None, "Failed to retrieve user profile from Google."

    email = (userinfo.get("email") or "").strip().lower()
    email_verified = userinfo.get("email_verified", False)
    google_id = str(userinfo.get("sub") or userinfo.get("id") or "").strip()

    if not email or not email_verified:
        return None, "Your Google account does not have a verified email address."

    if not google_id:
        return None, "Missing Google subject identity identifier."

    # Check if a user with this google_id already exists
    user_by_gid = User.query.filter_by(google_id=google_id).first()
    if user_by_gid:
        if not user_by_gid.is_active:
            return None, "Your account has been deactivated. Please contact support."
        if user_by_gid.role != User.ROLE_CUSTOMER:
            return None, "Google sign-in is restricted to customer accounts only."
        user_by_gid.last_login_at = datetime.utcnow()
        db.session.commit()
        return user_by_gid, ""

    # Check if user with this email already exists
    user_by_email = User.query.filter_by(email=email).first()
    if user_by_email:
        if not user_by_email.is_active:
            return None, "Your account has been deactivated. Please contact support."
        if user_by_email.role != User.ROLE_CUSTOMER:
            return None, "Google sign-in cannot be linked to administrative or agent accounts."
        # Safely link Google ID to existing verified customer account
        user_by_email.google_id = google_id
        user_by_email.last_login_at = datetime.utcnow()
        db.session.commit()
        return user_by_email, ""

    # Create new Customer account via Google OAuth
    raw_name = (userinfo.get("name") or "").strip()
    if not raw_name:
        local_part = email.split("@")[0]
        raw_name = local_part.replace(".", " ").replace("_", " ").title()

    new_user = User(
        full_name=raw_name,
        email=email,
        google_id=google_id,
        role=User.ROLE_CUSTOMER,
        customer_tier=User.TIER_NORMAL,
        is_active=True,
        last_login_at=datetime.utcnow(),
    )
    # No plaintext password for OAuth accounts
    new_user.password_hash = None

    db.session.add(new_user)
    db.session.commit()

    return new_user, ""
