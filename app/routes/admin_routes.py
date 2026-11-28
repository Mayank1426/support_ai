"""
SupportDeskAI - Admin Portal Routes
-----------------------------------
Controllers for administrative functions:
- Dashboard metrics and platform overview
- Support agent provisioning, lifecycle, and workload management
- Customer management and tier adjustments
- System-wide ticket inspection, assignment, and status updates
- Knowledge Base management with RAG cache synchronization
- Administrative activity and audit trail viewer
Strictly protected by @admin_required and server-side RBAC.
"""

import logging
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify
from flask_login import current_user

from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle
from app.routes.auth_routes import admin_required
from app.services.admin_service import (
    get_admin_dashboard_stats,
    get_admin_recent_activity,
    create_agent as service_create_agent,
    get_admin_agents,
    toggle_agent_status,
    reassign_agent_tickets,
    get_admin_customers,
    toggle_customer_tier,
    toggle_customer_status,
    get_admin_tickets,
    assign_ticket,
    update_ticket_status_admin,
    get_admin_articles,
    create_kb_article,
    update_kb_article,
    toggle_kb_article_status,
    delete_kb_article,
    get_audit_logs,
)

logger = logging.getLogger(__name__)

admin_bp = Blueprint("admin", __name__)


# ------------------------------------------------------------------------------
# 1. Admin Dashboard
# ------------------------------------------------------------------------------
@admin_bp.route("/admin/dashboard", methods=["GET"])
@admin_required
def admin_dashboard():
    """Renders the central admin control dashboard with live platform metrics."""
    stats = get_admin_dashboard_stats()
    activity = get_admin_recent_activity(limit=5)

    # Calculate real category distribution for the dashboard progress bars
    total_tickets = stats.get("total_tickets", 0)
    category_counts = {}
    for cat in Ticket.VALID_CATEGORIES:
        category_counts[cat] = Ticket.query.filter_by(category=cat).count()

    category_percentages = {}
    for cat, count in category_counts.items():
        pct = round((count / total_tickets * 100), 1) if total_tickets > 0 else 0
        category_percentages[cat] = pct

    return render_template(
        "admin/dashboard.html",
        current_user=current_user,
        stats=stats,
        recent_users=activity.get("recent_users", []),
        recent_agents=activity.get("recent_agents", []),
        recent_tickets=activity.get("recent_tickets", []),
        recent_audit=activity.get("recent_audit", []),
        category_percentages=category_percentages,
    )


# ------------------------------------------------------------------------------
# 2. Customer Management
# ------------------------------------------------------------------------------
@admin_bp.route("/admin/users", methods=["GET"])
@admin_required
def manage_users():
    """Renders the Customer Management view."""
    search = request.args.get("search")
    tier = request.args.get("tier")
    status = request.args.get("status")

    customers = get_admin_customers(search=search, tier=tier, status=status)
    return render_template(
        "admin/manage_users.html",
        current_user=current_user,
        users=customers,
    )


@admin_bp.route("/admin/users/<int:user_id>/toggle-tier", methods=["POST"])
@admin_required
def toggle_user_tier_route(user_id):
    """Toggles a customer's tier between Normal and Premium."""
    try:
        updated = toggle_customer_tier(current_user, user_id)
        tier_label = "Premium" if updated.customer_tier == User.TIER_PREMIUM else "Normal"
        flash(f"Customer {updated.full_name} is now on the {tier_label} tier.", "success")
    except ValueError as ve:
        flash(str(ve), "danger")
    except Exception as exc:
        logger.error("Failed to toggle customer tier: %s", exc)
        flash("Could not update customer tier.", "danger")

    return redirect(request.referrer or url_for("manage_users"))


@admin_bp.route("/admin/users/<int:user_id>/toggle-status", methods=["POST"])
@admin_required
def toggle_user_status_route(user_id):
    """Activates or deactivates a customer account."""
    try:
        updated = toggle_customer_status(current_user, user_id)
        status_label = "activated" if updated.is_active else "deactivated"
        flash(f"Customer account {updated.email} has been {status_label}.", "info")
    except ValueError as ve:
        flash(str(ve), "danger")
    except Exception as exc:
        logger.error("Failed to toggle customer status: %s", exc)
        flash("Could not update account status.", "danger")

    return redirect(request.referrer or url_for("manage_users"))


# ------------------------------------------------------------------------------
# 3. Agent Management
# ------------------------------------------------------------------------------
@admin_bp.route("/admin/agents", methods=["GET"])
@admin_required
def manage_agents():
    """Renders the Agent Management list."""
    search = request.args.get("search")
    status = request.args.get("status")

    agents = get_admin_agents(search=search, status=status)
    return render_template(
        "admin/manage_agents.html",
        current_user=current_user,
        agents=agents,
    )


