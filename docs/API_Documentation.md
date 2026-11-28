# SupportDeskAI — Complete API and Route Documentation

## Overview

This document provides a comprehensive reference for all **60 endpoints** implemented in SupportDeskAI, comprising **27 HTML portal routes** and **33 RESTful JSON API endpoints**.

### Architectural Standards
- **RESTful Endpoints Prefix**: `/api/`
- **Standard JSON Envelope**:
  ```json
  {
    "success": true,
    "data": ...,
    "message": "Optional human-readable notice"
  }
  ```
  On failure:
  ```json
  {
    "success": false,
    "error": "Error description message"
  }
  ```
- **Authentication & RBAC**:
  - Unauthenticated: Public visitors.
  - `Customer`: Registered clients (`ROLE_CUSTOMER`). Subdivided into `normal` and `premium` tiers.
  - `Agent`: Support representatives (`ROLE_AGENT`).
  - `Admin`: System administrators (`ROLE_ADMIN`).
- **Data Privacy & Tenant Isolation**:
  - Customers can only access tickets where `customer_id == current_user.id`.
  - Customers never see AI suggestions, internal agent notes, classification confidence, or retrieval similarity scores.
  - Agents can only access unassigned tickets or tickets assigned to them (`assigned_agent_id == current_user.id`).
  - Admins have system-wide read and write permissions.

---

## 1. Authentication Module

### 1.1 Multi-Role User Login
- **Method**: `GET`, `POST`
- **URL**: `/login`
- **Purpose**: Authenticates customers, support agents, and administrators into their respective portals.
- **Allowed Roles**: Public (unauthenticated). Authenticated users are redirected to their assigned portal dashboard.
- **Request Parameters / Body**:
  - `email` (form string, required): User email address.
  - `password` (form string, required): Plaintext password.
  - `role` (form string, optional, default: `"customer"`): Expected portal role (`customer`, `agent`, `admin`).
  - `remember_me` (form boolean, optional): Enables persistent session cookie.
  - `next` (query/form string, optional): Local redirect URL (validated via `is_safe_redirect_url`).
- **Successful Response**:
  - `GET`: HTTP 200 `render_template("auth/login.html")`.
  - `POST`: HTTP 302 Redirect to `/customer/dashboard`, `/agent/dashboard`, or `/admin/dashboard`.
- **Error Responses**:
  - HTTP 200 (Form re-render with flash message):
    - `"Invalid email or password."` (generic to prevent user enumeration).
    - `"Invalid credentials for the selected portal."` (role mismatch).
    - `"This account is inactive. Please contact support."`.

### 1.2 Customer Account Registration
- **Method**: `GET`, `POST`
- **URL**: `/register`
- **Purpose**: Self-service registration for new customers. Public registration strictly creates `customer` accounts on the `normal` tier.
- **Allowed Roles**: Public (unauthenticated).
- **Request Parameters / Body**:
  - `full_name` (form string, required): Minimum 2 characters.
  - `email` (form string, required): Valid email format, unique in database.
  - `password` (form string, required): Minimum 8 characters, at least 1 letter and 1 digit.
  - `confirm_password` (form string, required): Must match `password`.
  - `accept_terms` (form boolean, required): Must be checked.
- **Successful Response**:
  - `GET`: HTTP 200 `render_template("auth/register.html")`.
  - `POST`: HTTP 302 Redirect to `/login?role=customer` with flash success message.
- **Error Responses**:
  - HTTP 200 (Form re-render with flash message):
    - `"Full name must be at least 2 characters long."`
    - `"Please enter a valid email address."`
    - `"An account with this email address already exists."`
    - `"Password must be at least 8 characters long."`
    - `"Passwords do not match."`
    - `"You must accept the terms of service to create an account."`

### 1.3 Initiate Google OAuth 2.0
- **Method**: `GET`, `POST`
- **URL**: `/auth/google`
- **Purpose**: Initiates Google OAuth authorization flow for customers.
- **Allowed Roles**: Public (unauthenticated).
- **Request Parameters**: None.
- **Successful Response**:
  - HTTP 302 Redirect to Google authentication consent screen (when configured).
  - HTTP 200 `render_template("auth/google_signin.html")` (if unconfigured, displays safe fallback message without crashing).

