"""
SupportDesk AI - UI Preview Server ONLY
---------------------------------------
Purpose: Renders Jinja2 templates with static sample data for visual previewing.
Note: This is NOT a production backend. Replace these routes with real Flask
      blueprints, authentication, database models, and custom retrieval logic.
"""

from flask import Flask, flash, redirect, render_template, request, session, url_for

app = Flask(
    __name__,
    template_folder="app/templates",
    static_folder="app/static",
)
app.secret_key = "ui-preview-only-secret-key"

# ---------------------------------------------------------------------------
# Realistic Sample Preview Data (UI Preview Only)
# ---------------------------------------------------------------------------
SAMPLE_TICKETS = {
    "TKT-2026-0010": {
        "id": "TKT-2026-0010",
        "subject": "Mobile app crashes on startup after update",
        "category": "Technical",
        "predicted_category": "Technical",
        "classifier_confidence": 0.91,
        "priority": "High",
        "status": "Open",
        "created_at": "Apr 26, 2026 10:15 AM",
        "preview": "The application keeps crashing when I open it after v3.2 update.",
        "description": "The application keeps crashing immediately when I open it after installing the latest update. I tried restarting my phone but the issue persists.",
        "customer_name": "Priya Sharma",
        "customer_email": "priya.sharma@example.com",
        "is_premium": False,
        "similarity_score": 0.78,
        "kb_article_id": "KB-104",
        "kb_article_title": "Resolving Post-Update App Startup Crashes",
        "kb_chunk": "If the mobile app crashes after an update, clear the local application cache in Settings > Storage, ensure version 3.2.1+ is installed, and sign back in.",
        "ai_suggested_reply": "Please update the app to version 3.2.1 and clear the application cache under Settings > Storage, then restart the app.",
        "ai_approved": False,
        "assigned_agent": "Rohit Verma",
        "sla_deadline": "Apr 26, 2026 02:15 PM",
        "sla_display": "1h 40m left",
        "sla_minutes": 100,
        "sla_state": "warning",
        "messages": [],
    },
    "TKT-2026-0009": {
        "id": "TKT-2026-0009",
        "subject": "Custom enterprise invoice split across two billing entities",
        "category": "Billing",
        "predicted_category": "Billing",
        "classifier_confidence": 0.84,
        "priority": "Medium",
        "status": "In Progress",
        "created_at": "Apr 24, 2026 03:40 PM",
        "preview": "Need an invoice split 60/40 between two regional cost centers.",
        "description": "We need our April invoice split 60/40 between our Mumbai and Bengaluru billing entities with separate GST numbers.",
        "customer_name": "Priya Sharma",
        "customer_email": "priya.sharma@example.com",
        "is_premium": False,
        "similarity_score": 0.24,  # Below 0.35 -> triggers "No confident answer"
        "kb_article_id": "KB-201",
        "kb_article_title": "Standard Monthly Billing Cycles",
        "kb_chunk": "Monthly invoices are generated on the 1st of each calendar month and sent to the primary billing email.",
        "ai_suggested_reply": "",
        "ai_approved": False,
        "assigned_agent": "Ananya Iyer",
        "sla_deadline": "Apr 26, 2026 06:00 PM",
        "sla_display": "5h 20m left",
        "sla_minutes": 320,
        "sla_state": "ok",
        "messages": [
            {
                "sender_role": "agent",
                "sender_name": "Ananya Iyer",
                "timestamp": "Apr 24, 2026 04:05 PM",
                "body": "Hello Priya, I have picked up your request and am preparing the split invoice with our billing team.",
            }
        ],
    },
    "TKT-2026-0012": {
        "id": "TKT-2026-0012",
        "subject": "SSO login redirect loop on company workspace",
        "category": "Account",
        "predicted_category": "Account",
        "classifier_confidence": 0.94,
        "priority": "Urgent",
        "status": "Pending Approval",
        "created_at": "Apr 26, 2026 11:05 AM",
        "preview": "SAML SSO keeps redirecting back to the login screen.",
        "description": "Our team is seeing an infinite redirect loop after authenticating via SAML SSO on our workspace.",
        "customer_name": "Rahul Verma",
        "customer_email": "rahul.verma@example.com",
        "is_premium": True,
        "similarity_score": 0.86,
        "kb_article_id": "KB-309",
        "kb_article_title": "Troubleshooting SAML SSO Redirect Loops",
        "kb_chunk": "SAML redirect loops typically occur when the Assertion Consumer Service (ACS) URL in the identity provider does not match the workspace domain or system clock drift exceeds 5 minutes.",
        "ai_suggested_reply": "Please verify that your IdP ACS URL matches https://app.supportdesk.ai/sso/acs exactly and confirm your IdP assertion timestamp is synced via NTP.",
        "ai_approved": False,
        "assigned_agent": "Rohit Verma",
        "sla_deadline": "Apr 26, 2026 12:30 PM",
        "sla_display": "35m left",
        "sla_minutes": 35,
        "sla_state": "critical",
        "messages": [],
    },
    "TKT-2026-0008": {
        "id": "TKT-2026-0008",
        "subject": "Update account recovery email address",
        "category": "Account",
        "predicted_category": "Account",
        "classifier_confidence": 0.89,
        "priority": "Low",
        "status": "Resolved",
        "created_at": "Apr 20, 2026 09:20 AM",
        "preview": "Completed recovery email verification.",
        "description": "I changed my corporate email and need help updating my account recovery address.",
        "customer_name": "Priya Sharma",
        "customer_email": "priya.sharma@example.com",
        "is_premium": False,
        "similarity_score": 0.81,
        "kb_article_id": "KB-118",
        "kb_article_title": "Updating Recovery Email",
        "kb_chunk": "Navigate to Profile > Security Settings to update and verify your recovery email address.",
        "ai_suggested_reply": "Go to Profile > Security Settings, enter your new recovery email, and click the verification link sent to your inbox.",
        "ai_approved": True,
        "assigned_agent": "Rohit Verma",
        "sla_deadline": "Apr 21, 2026 09:20 AM",
        "sla_display": "Completed",
        "sla_minutes": 999,
        "sla_state": "ok",
        "messages": [
            {
                "sender_role": "agent",
                "sender_name": "Rohit Verma",
                "timestamp": "Apr 20, 2026 09:45 AM",
                "body": "We have verified your domain change and enabled the updated recovery email.",
            }
        ],
    },
}

