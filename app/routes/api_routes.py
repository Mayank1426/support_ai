"""
SupportDeskAI - Customer API Endpoints
--------------------------------------
RESTful JSON APIs for customer ticket management.
Follows consistent JSON response structure:
{ "success": True/False, "data": ..., "error": ... }
Enforces role-based access control, CSRF validation, and customer ownership.
Never exposes internal AI suggestions or reasoning to customer clients.
"""

import logging
from flask import Blueprint, jsonify, request
from flask_login import current_user
from app.extensions import db
from app.models.ticket import Ticket
from app.routes.auth_routes import customer_required, agent_required, admin_required
from app.services.admin_service import (
    get_admin_dashboard_stats,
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
from app.services.ticket_service import (
    create_customer_ticket,
    get_customer_tickets,
    get_customer_dashboard_stats,
    get_customer_ticket_by_id_or_number,
    add_customer_reply,
    close_customer_ticket,
    get_agent_dashboard_stats,
    get_agent_tickets,
    get_agent_ticket_by_id_or_number,
    add_agent_reply,
    add_agent_internal_note,
    approve_premium_suggestion,
    reject_premium_suggestion,
    claim_agent_ticket,
    update_agent_ticket_status,
)

logger = logging.getLogger(__name__)

api_bp = Blueprint("api", __name__, url_prefix="/api")


def serialize_customer_ticket(ticket: Ticket) -> dict:
    """
    Serializes a ticket safely for customer consumption.
    CRITICAL: Never exposes ai_suggested_response, classification_confidence,
    rag_similarity_score, or kb_chunk to the customer.
    """
    return {
        "id": ticket.id,
        "ticket_number": ticket.ticket_number,
        "subject": ticket.subject,
        "category": ticket.category,
        "priority": ticket.priority,
        "status": ticket.status,
        "created_at": ticket.created_at.strftime("%b %d, %Y %I:%M %p") if ticket.created_at else None,
        "updated_at": ticket.updated_at.strftime("%b %d, %Y %I:%M %p") if ticket.updated_at else None,
        "description": ticket.description,
        "preview": ticket.preview,
        "messages": [
            {
                "id": msg.id,
                "sender_role": msg.sender_role,
                "sender_name": msg.sender_name,
                "body": msg.body,
                "timestamp": msg.timestamp,
            }
            for msg in ticket.messages
            if not getattr(msg, "is_internal", False)
        ],
    }


@api_bp.route("/customer/stats", methods=["GET"])
@customer_required
def api_customer_stats():
    """Returns dashboard statistics for the authenticated customer."""
    stats = get_customer_dashboard_stats(current_user.id)
    return jsonify({"success": True, "stats": stats}), 200


@api_bp.route("/customer/tickets", methods=["GET"])
@customer_required
def api_list_tickets():
    """Returns tickets belonging to the authenticated customer."""
    status = request.args.get("status")
    category = request.args.get("category")
    priority = request.args.get("priority")
    search = request.args.get("search")

    tickets = get_customer_tickets(
        customer_id=current_user.id,
        status=status,
        category=category,
        priority=priority,
        search=search,
    )
    serialized = [serialize_customer_ticket(t) for t in tickets]
    return jsonify({"success": True, "tickets": serialized, "count": len(serialized)}), 200


@api_bp.route("/customer/tickets", methods=["POST"])
@customer_required
def api_create_ticket():
    """Creates a new ticket for the authenticated customer."""
    data = request.get_json(silent=True) or request.form.to_dict()

    subject = data.get("subject", "").strip()
    description = data.get("description", "").strip()
    category = data.get("category", Ticket.CATEGORY_GENERAL).strip()
    priority = data.get("priority", Ticket.PRIORITY_NORMAL).strip()

    # Reject client-supplied customer_id overrides
    if "customer_id" in data and str(data["customer_id"]) != str(current_user.id):
        logger.warning("Client tried to supply customer_id %s; using session %d", data["customer_id"], current_user.id)

    try:
        ticket, ai_res = create_customer_ticket(
            customer_id=current_user.id,
            subject=subject,
            description=description,
            category=category,
            priority=priority,
        )
        return jsonify({
            "success": True,
            "message": "Ticket created successfully.",
            "ticket": serialize_customer_ticket(ticket),
        }), 201
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API ticket creation failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/customer/tickets/<ticket_id>", methods=["GET"])
@customer_required
def api_get_ticket(ticket_id):
    """Fetches details of a specific ticket owned by the authenticated customer."""
    ticket = get_customer_ticket_by_id_or_number(ticket_id, current_user.id)
    if not ticket:
        # Check if it belongs to someone else -> 403, otherwise 404
        ident_str = str(ticket_id).strip()
        other = None
        if ident_str.isdigit():
            other = Ticket.query.filter_by(id=int(ident_str)).first()
        if not other:
            other = Ticket.query.filter_by(ticket_number=ident_str).first()

        if other and other.customer_id != current_user.id:
            return jsonify({"success": False, "error": "Access denied."}), 403
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    return jsonify({"success": True, "ticket": serialize_customer_ticket(ticket)}), 200


@api_bp.route("/customer/tickets/<ticket_id>/reply", methods=["POST"])
@customer_required
def api_reply_ticket(ticket_id):
    """Adds a customer reply to a ticket."""
    ticket = get_customer_ticket_by_id_or_number(ticket_id, current_user.id)
    if not ticket:
        return jsonify({"success": False, "error": "Ticket not found or access denied."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    body = data.get("reply_body", data.get("body", "")).strip()

    try:
        msg = add_customer_reply(ticket, current_user, body)
        return jsonify({
            "success": True,
            "message": "Reply sent successfully.",
            "reply": {
                "id": msg.id,
                "sender_name": msg.sender_name,
                "sender_role": msg.sender_role,
                "body": msg.body,
                "timestamp": msg.timestamp,
            },
        }), 201
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API reply failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/customer/tickets/<ticket_id>/close", methods=["POST"])
@customer_required
def api_close_ticket(ticket_id):
    """Closes an open ticket."""
    ticket = get_customer_ticket_by_id_or_number(ticket_id, current_user.id)
    if not ticket:
        return jsonify({"success": False, "error": "Ticket not found or access denied."}), 404

    try:
        closed = close_customer_ticket(ticket, current_user)
        return jsonify({
            "success": True,
            "message": f"Ticket #{closed.ticket_number} marked as closed.",
            "status": closed.status,
        }), 200
    except PermissionError as pe:
        return jsonify({"success": False, "error": str(pe)}), 403
    except Exception as exc:
        logger.error("API close failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


# ==============================================================================
# Agent REST APIs
# ==============================================================================

def serialize_agent_ticket(ticket: Ticket) -> dict:
    """
    Serializes a ticket for Agent Portal consumption.
    Includes full operational metadata, SLA countdowns, and both public and internal messages.
    """
    return {
        "id": ticket.id,
        "ticket_number": ticket.ticket_number,
        "subject": ticket.subject,
        "description": ticket.description,
        "category": ticket.category,
        "priority": ticket.priority,
        "status": ticket.status,
        "customer": {
            "id": ticket.customer_id,
            "name": ticket.customer_name,
            "email": ticket.customer_email,
            "tier": ticket.customer.customer_tier if ticket.customer else "normal",
            "is_premium": ticket.is_premium,
        },
        "assigned_agent": {
            "id": ticket.assigned_agent_id,
            "name": ticket.assigned_agent_name,
        },
        "sla": {
            "deadline": ticket.sla_deadline.strftime("%b %d, %Y %I:%M %p") if ticket.sla_deadline else None,
            "display": ticket.sla_display,
            "state": ticket.sla_state,
            "minutes_remaining": ticket.sla_minutes,
            "is_overdue": ticket.is_overdue,
            "is_approaching": ticket.is_approaching_sla,
        },
        "ai_insights": {
            "similarity_score": ticket.similarity_score,
            "classifier_confidence": ticket.classifier_confidence,
            "predicted_category": ticket.predicted_category,
            "kb_article_id": ticket.kb_article_id,
            "kb_article_title": ticket.kb_article_title,
            "kb_chunk": ticket.kb_chunk,
            "ai_suggested_response": ticket.ai_suggested_response,
            "approval_status": ticket.approval_status,
            "approved_at": ticket.approved_at.strftime("%b %d, %Y %I:%M %p") if ticket.approved_at else None,
            "approved_by_id": ticket.approved_by_id,
        },
        "timestamps": {
            "created_at": ticket.created_at.strftime("%b %d, %Y %I:%M %p") if ticket.created_at else None,
            "updated_at": ticket.updated_at.strftime("%b %d, %Y %I:%M %p") if ticket.updated_at else None,
            "resolved_at": ticket.resolved_at.strftime("%b %d, %Y %I:%M %p") if ticket.resolved_at else None,
        },
        "messages": [
            {
                "id": msg.id,
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "sender_role": msg.sender_role,
                "body": msg.body,
                "is_internal": getattr(msg, "is_internal", False),
                "timestamp": msg.timestamp,
            }
            for msg in ticket.messages
        ],
    }


@api_bp.route("/agent/stats", methods=["GET"])
@agent_required
def api_agent_stats():
    """Returns dashboard metrics for the authenticated agent."""
    stats = get_agent_dashboard_stats(current_user.id)
    return jsonify({"success": True, "stats": stats}), 200


@api_bp.route("/agent/tickets", methods=["GET"])
@agent_required
def api_agent_tickets():
    """Returns tickets within the authenticated agent's authorized scope."""
    status = request.args.get("status")
    category = request.args.get("category")
    priority = request.args.get("priority")
    tier = request.args.get("tier")
    search = request.args.get("search")
    sort_by = request.args.get("sort")

    tickets = get_agent_tickets(
        agent_id=current_user.id,
        status=status,
        category=category,
        priority=priority,
        tier=tier,
        search=search,
        sort_by=sort_by,
    )
    serialized = [serialize_agent_ticket(t) for t in tickets]
    return jsonify({"success": True, "tickets": serialized, "count": len(serialized)}), 200


@api_bp.route("/agent/tickets/<ticket_id>", methods=["GET"])
@agent_required
def api_agent_ticket_details(ticket_id):
    """Returns details of a ticket within the agent's authorized scope."""
    ident_str = str(ticket_id).strip()
    existing = None
    if ident_str.isdigit():
        existing = db.session.get(Ticket, int(ident_str))
    if not existing:
        existing = Ticket.query.filter_by(ticket_number=ident_str).first()

    if not existing:
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    # Unauthorized if assigned to someone else
    if existing.assigned_agent_id is not None and existing.assigned_agent_id != current_user.id:
        return jsonify({"success": False, "error": "Access denied. Ticket is assigned to another agent."}), 403

    return jsonify({"success": True, "ticket": serialize_agent_ticket(existing)}), 200


@api_bp.route("/agent/tickets/<ticket_id>/reply", methods=["POST"])
@agent_required
def api_agent_reply(ticket_id):
    """Sends a customer-visible reply from the agent."""
    ticket = get_agent_ticket_by_id_or_number(ticket_id, current_user.id, allow_unassigned=True)
    if not ticket:
        ident_str = str(ticket_id).strip()
        other = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
        if other and other.assigned_agent_id is not None and other.assigned_agent_id != current_user.id:
            return jsonify({"success": False, "error": "Access denied. Ticket assigned to another agent."}), 403
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    body = data.get("reply_body", data.get("body", "")).strip()
    new_status = data.get("new_status")

    try:
        msg = add_agent_reply(ticket, current_user, body, new_status=new_status)
        return jsonify({
            "success": True,
            "message": "Response sent to customer successfully.",
            "ticket_status": ticket.status,
            "reply": {
                "id": msg.id,
                "sender_name": msg.sender_name,
                "sender_role": msg.sender_role,
                "body": msg.body,
                "is_internal": False,
                "timestamp": msg.timestamp,
            },
        }), 201
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API agent reply failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/agent/tickets/<ticket_id>/note", methods=["POST"])
@agent_required
def api_agent_internal_note(ticket_id):
    """Adds an internal note visible ONLY to agents and administrators."""
    ticket = get_agent_ticket_by_id_or_number(ticket_id, current_user.id, allow_unassigned=True)
    if not ticket:
        ident_str = str(ticket_id).strip()
        other = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
        if other and other.assigned_agent_id is not None and other.assigned_agent_id != current_user.id:
            return jsonify({"success": False, "error": "Access denied. Ticket assigned to another agent."}), 403
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    body = data.get("note_body", data.get("body", "")).strip()

    try:
        note = add_agent_internal_note(ticket, current_user, body)
        return jsonify({
            "success": True,
            "message": "Internal note created successfully.",
            "note": {
                "id": note.id,
                "sender_name": note.sender_name,
                "sender_role": note.sender_role,
                "body": note.body,
                "is_internal": True,
                "timestamp": note.timestamp,
            },
        }), 201
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API agent note failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/agent/tickets/<ticket_id>/approve", methods=["POST"])
@agent_required
def api_agent_approve_suggestion(ticket_id):
    """Approves and dispatches the AI-suggested response for a Premium ticket."""
    ticket = get_agent_ticket_by_id_or_number(ticket_id, current_user.id, allow_unassigned=True)
    if not ticket:
        ident_str = str(ticket_id).strip()
        other = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
        if other and other.assigned_agent_id is not None and other.assigned_agent_id != current_user.id:
            return jsonify({"success": False, "error": "Access denied. Ticket assigned to another agent."}), 403
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    body = data.get("reply_body", data.get("body", None))
    new_status = data.get("new_status", Ticket.STATUS_IN_PROGRESS)

    try:
        msg = approve_premium_suggestion(ticket, current_user, final_body=body, new_status=new_status)
        return jsonify({
            "success": True,
            "message": "AI suggestion approved and delivered to Premium customer.",
            "ticket_status": ticket.status,
            "approval_status": ticket.approval_status,
            "reply": {
                "id": msg.id,
                "sender_name": msg.sender_name,
                "body": msg.body,
                "is_internal": False,
                "timestamp": msg.timestamp,
            },
        }), 200
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API agent approve failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/agent/tickets/<ticket_id>/reject", methods=["POST"])
@agent_required
def api_agent_reject_suggestion(ticket_id):
    """Rejects the AI suggestion for a Premium ticket without sending any message to customer."""
    ticket = get_agent_ticket_by_id_or_number(ticket_id, current_user.id, allow_unassigned=True)
    if not ticket:
        ident_str = str(ticket_id).strip()
        other = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
        if other and other.assigned_agent_id is not None and other.assigned_agent_id != current_user.id:
            return jsonify({"success": False, "error": "Access denied. Ticket assigned to another agent."}), 403
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    reason = data.get("reason", data.get("reply_body", None))

    try:
        reject_premium_suggestion(ticket, current_user, reason_note=reason)
        return jsonify({
            "success": True,
            "message": "AI suggestion rejected. Ticket remains in queue for manual response.",
            "ticket_status": ticket.status,
            "approval_status": ticket.approval_status,
        }), 200
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API agent reject failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/agent/tickets/<ticket_id>/claim", methods=["POST"])
@agent_required
def api_agent_claim_ticket(ticket_id):
    """Claims an unassigned ticket for the authenticated agent."""
    ident_str = str(ticket_id).strip()
    ticket = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
    if not ticket:
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    try:
        claimed = claim_agent_ticket(ticket, current_user)
        return jsonify({
            "success": True,
            "message": f"Ticket #{claimed.ticket_number} claimed successfully.",
            "assigned_agent_id": claimed.assigned_agent_id,
        }), 200
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API claim failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/agent/tickets/<ticket_id>/status", methods=["POST"])
@agent_required
def api_agent_update_status(ticket_id):
    """Updates the ticket status following permitted lifecycle transitions."""
    ticket = get_agent_ticket_by_id_or_number(ticket_id, current_user.id, allow_unassigned=True)
    if not ticket:
        ident_str = str(ticket_id).strip()
        other = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
        if other and other.assigned_agent_id is not None and other.assigned_agent_id != current_user.id:
            return jsonify({"success": False, "error": "Access denied. Ticket assigned to another agent."}), 403
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    new_status = data.get("status", "").strip()

    try:
        updated = update_agent_ticket_status(ticket, current_user, new_status)
        return jsonify({
            "success": True,
            "message": f"Ticket #{updated.ticket_number} status updated to {updated.status}.",
            "status": updated.status,
            "resolved_at": updated.resolved_at.strftime("%b %d, %Y %I:%M %p") if updated.resolved_at else None,
        }), 200
    except (ValueError, PermissionError) as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.error("API status update failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


# ==============================================================================
# Admin REST APIs
# ==============================================================================

def serialize_admin_ticket(ticket: Ticket) -> dict:
    """Serializes a ticket with full administrative metadata and audit information."""
    return {
        "id": ticket.id,
        "ticket_number": ticket.ticket_number,
        "subject": ticket.subject,
        "description": ticket.description,
        "category": ticket.category,
        "priority": ticket.priority,
        "status": ticket.status,
        "customer": {
            "id": ticket.customer_id,
            "name": ticket.customer_name,
            "email": ticket.customer_email,
            "tier": ticket.customer.customer_tier if ticket.customer else "normal",
        },
        "assigned_agent": {
            "id": ticket.assigned_agent_id,
            "name": ticket.assigned_agent_name,
            "email": ticket.assigned_agent.email if ticket.assigned_agent else None,
        } if ticket.assigned_agent_id else None,
        "sla": {
            "deadline": ticket.sla_deadline.strftime("%b %d, %Y %I:%M %p") if ticket.sla_deadline else None,
            "state": ticket.sla_state,
            "display": ticket.sla_display,
            "is_overdue": ticket.is_overdue,
        },
        "ai": {
            "confidence": ticket.classification_confidence,
            "similarity": ticket.rag_similarity_score,
            "suggested_response": ticket.ai_suggested_response,
            "approval_status": ticket.approval_status,
            "approved_at": ticket.approved_at.strftime("%b %d, %Y %I:%M %p") if ticket.approved_at else None,
            "approved_by_id": ticket.approved_by_id,
            "article_id": ticket.kb_article_id,
            "article_title": ticket.kb_article_title,
        },
        "messages": [
            {
                "id": m.id,
                "sender_role": m.sender_role,
                "sender_name": m.sender_name,
                "body": m.body,
                "is_internal": getattr(m, "is_internal", False),
                "timestamp": m.timestamp,
            }
            for m in ticket.messages
        ],
        "created_at": ticket.created_at.strftime("%b %d, %Y %I:%M %p") if ticket.created_at else None,
        "updated_at": ticket.updated_at.strftime("%b %d, %Y %I:%M %p") if ticket.updated_at else None,
        "resolved_at": ticket.resolved_at.strftime("%b %d, %Y %I:%M %p") if ticket.resolved_at else None,
    }


def serialize_kb_article(article) -> dict:
    """Serializes a knowledge base article."""
    return {
        "id": article.id,
        "article_id": article.article_id,
        "title": article.title,
        "category": article.category,
        "content": article.content,
        "is_active": article.is_active,
        "chunk_count": len(article.chunks) if article.chunks else 0,
        "created_at": article.created_at.strftime("%b %d, %Y %I:%M %p") if article.created_at else None,
        "updated_at": article.updated_at.strftime("%b %d, %Y %I:%M %p") if article.updated_at else None,
    }


# 1. Admin Stats
@api_bp.route("/admin/stats", methods=["GET"])
@admin_required
def api_admin_stats():
    """Returns complete platform metrics and statistics."""
    stats = get_admin_dashboard_stats()
    return jsonify({"success": True, "stats": stats}), 200


# 2. Agent Management APIs
@api_bp.route("/admin/agents", methods=["GET"])
@admin_required
def api_admin_list_agents():
    """Lists support agents with filtering and search."""
    search = request.args.get("search")
    status = request.args.get("status")
    agents = get_admin_agents(search=search, status=status)
    return jsonify({"success": True, "agents": agents, "count": len(agents)}), 200


@api_bp.route("/admin/agents", methods=["POST"])
@admin_required
def api_admin_create_agent():
    """Provisions a new agent via JSON payload."""
    data = request.get_json(silent=True) or request.form.to_dict()
    full_name = data.get("full_name", data.get("name", "")).strip()
    email = data.get("email", "").strip()
    password = data.get("password", "")
    department = data.get("department", "General")
    is_active = data.get("is_active", True)

    try:
        agent = service_create_agent(
            admin_user=current_user,
            full_name=full_name,
            email=email,
            password=password,
            department=department,
            is_active=is_active,
        )
        return jsonify({
            "success": True,
            "message": "Agent account created successfully.",
            "agent": {
                "id": agent.id,
                "full_name": agent.full_name,
                "email": agent.email,
                "department": agent.department,
                "is_active": agent.is_active,
            },
        }), 201
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API create agent failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/agents/<int:agent_id>/status", methods=["POST"])
@admin_required
def api_admin_toggle_agent_status(agent_id):
    """Toggles agent active status."""
    try:
        updated = toggle_agent_status(current_user, agent_id)
        return jsonify({
            "success": True,
            "message": f"Agent {updated.full_name} is now {'active' if updated.is_active else 'inactive'}.",
            "agent": {
                "id": updated.id,
                "email": updated.email,
                "is_active": updated.is_active,
            },
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API toggle agent status failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/agents/<int:agent_id>/reassign", methods=["POST"])
@admin_required
def api_admin_reassign_agent_tickets(agent_id):
    """Bulk reassigns tickets from one agent to another."""
    data = request.get_json(silent=True) or request.form.to_dict()
    to_agent_id = data.get("to_agent_id")
    to_id = int(to_agent_id) if to_agent_id and str(to_agent_id).isdigit() else None
    reason = data.get("reason", "API administrative bulk reassignment")

    try:
        count = reassign_agent_tickets(current_user, agent_id, to_id, reason=reason)
        return jsonify({
            "success": True,
            "message": f"Reassigned {count} active ticket(s).",
            "count": count,
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API bulk reassign failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


# 3. Customer Management APIs
@api_bp.route("/admin/customers", methods=["GET"])
@admin_required
def api_admin_list_customers():
    """Lists customers with filtering and metrics."""
    search = request.args.get("search")
    tier = request.args.get("tier")
    status = request.args.get("status")
    customers = get_admin_customers(search=search, tier=tier, status=status)
    return jsonify({"success": True, "customers": customers, "count": len(customers)}), 200


@api_bp.route("/admin/customers/<int:customer_id>/tier", methods=["POST"])
@admin_required
def api_admin_toggle_customer_tier(customer_id):
    """Switches a customer's tier between Normal and Premium."""
    try:
        updated = toggle_customer_tier(current_user, customer_id)
        return jsonify({
            "success": True,
            "message": f"Customer tier updated to {updated.customer_tier}.",
            "customer": {
                "id": updated.id,
                "email": updated.email,
                "customer_tier": updated.customer_tier,
                "is_premium": updated.customer_tier == User.TIER_PREMIUM,
            },
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API toggle tier failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/customers/<int:customer_id>/status", methods=["POST"])
@admin_required
def api_admin_toggle_customer_status(customer_id):
    """Activates or deactivates a customer account."""
    try:
        updated = toggle_customer_status(current_user, customer_id)
        return jsonify({
            "success": True,
            "message": f"Customer account {'activated' if updated.is_active else 'deactivated'}.",
            "customer": {
                "id": updated.id,
                "email": updated.email,
                "is_active": updated.is_active,
            },
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API toggle customer status failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


# 4. Ticket Management APIs
@api_bp.route("/admin/tickets", methods=["GET"])
@admin_required
def api_admin_list_tickets():
    """Lists all tickets with system-wide filtering and sorting."""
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
    serialized = [serialize_admin_ticket(t) for t in tickets]
    return jsonify({"success": True, "tickets": serialized, "count": len(serialized)}), 200


@api_bp.route("/admin/tickets/<ticket_id>", methods=["GET"])
@admin_required
def api_admin_ticket_details(ticket_id):
    """Fetches complete ticket details including internal notes and AI metrics."""
    ident_str = str(ticket_id).strip()
    ticket = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
    if not ticket:
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    return jsonify({"success": True, "ticket": serialize_admin_ticket(ticket)}), 200


@api_bp.route("/admin/tickets/<ticket_id>/assign", methods=["POST"])
@admin_required
def api_admin_assign_ticket(ticket_id):
    """Assigns or reassigns a ticket to an active agent."""
    ident_str = str(ticket_id).strip()
    ticket = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
    if not ticket:
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    agent_id = data.get("agent_id")
    target_id = int(agent_id) if agent_id and str(agent_id).isdigit() else None
    reason = data.get("reason", "API assignment")

    try:
        updated = assign_ticket(current_user, ticket.id, target_id, reason=reason)
        return jsonify({
            "success": True,
            "message": f"Ticket #{updated.ticket_number} assigned successfully.",
            "assigned_agent_id": updated.assigned_agent_id,
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API assign ticket failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/tickets/<ticket_id>/status", methods=["POST"])
@admin_required
def api_admin_update_ticket_status(ticket_id):
    """Updates ticket status administratively."""
    ident_str = str(ticket_id).strip()
    ticket = db.session.get(Ticket, int(ident_str)) if ident_str.isdigit() else Ticket.query.filter_by(ticket_number=ident_str).first()
    if not ticket:
        return jsonify({"success": False, "error": "Ticket not found."}), 404

    data = request.get_json(silent=True) or request.form.to_dict()
    new_status = data.get("status", "").strip()

    try:
        updated = update_ticket_status_admin(current_user, ticket.id, new_status)
        return jsonify({
            "success": True,
            "message": f"Ticket #{updated.ticket_number} status updated to {updated.status}.",
            "status": updated.status,
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API update ticket status failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


# 5. Knowledge Base APIs
@api_bp.route("/admin/kb", methods=["GET"])
@admin_required
def api_admin_list_kb():
    """Lists knowledge base articles."""
    search = request.args.get("search")
    category = request.args.get("category")
    is_active_param = request.args.get("is_active")
    is_act = None
    if is_active_param in ("1", "true", "True"):
        is_act = True
    elif is_active_param in ("0", "false", "False"):
        is_act = False

    articles = get_admin_articles(search=search, category=category, is_active=is_act)
    serialized = [serialize_kb_article(a) for a in articles]
    return jsonify({"success": True, "articles": serialized, "count": len(serialized)}), 200


@api_bp.route("/admin/kb", methods=["POST"])
@admin_required
def api_admin_create_kb():
    """Creates a new knowledge base article and chunks it."""
    data = request.get_json(silent=True) or request.form.to_dict()
    article_id = data.get("article_id", "").strip()
    title = data.get("title", "").strip()
    category = data.get("category", "General").strip()
    content = data.get("content", "").strip()
    is_active = data.get("is_active", True)

    try:
        art = create_kb_article(
            admin_user=current_user,
            article_id=article_id,
            title=title,
            category=category,
            content=content,
            is_active=is_active,
        )
        return jsonify({
            "success": True,
            "message": "Article published and indexed.",
            "article": serialize_kb_article(art),
        }), 201
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API create KB failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/kb/<article_id>", methods=["GET"])
@admin_required
def api_admin_get_kb(article_id):
    """Retrieves an article by ID."""
    ident = str(article_id).strip()
    art = db.session.get(KBArticle, int(ident)) if ident.isdigit() else KBArticle.query.filter_by(article_id=ident).first()
    if not art:
        return jsonify({"success": False, "error": "Article not found."}), 404
    return jsonify({"success": True, "article": serialize_kb_article(art)}), 200


@api_bp.route("/admin/kb/<article_id>", methods=["PUT", "POST"])
@admin_required
def api_admin_update_kb(article_id):
    """Updates an article and re-indexes."""
    data = request.get_json(silent=True) or request.form.to_dict()
    title = data.get("title")
    category = data.get("category")
    content = data.get("content")

    try:
        updated = update_kb_article(
            admin_user=current_user,
            article_id_or_num=article_id,
            title=title,
            category=category,
            content=content,
        )
        return jsonify({
            "success": True,
            "message": "Article updated successfully.",
            "article": serialize_kb_article(updated),
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API update KB failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/kb/<article_id>/status", methods=["POST"])
@admin_required
def api_admin_toggle_kb_status(article_id):
    """Activates or deactivates an article."""
    try:
        updated = toggle_kb_article_status(current_user, article_id)
        return jsonify({
            "success": True,
            "message": f"Article {'activated' if updated.is_active else 'deactivated'}.",
            "article": serialize_kb_article(updated),
        }), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API toggle KB status failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


@api_bp.route("/admin/kb/<article_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_kb(article_id):
    """Deletes an article."""
    try:
        delete_kb_article(current_user, article_id)
        return jsonify({"success": True, "message": f"Article {article_id} deleted successfully."}), 200
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as exc:
        logger.error("API delete KB failed: %s", exc)
        return jsonify({"success": False, "error": "Internal server error."}), 500


# 6. Audit Logs API
@api_bp.route("/admin/audit-logs", methods=["GET"])
@admin_required
def api_admin_audit_logs():
    """Returns audit log records."""
    action_type = request.args.get("action_type")
    entity_type = request.args.get("entity_type")
    logs = get_audit_logs(action_type=action_type, target_entity_type=entity_type, limit=200)
    serialized = [l.to_dict() for l in logs]
    return jsonify({"success": True, "logs": serialized, "count": len(serialized)}), 200