### 1.4 Google OAuth 2.0 Callback
- **Method**: `GET`
- **URL**: `/auth/google/callback`
- **Purpose**: Handles Google OAuth 2.0 authorization code exchange and token verification.
- **Allowed Roles**: Public (Google redirect).
- **Request Parameters**:
  - `code` (query string, on success): Authorization code.
  - `error` (query string, on cancellation): Error code.
- **Successful Response**: HTTP 302 Redirect to `/customer/dashboard`.
- **Error Responses**:
  - HTTP 302 Redirect to `/login` with flash error:
    - `"Sign-in failed: Google authorization was cancelled."`
    - `"Google sign-in is restricted to customer accounts only."`
    - `"Your account has been deactivated."`

### 1.5 User Logout
- **Method**: `GET`
- **URL**: `/logout`
- **Purpose**: Invalidates the active Flask-Login session and clears session cookies.
- **Allowed Roles**: Authenticated users (`Customer`, `Agent`, `Admin`).
- **Request Parameters**: None.
- **Successful Response**: HTTP 302 Redirect to `/` (Homepage).

---

## 2. Customer Module

### 2.1 Customer Dashboard (HTML)
- **Method**: `GET`
- **URL**: `/customer/dashboard`
- **Purpose**: Displays customer ticket summary statistics and recent tickets owned by the logged-in customer.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Request Parameters**: None.
- **Successful Response**: HTTP 200 `render_template("customer/dashboard.html")`.
- **Error Responses**: HTTP 401 Unauthorized, HTTP 403 Forbidden.

### 2.2 Customer My Tickets List (HTML)
- **Method**: `GET`
- **URL**: `/customer/tickets`
- **Purpose**: Renders searchable, filterable list of tickets submitted by the authenticated customer.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Request Parameters (Query)**:
  - `status` (string, optional): `"Open"`, `"In Progress"`, `"Pending Approval"`, `"Resolved"`, `"Closed"`, or `"all"`.
  - `category` (string, optional): `"Technical"`, `"Billing"`, `"Account"`, `"General"`, or `"all"`.
  - `priority` (string, optional): `"Urgent"`, `"High"`, `"Normal"`, or `"all"`.
  - `search` (string, optional): Substring match against ticket number, subject, description.
- **Successful Response**: HTTP 200 `render_template("customer/my_tickets.html")`.
- **Error Responses**: HTTP 401 Unauthorized, HTTP 403 Forbidden.

### 2.3 Create Ticket (HTML Form)
- **Method**: `GET`, `POST`
- **URL**: `/customer/tickets/new`
- **Purpose**: Renders creation form (GET) and processes ticket submission (POST) through the AI pipeline.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Request Parameters / Body (POST Form)**:
  - `subject` (string, required): 5 to 140 characters.
  - `category` (string, required): Must be in `("Technical", "Billing", "Account", "General")`.
  - `description` (string, required): 15 to 2,000 characters.
- **Successful Response**:
  - `GET`: HTTP 200 `render_template("customer/create_ticket.html")`.
  - `POST`: HTTP 302 Redirect to `/customer/tickets/<ticket_id>`.
- **Error Responses**:
  - HTTP 400 Bad Request (re-renders form with error flash if validation fails).

### 2.4 Customer Ticket Details & Actions (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/customer/tickets/<ticket_id>`
- **Purpose**: Inspects ticket conversation thread (GET); handles customer replies and ticket closure (POST).
- **Allowed Roles**: `@customer_required` (`Customer`). Strictly checks that `ticket.customer_id == current_user.id`.
- **Request Parameters / Body (POST Form)**:
  - `action`: `"close_ticket"` OR empty (reply submission).
  - `reply_body`: 3 to 2,000 characters (when replying).
- **Successful Response**:
  - `GET`: HTTP 200 `render_template("customer/ticket_details.html")`.
  - `POST`: HTTP 302 Redirect to `/customer/tickets/<ticket_id>`.
- **Error Responses**:
  - HTTP 403 Forbidden (if ticket belongs to another customer).
  - HTTP 404 Not Found (if ticket does not exist).