SAMPLE_APPROVALS = [
    {
        "id": "TKT-2026-0012",
        "customer_name": "Rahul Verma",
        "category": "Account",
        "subject": "SSO login redirect loop on company workspace",
        "similarity_score": 0.86,
        "sla_display": "35m left",
        "sla_state": "critical",
        "kb_article_id": "KB-309",
        "kb_article_title": "Troubleshooting SAML SSO Redirect Loops",
        "kb_chunk": "SAML redirect loops typically occur when the Assertion Consumer Service (ACS) URL in the identity provider does not match the workspace domain or system clock drift exceeds 5 minutes.",
        "suggested_reply": "Please verify that your IdP ACS URL matches https://app.supportdesk.ai/sso/acs exactly and confirm your IdP assertion timestamp is synced via NTP.",
    },
    {
        "id": "TKT-2026-0014",
        "customer_name": "Meera Nair",
        "category": "Billing",
        "subject": "Duplicate charge on annual Premium renewal",
        "similarity_score": 0.79,
        "sla_display": "1h 20m left",
        "sla_state": "warning",
        "kb_article_id": "KB-214",
        "kb_article_title": "Handling Duplicate Renewal Charges",
        "kb_chunk": "Duplicate renewal authorizations typically reverse automatically within 3-5 business days; if settled twice, issue a full refund on the duplicate transaction ID.",
        "suggested_reply": "I have checked your renewal billing record. Any duplicate settled charge is refunded automatically within 3–5 business days, and I can confirm your subscription remains active.",
    },
    {
        "id": "TKT-2026-0015",
        "customer_name": "Vikram Desai",
        "category": "Technical",
        "subject": "Webhook signature verification failing with 401",
        "similarity_score": 0.74,
        "sla_display": "3h 10m left",
        "sla_state": "ok",
        "kb_article_id": "KB-412",
        "kb_article_title": "Webhook HMAC Signature Verification",
        "kb_chunk": "Compute HMAC-SHA256 over the raw UTF-8 request body using your workspace signing secret and compare against the X-SupportDesk-Signature header.",
        "suggested_reply": "Ensure you compute the HMAC-SHA256 digest over the raw unparsed request body bytes rather than re-serialized JSON, then compare against X-SupportDesk-Signature.",
    },
]

