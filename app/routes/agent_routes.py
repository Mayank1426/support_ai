"""
SupportDeskAI - Agent Portal Routes
------------------------------------
Real implementation of the Agent Portal workflows:
- Agent dashboard with live metrics and SLA countdowns
- Pending Premium AI suggestion approvals
- Ticket detail view with full conversation and internal notes
- Customer reply composer and internal note composer
- Premium suggestion approval, editing, and rejection
- Status management and ticket claiming
Strictly enforces the Agent role and assigned ticket scope.
"""

import logging
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import current_user
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.routes.auth_routes import agent_required
from app.services.ticket_service import (
    get_agent_dashboard_stats,
    get_agent_tickets,
    get_agent_pending_approvals,
    get_agent_ticket_by_id_or_number,
    add_agent_reply,
    add_agent_internal_note,
    approve_premium_suggestion,
    reject_premium_suggestion,
    claim_agent_ticket,
    update_agent_ticket_status,
)

logger = logging.getLogger(__name__)

agent_bp = Blueprint("agent", __name__)


# ------------------------------------------------------------------------------
# 1. Agent Dashboard
# ------------------------------------------------------------------------------
@agent_bp.route("/agent/dashboard", methods=["GET"])
@agent_required
def agent_dashboard():
    """
    Renders the Agent Dashboard with live metrics, assigned tickets, and filter controls.
    """
    status_filter = request.args.get("status", "all")
    category_filter = request.args.get("category", "all")
    priority_filter = request.args.get("priority", "all")
    tier_filter = request.args.get("tier", "all")
    search_query = request.args.get("search", "")
    sort_by = request.args.get("sort", "sla")

    stats = get_agent_dashboard_stats(current_user.id)
    tickets = get_agent_tickets(
        agent_id=current_user.id,
        status=status_filter,
        category=category_filter,
        priority=priority_filter,
        tier=tier_filter,
        search=search_query,
        sort_by=sort_by,
    )
    pending_count = stats.get("pending_approval", 0)

    return render_template(
        "agent/dashboard.html",
        current_user=current_user,
        stats=stats,
        tickets=tickets,
        pending_approval_count=pending_count,
    )


# ------------------------------------------------------------------------------
# 2. Pending Premium Approvals Queue
# ------------------------------------------------------------------------------
@agent_bp.route("/agent/pending-approvals", methods=["GET"])
@agent_required
def pending_approvals():
    """
    Renders the list of Premium tickets currently awaiting AI suggestion approval.
    """
    approvals = get_agent_pending_approvals(current_user.id)
    stats = get_agent_dashboard_stats(current_user.id)

    # Format items for template compatibility
    approval_items = []
    for t in approvals:
        approval_items.append({
            "id": t.id,
            "ticket_number": t.ticket_number,
            "subject": t.subject,
            "category": t.category,
            "customer_name": t.customer_name,
            "similarity_score": t.similarity_score,
            "sla_state": t.sla_state,
            "sla_display": t.sla_display,
            "kb_article_id": t.kb_article_id or "KB-N/A",
            "kb_article_title": t.kb_article_title or "No Title",
            "kb_chunk": t.kb_chunk or "No context retrieved.",
            "suggested_reply": t.ai_suggested_response or "",
        })

    return render_template(
        "agent/pending_approvals.html",
        current_user=current_user,
        approvals=approval_items,
        pending_approval_count=len(approval_items),
    )