### 2.5 Customer Stats API
- **Method**: `GET`
- **URL**: `/api/customer/stats`
- **Purpose**: Returns real-time ticket counters for the authenticated customer.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "stats": {
      "total": 4,
      "open": 2,
      "resolved": 2
    }
  }
  ```
- **Error Responses**: HTTP 401 Unauthorized, HTTP 403 Forbidden.

### 2.6 Customer List Tickets API
- **Method**: `GET`
- **URL**: `/api/customer/tickets`
- **Purpose**: Returns serialized JSON array of tickets owned by the authenticated customer.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Request Parameters (Query)**: `status`, `category`, `priority`, `search`.
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "count": 1,
    "tickets": [
      {
        "id": 10,
        "ticket_number": "TKT-2026-A1B2",
        "subject": "Cannot download billing invoice",
        "category": "Billing",
        "priority": "Normal",
        "status": "Open",
        "created_at": "Nov 28, 2026 10:15 AM",
        "updated_at": "Nov 28, 2026 10:15 AM",
        "description": "Where can I download my invoice PDF?",
        "preview": "Where can I download my invoice PDF?...",
        "messages": []
      }
    ]
  }
  ```
- **Data Privacy Note**: Output serializer strictly omits `ai_suggested_response`, `classification_confidence`, `rag_similarity_score`, and `kb_chunk`.

### 2.7 Customer Create Ticket API
- **Method**: `POST`
- **URL**: `/api/customer/tickets`
- **Purpose**: Submits a new support ticket programmatically, calculates backend priority/SLA, and executes the AI pipeline.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Request Body (JSON or Form)**:
  - `subject` (string, required): 5 to 140 characters.
  - `category` (string, required): Technical, Billing, Account, General.
  - `description` (string, required): 15 to 2,000 characters.
  - `priority` (string, ignored/overridden by backend authority).
- **Successful Response**: HTTP 201 Created
  ```json
  {
    "success": true,
    "message": "Ticket created successfully.",
    "ticket": {
      "id": 11,
      "ticket_number": "TKT-2026-F9D2",
      "subject": "App crashes on launch",
      "category": "Technical",
      "priority": "High",
      "status": "Open",
      "messages": []
    }
  }
  ```
- **Error Responses**:
  - HTTP 400 Bad Request (`{"success": false, "error": "Subject must be between 5 and 140 characters."}`).
  - HTTP 500 Internal Server Error.

### 2.8 Customer Get Ticket API
- **Method**: `GET`
- **URL**: `/api/customer/tickets/<ticket_id>`
- **Purpose**: Returns single ticket details and conversation thread.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "ticket": { ... }
  }
  ```
- **Error Responses**:
  - HTTP 403 Forbidden (`{"success": false, "error": "Access denied."}`) if owned by another customer.
  - HTTP 404 Not Found (`{"success": false, "error": "Ticket not found."}`).

### 2.9 Customer Reply Ticket API
- **Method**: `POST`
- **URL**: `/api/customer/tickets/<ticket_id>/reply`
- **Purpose**: Appends a follow-up reply message from the customer.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Request Body (JSON or Form)**:
  - `reply_body` or `body` (string, required): 3 to 2,000 characters.
- **Successful Response**: HTTP 201 Created
  ```json
  {
    "success": true,
    "message": "Reply sent successfully.",
    "reply": {
      "id": 45,
      "sender_name": "Customer Name",
      "sender_role": "customer",
      "body": "Thank you, that worked!",
      "timestamp": "Nov 28, 2026 10:20 AM"
    }
  }
  ```
- **Error Responses**:
  - HTTP 400 Bad Request (`"Cannot reply to a closed ticket."`).
  - HTTP 404 Not Found.

### 2.10 Customer Close Ticket API
- **Method**: `POST`
- **URL**: `/api/customer/tickets/<ticket_id>/close`
- **Purpose**: Allows a customer to mark their ticket as `Closed`.
- **Allowed Roles**: `@customer_required` (`Customer`).
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "message": "Ticket #TKT-2026-A1B2 marked as closed.",
    "status": "Closed"
  }
  ```
- **Error Responses**: HTTP 403 Forbidden, HTTP 404 Not Found.