SAMPLE_USERS = [
    {"id": 1, "name": "Rahul Verma", "email": "rahul.verma@example.com", "joined_at": "Jan 14, 2026", "ticket_count": 9, "is_premium": True},
    {"id": 2, "name": "Priya Sharma", "email": "priya.sharma@example.com", "joined_at": "Feb 03, 2026", "ticket_count": 4, "is_premium": False},
    {"id": 3, "name": "Meera Nair", "email": "meera.nair@example.com", "joined_at": "Feb 19, 2026", "ticket_count": 6, "is_premium": True},
    {"id": 4, "name": "Amit Kumar", "email": "amit.kumar@example.com", "joined_at": "Mar 11, 2026", "ticket_count": 2, "is_premium": False},
    {"id": 5, "name": "Neha Patel", "email": "neha.patel@example.com", "joined_at": "Apr 02, 2026", "ticket_count": 3, "is_premium": False},
]

SAMPLE_AGENTS = [
    {"id": 101, "name": "Rohit Verma", "email": "rohit.verma@supportdesk.ai", "department": "Technical", "assigned_count": 7, "is_active": True},
    {"id": 102, "name": "Ananya Iyer", "email": "ananya.iyer@supportdesk.ai", "department": "Billing", "assigned_count": 5, "is_active": True},
    {"id": 103, "name": "Karan Malhotra", "email": "karan.m@supportdesk.ai", "department": "Account", "assigned_count": 4, "is_active": True},
    {"id": 104, "name": "Sneha Joshi", "email": "sneha.j@supportdesk.ai", "department": "General", "assigned_count": 0, "is_active": False},
]


