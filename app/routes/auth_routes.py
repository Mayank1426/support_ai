"""
SupportDeskAI - Authentication Routes & RBAC Decorators
-------------------------------------------------------
Implements secure user registration, multi-role login, logout, Google OAuth,
and server-side role-based access control (RBAC).
"""

import logging
from functools import wraps
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from app.config import Config
from app.extensions import oauth
from app.models.user import User
from app.services.auth_service import (
    authenticate_user,
    handle_google_oauth_user,
    is_safe_redirect_url,
    register_customer,
)

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__)


# ==============================================================================
# Role-Based Access Control (RBAC) Decorators
# ==============================================================================

def role_required(*roles):
    """
    Decorator requiring the user to be authenticated, active,
    and possess at least one of the specified roles.
    Returns HTTP 403 Forbidden if unauthorized.
    """
    def decorator(fn):
        @wraps(fn)
        @login_required
        def decorated_view(*args, **kwargs):
            if not current_user.is_authenticated:
                return abort(401)
            if not current_user.is_active:
                return abort(403)
            if current_user.role not in roles:
                return abort(403)
            return fn(*args, **kwargs)
        return decorated_view
    return decorator


admin_required = role_required(User.ROLE_ADMIN)
agent_required = role_required(User.ROLE_AGENT)
customer_required = role_required(User.ROLE_CUSTOMER)


# ==============================================================================
# Authentication Endpoints
# ==============================================================================

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """
    Multi-role login endpoint (Customer, Agent, Admin).
    Verifies that the requested role matches the database-assigned role.
    """
    # If already logged in, redirect to respective authorized portal
    if current_user.is_authenticated:
        if current_user.role == User.ROLE_ADMIN:
            return redirect(url_for("admin_dashboard"))
        if current_user.role == User.ROLE_AGENT:
            return redirect(url_for("agent_dashboard"))
        return redirect(url_for("customer_dashboard"))

    # Determine default portal tab
    role_hint = request.args.get("role", "customer").lower()
    if role_hint not in User.VALID_ROLES:
        role_hint = "customer"

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        selected_role = request.form.get("role", "customer").strip().lower()
        remember_me = bool(request.form.get("remember_me"))

        # Authenticate with database and verify role match
        user, error_msg = authenticate_user(email, password, selected_role)
        if error_msg:
            flash(error_msg, "error")
            return render_template("auth/login.html", selected_role=selected_role, prefill_email=email)

        # Establish authenticated session
        login_user(user, remember=remember_me)

        # Check for safe next redirect
        next_target = request.args.get("next") or request.form.get("next")
        if next_target and is_safe_redirect_url(next_target):
            return redirect(next_target)

        # Redirect to authorized portal dashboard
        if user.role == User.ROLE_ADMIN:
            return redirect(url_for("admin_dashboard"))
        if user.role == User.ROLE_AGENT:
            return redirect(url_for("agent_dashboard"))
        return redirect(url_for("customer_dashboard"))

    return render_template("auth/login.html", selected_role=role_hint)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """
    Customer registration endpoint.
    Public registration is strictly restricted to Customer accounts (Normal tier).
    """
    if current_user.is_authenticated:
        return redirect(url_for("customer_dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        accept_terms = bool(request.form.get("accept_terms"))

        user, errors = register_customer(
            full_name=full_name,
            email=email,
            password=password,
            confirm_password=confirm_password,
            accept_terms=accept_terms,
        )

        if errors:
            for err in errors.values():
                flash(err, "error")
            return render_template(
                "auth/register.html",
                prefill_name=full_name,
                prefill_email=email,
            )

        flash("Your customer account has been created successfully! Please sign in.", "success")
        return redirect(url_for("login", role="customer"))

    return render_template("auth/register.html")


@auth_bp.route("/auth/google", methods=["GET", "POST"])
def google_login():
    """
    Initiates Google OAuth 2.0 authorization for Customer accounts.
    If OAuth is unconfigured, displays a graceful message without crashing.
    """
    if current_user.is_authenticated:
        return redirect(url_for("customer_dashboard"))

    if not Config.is_google_oauth_configured():
        # OAuth credentials not set; present explanatory message safely
        if request.method == "POST":
            flash("Google OAuth credentials are not configured in .env. Please register or sign in with your email and password.", "error")
        return render_template("auth/google_signin.html")

    # OAuth configured: redirect user to Google consent screen
    redirect_uri = url_for("auth.google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@auth_bp.route("/auth/google/callback", methods=["GET"])
def google_callback():
    """
    Google OAuth 2.0 callback endpoint.
    Verifies user identity, enforces customer role, and logs in user.
    """
    if not Config.is_google_oauth_configured():
        flash("Google OAuth is not configured on this server.", "error")
        return redirect(url_for("login", role="customer"))

    # Check for OAuth provider errors or user cancellation
    if request.args.get("error"):
        error_desc = request.args.get("error_description", "Google authorization was cancelled.")
        flash(f"Sign-in failed: {error_desc}", "error")
        return redirect(url_for("login", role="customer"))

    try:
        token = oauth.google.authorize_access_token()
        userinfo = token.get("userinfo")
        if not userinfo:
            userinfo = oauth.google.userinfo()

        user, error_msg = handle_google_oauth_user(userinfo)
        if error_msg:
            flash(error_msg, "error")
            return redirect(url_for("login", role="customer"))

        login_user(user)
        flash(f"Signed in as {user.full_name}.", "success")
        return redirect(url_for("customer_dashboard"))

    except Exception as exc:
        logger.error("OAuth callback exception: %s", exc)
        flash("An error occurred during Google sign-in. Please try again or use your password.", "error")
        return redirect(url_for("login", role="customer"))


@auth_bp.route("/logout")
def logout():
    """Invalidates the authenticated user session."""
    if current_user.is_authenticated:
        logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("index"))