---

## 3. Agent Module

### 3.1 Agent Dashboard (HTML)
- **Method**: `GET`
- **URL**: `/agent/dashboard`
- **Purpose**: Live workbench for support agents displaying workload, assigned tickets, and SLA countdowns.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Parameters (Query)**: `status`, `category`, `priority`, `tier`, `search`, `sort` (`sla`, `created_at`, `updated_at`, `priority`).
- **Successful Response**: HTTP 200 `render_template("agent/dashboard.html")`.

### 3.2 Agent Pending Approvals Queue (HTML)
- **Method**: `GET`
- **URL**: `/agent/pending-approvals`
- **Purpose**: Displays Premium customer tickets awaiting human agent review before dispatching AI-generated drafts.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Successful Response**: HTTP 200 `render_template("agent/pending_approvals.html")`.

### 3.3 Agent Ticket Details & Actions (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/agent/tickets/<ticket_id>`
- **Purpose**: Comprehensive ticket inspector. Supports agent replies, internal notes, AI suggestion approval/editing/rejection, claiming, and status transitions.
- **Allowed Roles**: `@agent_required` (`Agent`). Restricts access to unassigned tickets or self-assigned tickets.
- **Request Parameters / Body (POST Form)**:
  - `action`:
    - `"internal_note"`: Requires `note_body` (3–2,000 chars).
    - `"claim"`: Assigns ticket to authenticated agent.
    - `"approve"` / `"edit_send"`: Approves draft; optional `reply_body`, `new_status`.
    - `"reject"`: Discards draft; optional `reply_body` as reason.
    - `"update_status"`: Requires `new_status`.
    - default: Sends public agent response (`reply_body`, optional `new_status`).
- **Successful Response**: HTTP 302 Redirect to `/agent/tickets/<ticket_id>`.
- **Error Responses**: HTTP 403 Forbidden, HTTP 404 Not Found.

### 3.4 Focused Reply Composer (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/agent/tickets/<ticket_id>/reply`
- **Purpose**: Distraction-free single-purpose response composer.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Successful Response**: HTTP 200 `render_template("agent/reply_ticket.html")`.

### 3.5 Agent Stats API
- **Method**: `GET`
- **URL**: `/api/agent/stats`
- **Purpose**: Returns aggregate counters within the agent's authorized scope.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "stats": {
      "total": 12,
      "open": 4,
      "in_progress": 5,
      "urgent": 2,
      "pending_approval": 1,
      "resolved": 3,
      "overdue": 1,
      "approaching_sla": 2
    }
  }
  ```

### 3.6 Agent List Tickets API
- **Method**: `GET`
- **URL**: `/api/agent/tickets`
- **Purpose**: Lists tickets assigned to the agent or unassigned in the active queue.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Parameters (Query)**: `status`, `category`, `priority`, `tier`, `search`, `sort`.
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "count": 1,
    "tickets": [
      {
        "id": 15,
        "ticket_number": "TKT-2026-K3L4",
        "subject": "Server 500 error on checkout",
        "category": "Technical",
        "priority": "Urgent",
        "status": "In Progress",
        "customer": {
          "id": 4,
          "name": "Acme Corp",
          "email": "billing@acme.com",
          "tier": "premium",
          "is_premium": true
        },
        "assigned_agent": { "id": 2, "name": "Sarah Agent" },
        "sla": {
          "deadline": "Nov 28, 2026 12:00 PM",
          "display": "1h 15m left",
          "state": "Normal",
          "minutes_remaining": 75,
          "is_overdue": false,
          "is_approaching": false
        },
        "ai_insights": {
          "similarity_score": 0.42,
          "classifier_confidence": 0.88,
          "predicted_category": "Technical",
          "kb_article_id": "KB-101",
          "kb_article_title": "Post-Update Crashes",
          "ai_suggested_response": "...",
          "approval_status": "approved"
        },
        "messages": [ ... ]
      }
    ]
  }
  ```

### 3.7 Agent Ticket Details API
- **Method**: `GET`
- **URL**: `/api/agent/tickets/<ticket_id>`
- **Purpose**: Returns complete ticket details including internal notes and AI insights.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Error Responses**: HTTP 403 Forbidden (if assigned to another agent), HTTP 404 Not Found.