# ---------------------------------------------------------------------------
# Public & Auth Preview Routes
# ---------------------------------------------------------------------------
@app.route("/", methods=["GET", "POST"])
def index():
    return render_template("index.html")


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/help")
def help():
    return render_template("help.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    role = request.args.get("role", "customer")
    if request.method == "POST":
        selected_role = request.form.get("role", "customer")
        if selected_role == "admin":
            return redirect(url_for("admin_dashboard"))
        if selected_role == "agent":
            return redirect(url_for("agent_dashboard"))
        return redirect(url_for("customer_dashboard"))
    return render_template("auth/login.html", selected_role=role)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        flash("Preview mode: Customer registration form submitted.", "success")
        return redirect(url_for("login", role="customer"))
    return render_template("auth/register.html")


@app.route("/auth/google", methods=["GET", "POST"])
def google_login():
    # UI PREVIEW ONLY: Replace with real Flask Google OAuth 2.0 flow in production.
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not (email.endswith("@gmail.com") or email.endswith("@googlemail.com")) or "@" not in email:
            flash("Please enter a valid Gmail address (e.g. yourname@gmail.com).", "error")
            return render_template("auth/google_signin.html", prefill_email=email)

        local_part = email.split("@")[0]
        auto_name = " ".join(part for part in local_part.replace(".", " ").replace("_", " ").replace("-", " ").split() if not part.isdigit()).title()
        display_name = (request.form.get("name") or "").strip() or auto_name or local_part

        session["preview_customer"] = {
            "name": display_name,
            "email": email,
            "role_label": "Customer (Google)",
            "is_premium": False,
            "avatar": "images/avatars/customer.svg",
        }
        return redirect(url_for("customer_dashboard"))
    return render_template("auth/google_signin.html")


@app.route("/logout")
def logout():
    session.pop("preview_customer", None)
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Customer Portal Preview Routes
# ---------------------------------------------------------------------------
def _get_preview_customer():
    return session.get(
        "preview_customer",
        {"name": "Priya Sharma", "role_label": "Customer", "is_premium": False, "avatar": "images/avatars/customer.svg"},
    )


@app.route("/customer/dashboard")
def customer_dashboard():
    user = _get_preview_customer()
    customer_tickets = [SAMPLE_TICKETS["TKT-2026-0010"], SAMPLE_TICKETS["TKT-2026-0009"], SAMPLE_TICKETS["TKT-2026-0008"]]
    stats = {"total": 3, "open": 2, "resolved": 1}
    return render_template("customer/dashboard.html", current_user=user, tickets=customer_tickets, stats=stats)


@app.route("/customer/tickets")
def my_tickets():
    user = _get_preview_customer()
    customer_tickets = list(SAMPLE_TICKETS.values())
    return render_template("customer/my_tickets.html", current_user=user, tickets=customer_tickets)


@app.route("/customer/tickets/new", methods=["GET", "POST"])
def create_ticket():
    user = _get_preview_customer()
    if request.method == "POST":
        return redirect(url_for("customer_ticket_details", ticket_id="TKT-2026-0010"))
    return render_template("customer/create_ticket.html", current_user=user)


@app.route("/customer/tickets/<ticket_id>", methods=["GET", "POST"])
def customer_ticket_details(ticket_id):
    ticket = SAMPLE_TICKETS.get(ticket_id, SAMPLE_TICKETS["TKT-2026-0010"])
    user = {
        "name": ticket["customer_name"],
        "role_label": "Customer",
        "is_premium": ticket["is_premium"],
        "avatar": "images/avatars/customer.svg",
    }
    return render_template("customer/ticket_details.html", current_user=user, ticket=ticket)


# ---------------------------------------------------------------------------
# Agent Portal Preview Routes
# ---------------------------------------------------------------------------
@app.route("/agent/dashboard")
def agent_dashboard():
    user = {"name": "Rohit Verma", "role_label": "Support Agent", "avatar": "images/avatars/agent.svg"}
    tickets = list(SAMPLE_TICKETS.values())
    stats = {"total": 18, "open": 9, "urgent": 3, "pending_approval": len(SAMPLE_APPROVALS)}
    return render_template(
        "agent/dashboard.html",
        current_user=user,
        tickets=tickets,
        stats=stats,
        pending_approval_count=len(SAMPLE_APPROVALS),
    )


@app.route("/agent/tickets/<ticket_id>", methods=["GET", "POST"])
def agent_ticket_details(ticket_id):
    user = {"name": "Rohit Verma", "role_label": "Support Agent", "avatar": "images/avatars/agent.svg"}
    ticket = SAMPLE_TICKETS.get(ticket_id, SAMPLE_TICKETS["TKT-2026-0010"])
    return render_template(
        "agent/ticket_details.html",
        current_user=user,
        ticket=ticket,
        pending_approval_count=len(SAMPLE_APPROVALS),
    )


@app.route("/agent/pending-approvals")
def pending_approvals():
    user = {"name": "Rohit Verma", "role_label": "Support Agent", "avatar": "images/avatars/agent.svg"}
    return render_template(
        "agent/pending_approvals.html",
        current_user=user,
        approvals=SAMPLE_APPROVALS,
        pending_approval_count=len(SAMPLE_APPROVALS),
    )


@app.route("/agent/tickets/<ticket_id>/reply", methods=["GET", "POST"])
def reply_ticket(ticket_id):
    user = {"name": "Rohit Verma", "role_label": "Support Agent", "avatar": "images/avatars/agent.svg"}
    ticket = SAMPLE_TICKETS.get(ticket_id, SAMPLE_TICKETS["TKT-2026-0010"])
    if request.method == "POST":
        return redirect(url_for("agent_ticket_details", ticket_id=ticket_id))
    return render_template(
        "agent/reply_ticket.html",
        current_user=user,
        ticket=ticket,
        pending_approval_count=len(SAMPLE_APPROVALS),
    )


# ---------------------------------------------------------------------------
# Admin Portal Preview Routes
# ---------------------------------------------------------------------------
@app.route("/admin/dashboard")
def admin_dashboard():
    user = {"name": "Admin User", "role_label": "Administrator", "avatar": "images/avatars/admin.svg"}
    stats = {
        "total_customers": 245,
        "premium_customers": 78,
        "normal_customers": 167,
        "total_agents": 14,
        "active_agents": 12,
        "total_tickets": 1248,
        "open_tickets": 64,
    }
    return render_template("admin/dashboard.html", current_user=user, stats=stats, recent_users=SAMPLE_USERS[:4])


@app.route("/admin/users")
def manage_users():
    user = {"name": "Admin User", "role_label": "Administrator", "avatar": "images/avatars/admin.svg"}
    return render_template("admin/manage_users.html", current_user=user, users=SAMPLE_USERS)


@app.route("/admin/agents")
def manage_agents():
    user = {"name": "Admin User", "role_label": "Administrator", "avatar": "images/avatars/admin.svg"}
    return render_template("admin/manage_agents.html", current_user=user, agents=SAMPLE_AGENTS)


@app.route("/admin/agents/new", methods=["GET", "POST"])
def create_agent():
    user = {"name": "Admin User", "role_label": "Administrator", "avatar": "images/avatars/admin.svg"}
    if request.method == "POST":
        return redirect(url_for("manage_agents"))
    return render_template("admin/create_agent.html", current_user=user)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
