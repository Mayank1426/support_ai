"""
SupportDeskAI - Customer Portal Routes
--------------------------------------
Customer-facing routes for managing support tickets:
- Dashboard with real-time statistics
- Ticket list with search and filtering
- Ticket creation with input validation and Phase 4 AI Pipeline integration
- Ticket detail view with full conversation history
- Reply composer and ticket closure actions
All routes strictly enforce customer role and customer data ownership.
"""

import logging
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import current_user
from app.models.ticket import Ticket
from app.routes.auth_routes import customer_required
from app.services.ticket_service import (
    create_customer_ticket,
    get_customer_tickets,
    get_customer_dashboard_stats,
    get_customer_ticket_by_id_or_number,
    add_customer_reply,
    close_customer_ticket,
)

logger = logging.getLogger(__name__)

customer_bp = Blueprint("customer", __name__)


# ------------------------------------------------------------------------------
# 1. Customer Dashboard
# ------------------------------------------------------------------------------
@customer_bp.route("/customer/dashboard", methods=["GET"])
@customer_required
def customer_dashboard():
    """
    Renders the customer dashboard showing real ticket statistics and recent tickets
    belonging exclusively to the authenticated customer.
    """
    stats = get_customer_dashboard_stats(current_user.id)
    recent_tickets = get_customer_tickets(current_user.id)[:10]

    return render_template(
        "customer/dashboard.html",
        current_user=current_user,
        tickets=recent_tickets,
        stats=stats,
    )


# ------------------------------------------------------------------------------
# 2. My Tickets List
# ------------------------------------------------------------------------------
@customer_bp.route("/customer/tickets", methods=["GET"])
@customer_required
def my_tickets():
    """
    Renders the customer's full ticket list with optional server-side filtering.
    """
    status_filter = request.args.get("status", "all")
    category_filter = request.args.get("category", "all")
    priority_filter = request.args.get("priority", "all")
    search_query = request.args.get("search", "")

    tickets = get_customer_tickets(
        customer_id=current_user.id,
        status=status_filter,
        category=category_filter,
        priority=priority_filter,
        search=search_query,
    )

    return render_template(
        "customer/my_tickets.html",
        current_user=current_user,
        tickets=tickets,
    )


# ------------------------------------------------------------------------------
# 3. Create Support Ticket
# ------------------------------------------------------------------------------
@customer_bp.route("/customer/tickets/new", methods=["GET", "POST"])
@customer_required
def create_ticket():
    """
    Handles support ticket creation.
    GET: Displays ticket creation form.
    POST: Validates inputs, persists ticket, executes Phase 4 AI Pipeline, and redirects.
    """
    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()

        # Server-side validation
        errors = []
        if len(subject) < 5 or len(subject) > 140:
            errors.append("Subject must be between 5 and 140 characters.")
        if not category or category not in Ticket.VALID_CATEGORIES:
            errors.append("Please select a valid ticket category.")
        if len(description) < 15 or len(description) > 2000:
            errors.append("Description must be between 15 and 2000 characters.")

        if errors:
            for err in errors:
                flash(err, "error")
            return render_template(
                "customer/create_ticket.html",
                current_user=current_user,
                form_data={"subject": subject, "category": category, "description": description},
            ), 400

        try:
            # Phase 11: Backend determines priority and SLA via keyword/sentiment analysis
            ticket, ai_result = create_customer_ticket(
                customer_id=current_user.id,
                subject=subject,
                description=description,
                category=category,
            )

            if ticket.is_duplicate:
                flash(f"Ticket submitted! It has been linked to your existing open request #{ticket.duplicate_of_ticket_number}.", "info")
            elif current_user.is_premium:
                flash("Ticket submitted! As a Premium customer, your request is being reviewed by a dedicated support agent.", "success")
            elif ai_result and ai_result.decision == "auto_answer":
                flash("Ticket submitted! An automated AI reply has been generated for your review.", "success")
            else:
                flash("Ticket submitted successfully! Our support team will assist you shortly.", "success")

            return redirect(url_for("customer_ticket_details", ticket_id=ticket.id))

        except ValueError as val_err:
            flash(str(val_err), "error")
            return render_template(
                "customer/create_ticket.html",
                current_user=current_user,
                form_data={"subject": subject, "category": category, "description": description},
            ), 400
        except Exception as exc:
            logger.error("Failed to create customer ticket: %s", exc)
            flash("An unexpected error occurred while creating your ticket. Please try again.", "error")
            return render_template("customer/create_ticket.html", current_user=current_user), 500

    return render_template("customer/create_ticket.html", current_user=current_user)


# ------------------------------------------------------------------------------
# 4. Ticket Details, Conversation, Reply, and Close
# ------------------------------------------------------------------------------
@customer_bp.route("/customer/tickets/<ticket_id>", methods=["GET", "POST"])
@customer_required
def customer_ticket_details(ticket_id):
    """
    Renders ticket details and conversation thread, handles replies and closure.
    Strictly verifies ownership: another customer's ticket returns 403 Forbidden.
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

    # Ownership check: Customer can only view/modify their own tickets
    if existing_ticket.customer_id != current_user.id:
        logger.warning(
            "Unauthorized ticket access attempt: user %d tried to access ticket %s belonging to user %d",
            current_user.id, existing_ticket.ticket_number, existing_ticket.customer_id,
        )
        abort(403)

    ticket = existing_ticket

    if request.method == "POST":
        action = request.form.get("action", "").strip()

        # Action: Close Ticket
        if action == "close_ticket":
            try:
                close_customer_ticket(ticket, current_user)
                flash(f"Ticket #{ticket.ticket_number} has been marked as closed.", "success")
            except Exception as exc:
                logger.error("Failed to close ticket: %s", exc)
                flash("Unable to close ticket at this time.", "error")
            return redirect(url_for("customer_ticket_details", ticket_id=ticket.id))

        # Action: Customer Reply
        reply_body = request.form.get("reply_body", "").strip()
        if len(reply_body) < 3 or len(reply_body) > 2000:
            flash("Reply message must be between 3 and 2000 characters.", "error")
            return redirect(url_for("customer_ticket_details", ticket_id=ticket.id))

        if ticket.status == Ticket.STATUS_CLOSED:
            flash("Cannot reply to a closed ticket. Please submit a new ticket.", "error")
            return redirect(url_for("customer_ticket_details", ticket_id=ticket.id))

        try:
            add_customer_reply(ticket, current_user, reply_body)
            flash("Your reply has been sent to the support team.", "success")
        except ValueError as val_err:
            flash(str(val_err), "error")
        except Exception as exc:
            logger.error("Failed to add customer reply: %s", exc)
            flash("An error occurred while sending your reply.", "error")

        return redirect(url_for("customer_ticket_details", ticket_id=ticket.id))

    return render_template(
        "customer/ticket_details.html",
        current_user=current_user,
        ticket=ticket,
    )