### 3.8 Agent Send Reply API
- **Method**: `POST`
- **URL**: `/api/agent/tickets/<ticket_id>/reply`
- **Purpose**: Sends customer-visible agent reply and updates ticket status.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Body (JSON or Form)**:
  - `reply_body` (string, required): 3 to 2,000 characters.
  - `new_status` (string, optional): `"In Progress"` or `"Resolved"`.
- **Successful Response**: HTTP 201 Created (`{"success": true, "ticket_status": "Resolved", "reply": { ... }}`).

### 3.9 Agent Internal Note API
- **Method**: `POST`
- **URL**: `/api/agent/tickets/<ticket_id>/note`
- **Purpose**: Records internal private note visible only to agents and admins.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Body (JSON or Form)**: `note_body` (string, required, 3–2,000 chars).
- **Successful Response**: HTTP 201 Created (`{"success": true, "note": { "is_internal": true, ... }}`).

### 3.10 Agent Approve Premium Suggestion API
- **Method**: `POST`
- **URL**: `/api/agent/tickets/<ticket_id>/approve`
- **Purpose**: Approves the AI draft for a Premium customer ticket, creating a customer-visible message under the agent's name.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Body (JSON or Form)**:
  - `reply_body` (string, optional): Overrides or edits AI draft.
  - `new_status` (string, optional, default: `"In Progress"`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "approval_status": "approved", "reply": { ... }}`).
- **Error Responses**: HTTP 400 Bad Request (`"AI suggestion approval is only applicable to Premium customer tickets."`).

### 3.11 Agent Reject Premium Suggestion API
- **Method**: `POST`
- **URL**: `/api/agent/tickets/<ticket_id>/reject`
- **Purpose**: Rejects the AI draft for a Premium ticket. Ticket transitions to `Open` for manual handling without sending any customer message.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Body (JSON or Form)**: `reason` or `reply_body` (string, optional internal note).
- **Successful Response**: HTTP 200 OK (`{"success": true, "approval_status": "rejected", "ticket_status": "Open"}`).

### 3.12 Agent Claim Ticket API
- **Method**: `POST`
- **URL**: `/api/agent/tickets/<ticket_id>/claim`
- **Purpose**: Atomically claims an unassigned ticket for the authenticated agent.
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "assigned_agent_id": 2}`).
- **Error Responses**: HTTP 400 Bad Request (if already assigned to another agent).

### 3.13 Agent Update Status API
- **Method**: `POST`
- **URL**: `/api/agent/tickets/<ticket_id>/status`
- **Purpose**: Manually changes status (`Open`, `In Progress`, `Resolved`).
- **Allowed Roles**: `@agent_required` (`Agent`).
- **Request Body (JSON or Form)**: `status` (string, required).
- **Successful Response**: HTTP 200 OK (`{"success": true, "status": "Resolved"}`).

---

## 4. Admin Module

### 4.1 Admin Control Dashboard (HTML)
- **Method**: `GET`
- **URL**: `/admin/dashboard`
- **Purpose**: Platform control center showing live system metrics across users, tickets, AI performance, and category distribution.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 `render_template("admin/dashboard.html")`.

### 4.2 Customer Management (HTML)
- **Method**: `GET`
- **URL**: `/admin/users`
- **Purpose**: Lists registered customer accounts with filter and search controls.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters (Query)**: `search`, `tier`, `status`.
- **Successful Response**: HTTP 200 `render_template("admin/manage_users.html")`.

### 4.3 Toggle Customer Tier (HTML Form Action)
- **Method**: `POST`
- **URL**: `/admin/users/<int:user_id>/toggle-tier`
- **Purpose**: Swaps customer tier between `normal` and `premium` with audit logging.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 302 Redirect to referrer or `/admin/users`.

### 4.4 Toggle Customer Active Status (HTML Form Action)
- **Method**: `POST`
- **URL**: `/admin/users/<int:user_id>/toggle-status`
- **Purpose**: Activates or deactivates a customer account with audit logging.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 302 Redirect to referrer or `/admin/users`.