@admin_bp.route("/admin/agents/new", methods=["GET", "POST"])
@admin_required
def create_agent():
    """Provision a new support agent."""
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        department = request.form.get("department", "General").strip()
        is_active = request.form.get("is_active") in ("1", "true", "on", "checked", True)

        try:
            agent = service_create_agent(
                admin_user=current_user,
                full_name=full_name,
                email=email,
                password=password,
                department=department,
                is_active=is_active,
            )
            flash(f"Agent account for {agent.full_name} ({agent.email}) created successfully.", "success")
            return redirect(url_for("manage_agents"))
        except ValueError as ve:
            flash(str(ve), "danger")
        except Exception as exc:
            logger.error("Failed to create agent: %s", exc)
            flash("Error creating agent account. Please check inputs and try again.", "danger")

    return render_template("admin/create_agent.html", current_user=current_user)


@admin_bp.route("/admin/agents/<int:agent_id>/toggle-status", methods=["POST"])
@admin_required
def toggle_agent_status_route(agent_id):
    """Toggles an agent's active state."""
    try:
        updated = toggle_agent_status(current_user, agent_id)
        status_label = "activated" if updated.is_active else "deactivated"
        flash(f"Agent {updated.full_name} has been {status_label}.", "info")
    except ValueError as ve:
        flash(str(ve), "danger")
    except Exception as exc:
        logger.error("Failed to toggle agent status: %s", exc)
        flash("Could not update agent status.", "danger")

    return redirect(request.referrer or url_for("manage_agents"))


@admin_bp.route("/admin/agents/<int:agent_id>/reassign", methods=["POST"])
@admin_required
def reassign_agent_tickets_route(agent_id):
    """Bulk reassigns active tickets from an agent."""
    to_agent_id = request.form.get("to_agent_id")
    to_id = int(to_agent_id) if to_agent_id and to_agent_id.isdigit() else None
    reason = request.form.get("reason", "Administrative reassignment")

    try:
        count = reassign_agent_tickets(current_user, agent_id, to_id, reason=reason)
        flash(f"Successfully reassigned {count} active ticket(s).", "success")
    except ValueError as ve:
        flash(str(ve), "danger")
    except Exception as exc:
        logger.error("Failed to bulk reassign tickets: %s", exc)
        flash("Could not reassign tickets.", "danger")

    return redirect(request.referrer or url_for("manage_agents"))


# ------------------------------------------------------------------------------
# 4. Ticket Management & Assignment
# ------------------------------------------------------------------------------
@admin_bp.route("/admin/tickets", methods=["GET"])
@admin_required
def manage_tickets():
    """Renders the comprehensive system-wide ticket list."""
    status = request.args.get("status")
    category = request.args.get("category")
    priority = request.args.get("priority")
    tier = request.args.get("tier")
    agent_id = request.args.get("agent_id")
    sla = request.args.get("sla")
    search = request.args.get("search")
    sort_by = request.args.get("sort", "newest")

    tickets = get_admin_tickets(
        search=search,
        status=status,
        category=category,
        priority=priority,
        tier=tier,
        agent_id=agent_id,
        sla=sla,
        sort_by=sort_by,
    )
    agents = User.query.filter_by(role=User.ROLE_AGENT, is_active=True).order_by(User.full_name.asc()).all()

    return render_template(
        "admin/manage_tickets.html",
        current_user=current_user,
        tickets=tickets,
        agents=agents,
        current_filters={
            "status": status or "all",
            "category": category or "all",
            "priority": priority or "all",
            "tier": tier or "all",
            "agent_id": str(agent_id or "all"),
            "sla": sla or "all",
            "search": search or "",
            "sort": sort_by,
        },
    )


@admin_bp.route("/admin/tickets/<ticket_id>", methods=["GET", "POST"])
@admin_required
def admin_ticket_details(ticket_id):
    """Inspects complete ticket details including full conversation, notes, and AI metrics."""
    ident_str = str(ticket_id).strip()
    ticket = None
    if ident_str.isdigit():
        ticket = Ticket.query.filter_by(id=int(ident_str)).first()
    if not ticket:
        ticket = Ticket.query.filter_by(ticket_number=ident_str).first()

    if not ticket:
        abort(404)

    if request.method == "POST":
        action = request.form.get("action", "").strip()

        try:
            if action == "assign":
                new_agent_id = request.form.get("agent_id")
                target_id = int(new_agent_id) if new_agent_id and new_agent_id.isdigit() else None
                reason = request.form.get("reason", "Admin assignment")
                assign_ticket(current_user, ticket.id, target_id, reason=reason)
                flash(f"Ticket #{ticket.ticket_number} assigned successfully.", "success")
                return redirect(url_for("admin_ticket_details", ticket_id=ticket.id))

            elif action == "status":
                new_status = request.form.get("status", "").strip()
                update_ticket_status_admin(current_user, ticket.id, new_status)
                flash(f"Ticket #{ticket.ticket_number} status updated to {new_status}.", "success")
                return redirect(url_for("admin_ticket_details", ticket_id=ticket.id))

        except ValueError as ve:
            flash(str(ve), "danger")
        except Exception as exc:
            logger.error("Admin ticket action failed: %s", exc)
            flash("Operation failed. Please try again.", "danger")

    agents = User.query.filter_by(role=User.ROLE_AGENT, is_active=True).order_by(User.full_name.asc()).all()
    assignments = ticket.assignment_history.all() if hasattr(ticket, "assignment_history") else []

    return render_template(
        "admin/ticket_details.html",
        current_user=current_user,
        ticket=ticket,
        agents=agents,
        assignments=assignments,
    )


