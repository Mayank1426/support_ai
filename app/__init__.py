"""
SupportDeskAI - Application Factory
-----------------------------------
Creates and configures the Flask application instance, initializes extensions,
registers Blueprints, configures Authlib Google OAuth, and sets up endpoint aliases.
"""

import os
import click
from pathlib import Path
from flask import Flask
from app.config import config_by_name, Config
from app.extensions import db, migrate, login_manager, csrf, oauth

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = BASE_DIR / "app" / "templates"
STATIC_DIR = BASE_DIR / "app" / "static"


def create_app(config_name: str = None) -> Flask:
    """Application factory for SupportDeskAI."""
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "development")

    app = Flask(
        __name__,
        template_folder=str(TEMPLATE_DIR),
        static_folder=str(STATIC_DIR),
    )

    # Load configuration
    config_class = config_by_name.get(config_name, config_by_name["default"])
    app.config.from_object(config_class)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    oauth.init_app(app)

    # Register Google OAuth with Authlib if credentials are provided
    if Config.is_google_oauth_configured():
        oauth.register(
            name="google",
            client_id=Config.GOOGLE_CLIENT_ID,
            client_secret=Config.GOOGLE_CLIENT_SECRET,
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )

    # User loader for Flask-Login
    from app.models.user import User

    @login_manager.user_loader
    def load_user(user_id):
        try:
            user = db.session.get(User, int(user_id))
            if user and user.is_active:
                return user
            return None
        except (ValueError, TypeError):
            return None

    # Register blueprints & root endpoint aliases
    register_routes(app)

    # Register CLI management commands
    register_commands(app)

    return app


def register_routes(app: Flask):
    """Registers blueprints and ensures endpoint aliases match existing Jinja2 templates."""
    from app.routes.public_routes import public_bp, index, about, help as help_view
    from app.routes.auth_routes import (
        auth_bp,
        login,
        register,
        google_login,
        google_callback,
        logout,
    )
    from app.routes.customer_routes import (
        customer_bp,
        customer_dashboard,
        my_tickets,
        create_ticket,
        customer_ticket_details,
    )
    from app.routes.agent_routes import (
        agent_bp,
        agent_dashboard,
        pending_approvals,
        agent_ticket_details,
        reply_ticket,
    )
    from app.routes.api_routes import api_bp
    from app.routes.admin_routes import (
        admin_bp,
        admin_dashboard,
        manage_users,
        manage_agents,
        create_agent,
        manage_tickets,
        admin_ticket_details,
        manage_knowledge_base,
        admin_audit_logs,
    )
    from app.routes.portal_placeholders import portal_bp

    # Register Blueprints
    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(customer_bp)
    app.register_blueprint(agent_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(portal_bp)

    # Register explicit endpoint aliases expected by existing frontend templates
    root_aliases = [
        ("/", "index", index, ["GET", "POST"]),
        ("/about", "about", about, ["GET"]),
        ("/help", "help", help_view, ["GET"]),
        ("/login", "login", login, ["GET", "POST"]),
        ("/register", "register", register, ["GET", "POST"]),
        ("/auth/google", "google_login", google_login, ["GET", "POST"]),
        ("/auth/google/callback", "google_callback", google_callback, ["GET"]),
        ("/logout", "logout", logout, ["GET"]),
        ("/customer/dashboard", "customer_dashboard", customer_dashboard, ["GET"]),
        ("/customer/tickets", "my_tickets", my_tickets, ["GET"]),
        ("/customer/tickets/new", "create_ticket", create_ticket, ["GET", "POST"]),
        ("/customer/tickets/<ticket_id>", "customer_ticket_details", customer_ticket_details, ["GET", "POST"]),
        ("/agent/dashboard", "agent_dashboard", agent_dashboard, ["GET"]),
        ("/agent/pending-approvals", "pending_approvals", pending_approvals, ["GET"]),
        ("/agent/tickets/<ticket_id>", "agent_ticket_details", agent_ticket_details, ["GET", "POST"]),
        ("/agent/tickets/<ticket_id>/reply", "reply_ticket", reply_ticket, ["GET", "POST"]),
        ("/admin/dashboard", "admin_dashboard", admin_dashboard, ["GET"]),
        ("/admin/users", "manage_users", manage_users, ["GET"]),
        ("/admin/agents", "manage_agents", manage_agents, ["GET"]),
        ("/admin/agents/new", "create_agent", create_agent, ["GET", "POST"]),
        ("/admin/tickets", "manage_tickets", manage_tickets, ["GET"]),
        ("/admin/tickets/<ticket_id>", "admin_ticket_details", admin_ticket_details, ["GET", "POST"]),
        ("/admin/knowledge-base", "manage_knowledge_base", manage_knowledge_base, ["GET"]),
        ("/admin/audit-logs", "admin_audit_logs", admin_audit_logs, ["GET"]),
    ]

    for rule, endpoint, view_func, methods in root_aliases:
        if endpoint not in app.view_functions:
            app.add_url_rule(rule, endpoint=endpoint, view_func=view_func, methods=methods)


def register_commands(app: Flask):
    """Registers custom flask CLI management commands."""

    @app.cli.command("init-db")
    def init_db_command():
        """Creates database tables, runs seed ingestion, and initializes the first admin."""
        from app.services.kb_ingestion_service import ingest_seed_articles
        from app.services.admin_init_service import init_first_admin

        click.echo("Creating database tables...")
        db.create_all()
        click.echo("Database tables created successfully.")

        click.echo("Initializing first Administrator...")
        admin_created = init_first_admin()
        if admin_created:
            click.echo("First Admin account created successfully.")
        else:
            click.echo("Admin account already exists.")

        click.echo("Initializing Agent, Premium Customer, and Normal Customer accounts...")
        from app.services.admin_init_service import init_demo_users
        user_res = init_demo_users()
        click.echo(f"Accounts: {len(user_res['created'])} created, {len(user_res['existing'])} updated.")

        click.echo("Ingesting Knowledge-Base seed articles...")
        kb_results = ingest_seed_articles()
        click.echo(
            f"Knowledge-Base: {kb_results['articles_added']} articles added, "
            f"{kb_results['chunks_added']} chunks created."
        )

    @app.cli.command("seed-kb")
    def seed_kb_command():
        """Ingests or updates knowledge-base seed articles."""
        from app.services.kb_ingestion_service import ingest_seed_articles

        click.echo("Ingesting Knowledge-Base seed articles...")
        kb_results = ingest_seed_articles()
        click.echo(
            f"Knowledge-Base: {kb_results['articles_added']} added, "
            f"{kb_results['articles_skipped']} skipped, "
            f"{kb_results['chunks_added']} chunks created."
        )

    @app.cli.command("create-admin")
    def create_admin_command():
        """Initializes strictly the first admin user from .env."""
        from app.services.admin_init_service import init_first_admin

        click.echo("Initializing first Administrator...")
        admin_created = init_first_admin()
        if admin_created:
            click.echo("First Admin account created successfully.")
        else:
            click.echo("Admin account already exists.")

    @app.cli.command("seed-users")
    def seed_users_command():
        """Creates or resets Agent, Premium Customer, and Normal Customer testing accounts."""
        from app.services.admin_init_service import init_demo_users
        click.echo("Initializing Agent, Premium Customer, and Normal Customer accounts...")
        user_res = init_demo_users()
        click.echo(f"Accounts: {len(user_res['created'])} created, {len(user_res['existing'])} updated.")