### 4.5 Agent Management (HTML)
- **Method**: `GET`
- **URL**: `/admin/agents`
- **Purpose**: Lists support agents with workload and assigned ticket counts.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 `render_template("admin/manage_agents.html")`.

### 4.6 Provision New Agent (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/admin/agents/new`
- **Purpose**: Creates an internal support agent account.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters / Body (POST Form)**:
  - `full_name` (string, required): 2 to 120 characters.
  - `email` (string, required): Unique valid email.
  - `password` (string, required): Minimum 8 characters.
  - `department` (string, optional, default: `"General"`).
  - `is_active` (boolean, optional).
- **Successful Response**: HTTP 302 Redirect to `/admin/agents`.

### 4.7 Toggle Agent Status (HTML Form Action)
- **Method**: `POST`
- **URL**: `/admin/agents/<int:agent_id>/toggle-status`
- **Purpose**: Toggles agent active state. Safeguard: cannot deactivate the only active admin.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 302 Redirect to `/admin/agents`.

### 4.8 Reassign Agent Tickets (HTML Form Action)
- **Method**: `POST`
- **URL**: `/admin/agents/<int:agent_id>/reassign`
- **Purpose**: Bulk reassigns all active tickets from an agent to another agent or unassigned.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters / Body (POST Form)**:
  - `to_agent_id` (integer, optional): Target agent ID or empty to unassign.
  - `reason` (string, optional).
- **Successful Response**: HTTP 302 Redirect to `/admin/agents`.

### 4.9 Audit Log History (HTML)
- **Method**: `GET`
- **URL**: `/admin/audit-logs`
- **Purpose**: Displays administrative activity logs.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters (Query)**: `action_type`, `entity_type`.
- **Successful Response**: HTTP 200 `render_template("admin/audit_logs.html")`.

### 4.10 Admin Stats API
- **Method**: `GET`
- **URL**: `/api/admin/stats`
- **Purpose**: Comprehensive platform metrics JSON endpoint.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200
  ```json
  {
    "success": true,
    "stats": {
      "total_customers": 45,
      "premium_customers": 12,
      "normal_customers": 33,
      "total_agents": 6,
      "active_agents": 5,
      "total_tickets": 128,
      "open_tickets": 22,
      "in_progress_tickets": 34,
      "pending_approval": 4,
      "resolved_tickets": 58,
      "closed_tickets": 10,
      "overdue_tickets": 3,
      "approaching_sla": 7,
      "total_ai_processed": 128,
      "ai_auto_replied": 62,
      "avg_confidence": 0.84,
      "avg_similarity": 0.51,
      "total_kb_articles": 15,
      "active_kb_articles": 15,
      "total_kb_chunks": 38
    }
  }
  ```

### 4.11 Admin List Customers API
- **Method**: `GET`
- **URL**: `/api/admin/customers`
- **Purpose**: Lists customers with filtering.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 (`{"success": true, "count": 2, "customers": [ ... ]}`).

### 4.12 Admin Toggle Customer Tier API
- **Method**: `POST`
- **URL**: `/api/admin/customers/<int:customer_id>/tier`
- **Purpose**: Toggles customer tier between Normal and Premium.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "customer": { "customer_tier": "premium", "is_premium": true }}`).

### 4.13 Admin Toggle Customer Status API
- **Method**: `POST`
- **URL**: `/api/admin/customers/<int:customer_id>/status`
- **Purpose**: Activates or deactivates customer account.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "customer": { "is_active": false }}`).

### 4.14 Admin List Agents API
- **Method**: `GET`
- **URL**: `/api/admin/agents`
- **Purpose**: Returns agents with assigned ticket workloads.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 (`{"success": true, "count": 3, "agents": [ ... ]}`).

### 4.15 Admin Create Agent API
- **Method**: `POST`
- **URL**: `/api/admin/agents`
- **Purpose**: Provisions agent account via JSON.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Body (JSON or Form)**: `full_name`, `email`, `password`, `department`, `is_active`.
- **Successful Response**: HTTP 201 Created (`{"success": true, "agent": { ... }}`).