# ------------------------------------------------------------------------------
# 5. Knowledge Base Management
# ------------------------------------------------------------------------------
@admin_bp.route("/admin/knowledge-base", methods=["GET"])
@admin_required
def manage_knowledge_base():
    """Knowledge base article management view."""
    search = request.args.get("search")
    category = request.args.get("category")
    is_active_param = request.args.get("is_active")
    is_act = None
    if is_active_param in ("1", "true", "True"):
        is_act = True
    elif is_active_param in ("0", "false", "False"):
        is_act = False

    articles = get_admin_articles(search=search, category=category, is_active=is_act)
    return render_template(
        "admin/knowledge_base.html",
        current_user=current_user,
        articles=articles,
        categories=Ticket.VALID_CATEGORIES,
    )


@admin_bp.route("/admin/knowledge-base/new", methods=["GET", "POST"])
@admin_required
def admin_create_article():
    """Authors a new knowledge base article."""
    if request.method == "POST":
        article_id = request.form.get("article_id", "").strip()
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "General").strip()
        content = request.form.get("content", "").strip()
        is_active = request.form.get("is_active") in ("1", "true", "on", "checked", True)

        try:
            art = create_kb_article(
                admin_user=current_user,
                article_id=article_id,
                title=title,
                category=category,
                content=content,
                is_active=is_active,
            )
            flash(f"Article '{art.title}' ({art.article_id}) published successfully.", "success")
            return redirect(url_for("manage_knowledge_base"))
        except ValueError as ve:
            flash(str(ve), "danger")
        except Exception as exc:
            logger.error("Failed to create KB article: %s", exc)
            flash("Could not create article.", "danger")

    return render_template("admin/article_form.html", current_user=current_user, article=None, categories=Ticket.VALID_CATEGORIES)


@admin_bp.route("/admin/knowledge-base/<article_id>", methods=["GET", "POST"])
@admin_required
def admin_edit_article(article_id):
    """Edits an existing knowledge base article."""
    art = KBArticle.query.filter_by(article_id=str(article_id).strip()).first()
    if not art and str(article_id).isdigit():
        art = KBArticle.query.filter_by(id=int(article_id)).first()

    if not art:
        abort(404)

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        content = request.form.get("content", "").strip()

        try:
            updated = update_kb_article(
                admin_user=current_user,
                article_id_or_num=art.article_id,
                title=title,
                category=category,
                content=content,
            )
            flash(f"Article '{updated.title}' updated successfully.", "success")
            return redirect(url_for("manage_knowledge_base"))
        except ValueError as ve:
            flash(str(ve), "danger")
        except Exception as exc:
            logger.error("Failed to update article: %s", exc)
            flash("Could not update article.", "danger")

    return render_template("admin/article_form.html", current_user=current_user, article=art, categories=Ticket.VALID_CATEGORIES)


@admin_bp.route("/admin/knowledge-base/<article_id>/toggle-status", methods=["POST"])
@admin_required
def admin_toggle_article_status(article_id):
    """Activates or deactivates an article."""
    try:
        updated = toggle_kb_article_status(current_user, article_id)
        status_label = "activated" if updated.is_active else "deactivated"
        flash(f"Article '{updated.title}' has been {status_label}.", "info")
    except ValueError as ve:
        flash(str(ve), "danger")
    except Exception as exc:
        logger.error("Failed to toggle article status: %s", exc)
        flash("Could not update article status.", "danger")

    return redirect(request.referrer or url_for("manage_knowledge_base"))


@admin_bp.route("/admin/knowledge-base/<article_id>/delete", methods=["POST"])
@admin_required
def admin_delete_article(article_id):
    """Deletes an article."""
    try:
        delete_kb_article(current_user, article_id)
        flash(f"Article {article_id} deleted successfully.", "success")
    except ValueError as ve:
        flash(str(ve), "danger")
    except Exception as exc:
        logger.error("Failed to delete article: %s", exc)
        flash("Could not delete article.", "danger")

    return redirect(url_for("manage_knowledge_base"))


# ------------------------------------------------------------------------------
# 6. Audit Logs
# ------------------------------------------------------------------------------
@admin_bp.route("/admin/audit-logs", methods=["GET"])
@admin_required
def admin_audit_logs():
    """Displays administrative audit log history."""
    action_type = request.args.get("action_type")
    entity_type = request.args.get("entity_type")
    logs = get_audit_logs(action_type=action_type, target_entity_type=entity_type, limit=200)

    return render_template(
        "admin/audit_logs.html",
        current_user=current_user,
        logs=logs,
        action_type=action_type or "all",
        entity_type=entity_type or "all",
    )