# ------------------------------------------------------------------------------
# 3. Ticket Details, Conversation, Internal Notes, and Approval Actions
# ------------------------------------------------------------------------------
@agent_bp.route("/agent/tickets/<ticket_id>", methods=["GET", "POST"])
@agent_required
def agent_ticket_details(ticket_id):
    """
    Full ticket inspector:
    GET: Displays ticket details, customer description, conversation history,
         internal notes, classifier & RAG retrieval insights, and reply/note editors.
    POST: Processes agent replies, internal notes, Premium suggestion approvals/rejections,
          status updates, and claiming.
    Strictly verifies agent ticket authorization (403 Forbidden if assigned to another agent).
    """
    # Check if ticket exists in database at all
    ident_str = str(ticket_id).strip()
    existing_ticket = None
    if ident_str.isdigit():
        existing_ticket = Ticket.query.filter_by(id=int(ident_str)).first()
    if not existing_ticket:
        existing_ticket = Ticket.query.filter_by(ticket_number=ident_str).first()

    if not existing_ticket:
        abort(404)

    # Scope authorization: agent can only access unassigned tickets or tickets assigned to them
    if existing_ticket.assigned_agent_id is not None and existing_ticket.assigned_agent_id != current_user.id:
        logger.warning(
            "Agent %d attempted unauthorized access to ticket %s assigned to agent %d",
            current_user.id, existing_ticket.ticket_number, existing_ticket.assigned_agent_id,
        )
        abort(403)

    ticket = existing_ticket

    if request.method == "POST":
        action = request.form.get("action", "").strip()

        try:
            # Action: Internal Note
            if action == "internal_note":
                note_body = request.form.get("note_body", "").strip()
                add_agent_internal_note(ticket, current_user, note_body)
                flash("Internal note added successfully. Visible only to agents and admins.", "success")
                return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

            # Action: Claim Ticket
            elif action == "claim":
                claim_agent_ticket(ticket, current_user)
                flash(f"Ticket #{ticket.ticket_number} assigned to you.", "success")
                return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

            # Action: Approve or Edit & Send Premium AI Suggestion
            elif action in ("approve", "edit_send"):
                reply_body = request.form.get("reply_body", "").strip()
                new_status = request.form.get("new_status", Ticket.STATUS_IN_PROGRESS).strip()
                approve_premium_suggestion(ticket, current_user, final_body=reply_body, new_status=new_status)
                flash(f"Approved and sent response to Premium customer for #{ticket.ticket_number}.", "success")
                return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

            # Action: Reject Premium AI Suggestion
            elif action == "reject":
                reason = request.form.get("reply_body", "").strip()
                reject_premium_suggestion(ticket, current_user, reason_note=reason)
                flash("AI suggestion rejected. Ticket remains in queue for manual agent response.", "info")
                return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

            # Action: Update Status
            elif action == "update_status":
                new_status = request.form.get("new_status", "").strip()
                update_agent_ticket_status(ticket, current_user, new_status)
                flash(f"Ticket #{ticket.ticket_number} status updated to {ticket.status}.", "success")
                return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

            # Action: Send Customer-Visible Reply (default)
            else:
                reply_body = request.form.get("reply_body", "").strip()
                new_status = request.form.get("new_status", None)
                if new_status:
                    new_status = new_status.strip()
                add_agent_reply(ticket, current_user, reply_body, new_status=new_status)
                flash("Response sent to customer successfully.", "success")
                return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

        except (ValueError, PermissionError) as err:
            flash(str(err), "error")
            return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))
        except Exception as exc:
            logger.error("Agent action '%s' failed on ticket %s: %s", action, ticket.ticket_number, exc)
            flash("An unexpected error occurred while processing your request.", "error")
            return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))

    stats = get_agent_dashboard_stats(current_user.id)
    pending_count = stats.get("pending_approval", 0)

    return render_template(
        "agent/ticket_details.html",
        current_user=current_user,
        ticket=ticket,
        pending_approval_count=pending_count,
    )


# ------------------------------------------------------------------------------
# 4. Focused Reply Composer
# ------------------------------------------------------------------------------
@agent_bp.route("/agent/tickets/<ticket_id>/reply", methods=["GET", "POST"])
@agent_required
def reply_ticket(ticket_id):
    """
    Focused reply composer view for rapid agent responses.
    """
    ident_str = str(ticket_id).strip()
    existing_ticket = None
    if ident_str.isdigit():
        existing_ticket = Ticket.query.filter_by(id=int(ident_str)).first()
    if not existing_ticket:
        existing_ticket = Ticket.query.filter_by(ticket_number=ident_str).first()

    if not existing_ticket:
        abort(404)

    if existing_ticket.assigned_agent_id is not None and existing_ticket.assigned_agent_id != current_user.id:
        abort(403)

    ticket = existing_ticket

    if request.method == "POST":
        reply_body = request.form.get("reply_body", "").strip()
        new_status = request.form.get("new_status", None)
        if new_status:
            new_status = new_status.strip()

        try:
            add_agent_reply(ticket, current_user, reply_body, new_status=new_status)
            flash("Response sent to customer successfully.", "success")
            return redirect(url_for("agent_ticket_details", ticket_id=ticket.id))
        except (ValueError, PermissionError) as err:
            flash(str(err), "error")
        except Exception as exc:
            logger.error("Failed to send reply for ticket %s: %s", ticket.ticket_number, exc)
            flash("An unexpected error occurred while sending your response.", "error")

    stats = get_agent_dashboard_stats(current_user.id)
    return render_template(
        "agent/reply_ticket.html",
        current_user=current_user,
        ticket=ticket,
        pending_approval_count=stats.get("pending_approval", 0),
    )