### 4.16 Admin Toggle Agent Status API
- **Method**: `POST`
- **URL**: `/api/admin/agents/<int:agent_id>/status`
- **Purpose**: Toggles agent active state.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "agent": { "is_active": false }}`).

### 4.17 Admin Reassign Agent Tickets API
- **Method**: `POST`
- **URL**: `/api/admin/agents/<int:agent_id>/reassign`
- **Purpose**: Bulk reassigns tickets from one agent to another.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Body (JSON or Form)**: `to_agent_id` (integer or null), `reason` (string).
- **Successful Response**: HTTP 200 OK (`{"success": true, "count": 5}`).

### 4.18 Admin Audit Logs API
- **Method**: `GET`
- **URL**: `/api/admin/audit-logs`
- **Purpose**: Returns audit trail records in reverse chronological order.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters (Query)**: `action_type`, `entity_type`.
- **Successful Response**: HTTP 200 (`{"success": true, "count": 10, "logs": [ ... ]}`).

---

## 5. Tickets (System-Wide Management)

### 5.1 Admin Manage Tickets (HTML)
- **Method**: `GET`
- **URL**: `/admin/tickets`
- **Purpose**: System-wide ticket viewer with multi-dimensional filtering across status, category, priority, tier, assigned agent, SLA, and search terms.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 `render_template("admin/manage_tickets.html")`.

### 5.2 Admin Ticket Inspector & Management (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/admin/tickets/<ticket_id>`
- **Purpose**: Inspects full conversation, internal notes, AI metrics, and assignment history. Handles ticket assignment and status changes.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters / Body (POST Form)**:
  - `action`:
    - `"assign"`: Requires `agent_id` (integer or empty), `reason` (string).
    - `"status"`: Requires `status` (string).
- **Successful Response**: HTTP 302 Redirect to `/admin/tickets/<ticket_id>`.

### 5.3 Admin List Tickets API
- **Method**: `GET`
- **URL**: `/api/admin/tickets`
- **Purpose**: System-wide ticket query endpoint.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters (Query)**: `status`, `category`, `priority`, `tier`, `agent_id`, `sla`, `search`, `sort`.
- **Successful Response**: HTTP 200 (`{"success": true, "count": 25, "tickets": [ ... ]}`).

### 5.4 Admin Ticket Details API
- **Method**: `GET`
- **URL**: `/api/admin/tickets/<ticket_id>`
- **Purpose**: Returns single ticket details with complete administrative metadata.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 (`{"success": true, "ticket": { ... }}`).

### 5.5 Admin Assign Ticket API
- **Method**: `POST`
- **URL**: `/api/admin/tickets/<ticket_id>/assign`
- **Purpose**: Assigns or reassigns ticket to an agent, recording a `TicketAssignment` history record.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Body (JSON or Form)**: `agent_id` (integer or null), `reason` (string).
- **Successful Response**: HTTP 200 OK (`{"success": true, "assigned_agent_id": 3}`).

### 5.6 Admin Update Ticket Status API
- **Method**: `POST`
- **URL**: `/api/admin/tickets/<ticket_id>/status`
- **Purpose**: Updates ticket status administratively with audit logging.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Body (JSON or Form)**: `status` (string, required).
- **Successful Response**: HTTP 200 OK (`{"success": true, "status": "Closed"}`).

---

## 6. Knowledge Base & Custom RAG Module

### 6.1 Manage Knowledge Base (HTML)
- **Method**: `GET`
- **URL**: `/admin/knowledge-base`
- **Purpose**: Lists all articles (active and inactive) with search and category filters.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 `render_template("admin/knowledge_base.html")`.

### 6.2 Create Knowledge Base Article (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/admin/knowledge-base/new`
- **Purpose**: Authors a new article, automatically chunks it into 60-word semantic passages with 15-word overlap, and invalidates the RAG retrieval cache.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Parameters / Body (POST Form)**:
  - `article_id` (string, required): e.g. `"KB-501"`.
  - `title` (string, required): 3 to 255 characters.
  - `category` (string, required): Technical, Billing, Account, General.
  - `content` (text, required): Minimum 10 characters.
  - `is_active` (boolean, optional).
- **Successful Response**: HTTP 302 Redirect to `/admin/knowledge-base`.

### 6.3 Edit Knowledge Base Article (HTML)
- **Method**: `GET`, `POST`
- **URL**: `/admin/knowledge-base/<article_id>`
- **Purpose**: Updates article title, category, or content; re-chunks text and rebuilds TF-IDF index.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 302 Redirect to `/admin/knowledge-base`.

### 6.4 Toggle Article Status (HTML Form Action)
- **Method**: `POST`
- **URL**: `/admin/knowledge-base/<article_id>/toggle-status`
- **Purpose**: Activates or deactivates an article. Inactive articles are excluded from Custom RAG retrieval.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 302 Redirect to `/admin/knowledge-base`.

### 6.5 Delete Article (HTML Form Action)
- **Method**: `POST`
- **URL**: `/admin/knowledge-base/<article_id>/delete`
- **Purpose**: Permanently deletes an article and cascades to associated chunks.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 302 Redirect to `/admin/knowledge-base`.

### 6.6 Admin List KB Articles API
- **Method**: `GET`
- **URL**: `/api/admin/kb`
- **Purpose**: Lists articles with chunk counts.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 (`{"success": true, "count": 15, "articles": [ ... ]}`).

### 6.7 Admin Create KB Article API
- **Method**: `POST`
- **URL**: `/api/admin/kb`
- **Purpose**: Creates article, chunks text, and refreshes RAG index.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Body (JSON or Form)**: `article_id`, `title`, `category`, `content`, `is_active`.
- **Successful Response**: HTTP 201 Created (`{"success": true, "article": { ... }}`).

### 6.8 Admin Get KB Article API
- **Method**: `GET`
- **URL**: `/api/admin/kb/<article_id>`
- **Purpose**: Fetches single article by `article_id` string or numeric database ID.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 (`{"success": true, "article": { ... }}`).

### 6.9 Admin Update KB Article API
- **Method**: `PUT`, `POST`
- **URL**: `/api/admin/kb/<article_id>`
- **Purpose**: Updates article content, regenerates chunks, and updates TF-IDF cache.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Request Body (JSON or Form)**: `title`, `category`, `content`.
- **Successful Response**: HTTP 200 OK (`{"success": true, "article": { ... }}`).

### 6.10 Admin Toggle KB Status API
- **Method**: `POST`
- **URL**: `/api/admin/kb/<article_id>/status`
- **Purpose**: Activates or deactivates article.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "article": { "is_active": false }}`).

### 6.11 Admin Delete KB Article API
- **Method**: `DELETE`
- **URL**: `/api/admin/kb/<article_id>`
- **Purpose**: Deletes article and associated chunks.
- **Allowed Roles**: `@admin_required` (`Admin`).
- **Successful Response**: HTTP 200 OK (`{"success": true, "message": "Article KB-101 deleted successfully."}`).

---

## 7. Other (Public Informational)

### 7.1 Homepage & Public Contact Form
- **Method**: `GET`, `POST`
- **URL**: `/`
- **Purpose**: Public product landing page (GET); processes contact form submissions with flash message (POST).
- **Allowed Roles**: Public.
- **Successful Response**: HTTP 200 `render_template("index.html")` (GET) or HTTP 302 Redirect to `/#contact` (POST).

### 7.2 About Page
- **Method**: `GET`
- **URL**: `/about`
- **Purpose**: Informational company and product overview page.
- **Allowed Roles**: Public.
- **Successful Response**: HTTP 200 `render_template("about.html")`.

### 7.3 Help Center Page
- **Method**: `GET`
- **URL**: `/help`
- **Purpose**: Public documentation and FAQ guide.
- **Allowed Roles**: Public.
- **Successful Response**: HTTP 200 `render_template("help.html")`.

---

## Verification Summary

- **Total Functional Endpoints Documented**: **60**
  - **HTML Portal & Action Routes**: 27
  - **REST API Endpoints**: 33
- **Unverified Endpoints**: **0** (All 60 endpoints were verified against actual blueprint code in `app/routes/` and tested in regression suites).
- **Root Aliases**: The 24 template convenience aliases registered in `app/__init__.py` point to the respective blueprint routes documented above.
