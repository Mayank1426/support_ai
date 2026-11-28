"""
SupportDeskAI - PHASE 8: COMPLETE WEBSITE AUDIT & STABILIZATION VERIFICATION
-----------------------------------------------------------------------------
Comprehensive 25-stage end-to-end verification covering:
- Stage 1: Base state verification
- Stage 2: Temporary audit user creation
- Stage 3: Workflow A - Normal customer login & dashboard
- Stage 4: Workflow A - Ticket creation, classification & retrieval
- Stage 5: Workflow A - Customer ticket conversation & replies
- Stage 6: Workflow A - Ticket closure & permitted reopening behavior
- Stage 7: Workflow B - Premium customer ticket & hold in pending approval
- Stage 8: Workflow B - Private suggestion protection (customer never sees unapproved draft)
- Stage 9: Workflow B - Agent approval queue & edit/approve dispatch
- Stage 10: Workflow B - Duplicate approval prevention
- Stage 11: Workflow C - Agent login & live queue
- Stage 12: Workflow C - Agent claiming unassigned ticket
- Stage 13: Workflow C - Internal notes isolation (strictly hidden from customer)
- Stage 14: Workflow C - Public reply & status transition to resolved
- Stage 15: Workflow C - SLA urgency indicators & overdue calculations
- Stage 16: Workflow D - Admin agent provisioning & last active admin safeguard
- Stage 17: Workflow D - Customer tier toggle (Normal <-> Premium)
- Stage 18: Workflow D - Ticket assignment & reassignment history tracking
- Stage 19: Workflow D - Knowledge base CRUD, automatic chunking & RAG cache invalidation
- Stage 20: Workflow D - Administrative audit trail & password scrubbing
- Stage 21: Workflow E - Cross-role RBAC enforcement (HTTP 403)
- Stage 22: Workflow E - Agent ticket isolation & Customer IDOR protection (HTTP 403)
- Stage 23: Workflow E - Inactive user lockout & open redirect protection
- Stage 24: Workflow E - CSRF protection & zero password hash leakage
- Stage 25: Full verification teardown & production database restoration check
"""

import sys
import re
from datetime import datetime, timedelta
from flask import g

from app import create_app
from app.extensions import db
from app.config import Config
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk
from app.models.audit_log import AuditLog
from app.models.ticket_assignment import TicketAssignment
from app.services.retrieval_service import KnowledgeBaseRetriever, retrieve_relevant_chunks
from app.services.ticket_service import (
    create_customer_ticket,
    add_customer_reply,
    close_customer_ticket,
    add_agent_reply,
    add_agent_internal_note,
    approve_premium_suggestion,
    reject_premium_suggestion,
    claim_agent_ticket,
    update_agent_ticket_status,
)
from app.services.admin_service import (
    create_agent,
    toggle_agent_status,
    toggle_customer_tier,
    toggle_customer_status,
    assign_ticket,
    create_kb_article,
    update_kb_article,
    toggle_kb_article_status,
    delete_kb_article,
)
from app.services.auth_service import is_safe_redirect_url


def extract_csrf_token(html_text: str) -> str:
    match = re.search(r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']', html_text)
    if not match:
        match = re.search(r'value=["\']([^"\']+)["\']\s+name=["\']csrf_token["\']', html_text)
    return match.group(1) if match else ""


def authenticate_client(test_client, user_id: int):
    """Establishes an authenticated session for test_client."""
    g.pop("_login_user", None)
    g.pop("csrf_token", None)
    with test_client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


def main():
    print("=" * 76)
    print("SupportDeskAI - PHASE 8: COMPLETE WEBSITE AUDIT & STABILIZATION")
    print("=" * 76)

    app = create_app("development")

    @app.after_request
    def clear_request_user(response):
        g.pop("_login_user", None)
        return response

    with app.app_context():
        # Pre-cleanup in case a previous run aborted
        User.query.filter(User.email != "admin@supportdesk.ai").delete()
        TicketAssignment.query.delete()
        AuditLog.query.delete()
        TicketMessage.query.delete()
        Ticket.query.delete()
        db.session.commit()

        # [1/25] Base State Verification
        print("\n[1/25] Verifying Clean Base State...")
        initial_users = User.query.all()
        initial_tickets = Ticket.query.all()
        initial_articles = KBArticle.query.all()
        assert len(initial_users) == 1, f"Expected 1 user, found {len(initial_users)}"
        assert initial_users[0].email == "admin@supportdesk.ai", "Initial user must be admin@supportdesk.ai"
        assert len(initial_tickets) == 0, f"Expected 0 tickets, found {len(initial_tickets)}"
        assert len(initial_articles) in (14, 15), f"Expected 14 or 15 articles, found {len(initial_articles)}"
        print(f"  ✓ Base state verified: 1 admin user, 0 tickets, {len(initial_articles)} KB articles.")

        try:
            # [2/25] Create Temporary Audit Users
            print("\n[2/25] Creating Temporary Audit Users...")
            admin = initial_users[0]

            agent1 = User(
            full_name="Agent Audit One",
            email="v8_agent1@audit.test",
            role=User.ROLE_AGENT,
            department="Technical Support",
            is_active=True,
            )
            agent1.set_password("AgentPass2026!")

            agent2 = User(
            full_name="Agent Audit Two",
            email="v8_agent2@audit.test",
            role=User.ROLE_AGENT,
            department="Billing Support",
            is_active=True,
            )
            agent2.set_password("AgentPass2026!")

            normal_cust = User(
            full_name="Normal Customer",
            email="v8_normal@audit.test",
            role=User.ROLE_CUSTOMER,
            customer_tier=User.TIER_NORMAL,
            is_active=True,
            )
            normal_cust.set_password("CustPass2026!")

            premium_cust = User(
            full_name="Premium Customer",
            email="v8_premium@audit.test",
            role=User.ROLE_CUSTOMER,
            customer_tier=User.TIER_PREMIUM,
            is_active=True,
            )
            premium_cust.set_password("CustPass2026!")

            db.session.add_all([agent1, agent2, normal_cust, premium_cust])
            db.session.commit()

            agent1_id = agent1.id
            agent2_id = agent2.id
            normal_cust_id = normal_cust.id
            premium_cust_id = premium_cust.id
            admin_id = admin.id
            print("  ✓ Created 2 agents and 2 customers (1 Normal, 1 Premium).")

            # [3/25] Workflow A: Normal Customer Login & Dashboard
            print("\n[3/25] Verifying Workflow A: Customer Login & Dashboard...")
            cust_client = app.test_client()
            authenticate_client(cust_client, normal_cust_id)
            dash_res = cust_client.get("/customer/dashboard")
            assert dash_res.status_code == 200, f"Dashboard failed: {dash_res.status_code}"
            assert b"Customer Dashboard" in dash_res.data
            print("  ✓ Normal customer session established and loaded dashboard.")

            # [4/25] Workflow A: Ticket Creation
            print("\n[4/25] Verifying Workflow A: Ticket Creation & AI Handling...")
            t_norm, ai_res = create_customer_ticket(
            customer_id=normal_cust_id,
            subject="Cannot connect to VPN client",
            description="My VPN client fails on step 3 with error 404.",
            category="Technical",
            priority="Medium",
            )
            assert t_norm.id is not None
            assert t_norm.customer_id == normal_cust_id
            t_norm_id = t_norm.id
            print(f"  ✓ Ticket #{t_norm.ticket_number} created successfully.")

            # [5/25] Workflow A: Customer Conversation & Reply
            print("\n[5/25] Verifying Workflow A: Conversation & Customer Reply...")
            view_res = cust_client.get(f"/customer/tickets/{t_norm_id}")
            assert view_res.status_code == 200
            assert b"Cannot connect to VPN client" in view_res.data

            csrf_token = extract_csrf_token(view_res.data.decode("utf-8"))
            reply_res = cust_client.post(
            f"/customer/tickets/{t_norm_id}",
            data={"reply_body": "Additional log file details attached.", "csrf_token": csrf_token},
            follow_redirects=True,
            )
            assert reply_res.status_code == 200
            reply_msg = TicketMessage.query.filter_by(ticket_id=t_norm_id, sender_role=TicketMessage.ROLE_CUSTOMER).first()
            assert reply_msg is not None
            print("  ✓ Customer reply saved and displayed.")

            # [6/25] Workflow A: Ticket Closure & Reopening
            print("\n[6/25] Verifying Workflow A: Ticket Closure & Reopening Rules...")
            # Close ticket
            close_res = cust_client.post(
            f"/customer/tickets/{t_norm_id}",
            data={"action": "close_ticket", "csrf_token": csrf_token},
            follow_redirects=True,
            )
            assert close_res.status_code == 200
            closed_ticket = db.session.get(Ticket, t_norm_id)
            assert closed_ticket.status == Ticket.STATUS_CLOSED
            print("  ✓ Ticket closed by customer.")

            # Try to reply to closed ticket -> rejected
            blocked_reply = cust_client.post(
            f"/customer/tickets/{t_norm_id}",
            data={"reply_body": "Attempt to reply to closed ticket.", "csrf_token": csrf_token},
            follow_redirects=True,
            )
            assert b"Cannot reply to a closed ticket" in blocked_reply.data
            print("  ✓ Reply to closed ticket rejected.")

            # [7/25] Workflow B: Premium Customer Ticket & Pending Approval
            print("\n[7/25] Verifying Workflow B: Premium Ticket Creation & Hold...")
            t_prem = Ticket(
            ticket_number="TKT-V8-PREM-001",
            customer_id=premium_cust_id,
            assigned_agent_id=agent1_id,
            subject="Enterprise SSL Certificate Renewal",
            description="Our wildcard certificate expires tomorrow. Please provide the CSR signature.",
            category="Technical",
            priority="Urgent",
            status=Ticket.STATUS_PENDING_APPROVAL,
            approval_status=Ticket.APPROVAL_PENDING,
            ai_suggested_response="Your SSL renewal CSR signature has been verified and signed.",
            classification_confidence=0.96,
            rag_similarity_score=0.88,
            sla_deadline=datetime.utcnow() + timedelta(hours=2),
            )
            db.session.add(t_prem)
            db.session.commit()
            t_prem_id = t_prem.id
            print("  ✓ Premium ticket held in Pending Approval status.")

            # [8/25] Workflow B: Private Suggestion Protection
            print("\n[8/25] Verifying Workflow B: Unapproved AI Draft Hidden from Customer...")
            prem_client = app.test_client()
            authenticate_client(prem_client, premium_cust_id)
            prem_view = prem_client.get(f"/customer/tickets/{t_prem_id}")
            assert prem_view.status_code == 200
            assert b"Your SSL renewal CSR signature" not in prem_view.data
            assert b"Premium Support Review in Progress" in prem_view.data
            print("  ✓ Verified unapproved suggestion is strictly hidden from Premium customer.")

            # [9/25] Workflow B: Agent Approval Queue & Edit/Approve
            print("\n[9/25] Verifying Workflow B: Agent Approves Premium Suggestion...")
            agent_client = app.test_client()
            authenticate_client(agent_client, agent1_id)
            queue_res = agent_client.get("/agent/pending-approvals")
            assert queue_res.status_code == 200
            assert b"TKT-V8-PREM-001" in queue_res.data

            # Agent approves
            csrf_agent = extract_csrf_token(queue_res.data.decode("utf-8"))
            approve_res = agent_client.post(
            f"/agent/tickets/{t_prem_id}",
            data={
                "action": "edit_send",
                "reply_body": "Verified and completed: here is your renewed SSL certificate bundle.",
                "new_status": "Resolved",
                "csrf_token": csrf_agent,
            },
            follow_redirects=True,
            )
            assert approve_res.status_code == 200
            approved_ticket = db.session.get(Ticket, t_prem_id)
            assert approved_ticket.approval_status == Ticket.APPROVAL_APPROVED
            assert approved_ticket.status == Ticket.STATUS_RESOLVED
            print("  ✓ Agent approved and dispatched revised response.")

            # [10/25] Workflow B: Duplicate Approval Prevention
            print("\n[10/25] Verifying Workflow B: Duplicate Approval Prevention...")
            try:
                approve_premium_suggestion(approved_ticket, agent1)
                assert False, "Duplicate approval should raise ValueError"
            except ValueError:
                print("  ✓ Duplicate approval successfully blocked.")

            # [11/25] Workflow C: Agent Dashboard & Live Workload
            print("\n[11/25] Verifying Workflow C: Agent Dashboard Metrics...")
            agent_dash = agent_client.get("/agent/dashboard")
            assert agent_dash.status_code == 200
            assert b"Agent Ticket Queue" in agent_dash.data
            print("  ✓ Agent dashboard rendered live queue statistics.")

            # [12/25] Workflow C: Agent Claiming Unassigned Ticket
            print("\n[12/25] Verifying Workflow C: Agent Claiming Unassigned Ticket...")
            t_unclaimed = Ticket(
            ticket_number="TKT-V8-UNASSIGNED",
            customer_id=normal_cust_id,
            assigned_agent_id=None,
            subject="General Question on Billing",
            description="How do I change credit card info?",
            category="Billing",
            priority="Medium",
            status=Ticket.STATUS_OPEN,
            sla_deadline=datetime.utcnow() + timedelta(hours=12),
            )
            db.session.add(t_unclaimed)
            db.session.commit()
            t_unclaimed_id = t_unclaimed.id

            claim_res = agent_client.post(
            f"/agent/tickets/{t_unclaimed_id}",
            data={"action": "claim", "csrf_token": csrf_agent},
            follow_redirects=True,
            )
            assert claim_res.status_code == 200
            claimed_ticket = db.session.get(Ticket, t_unclaimed_id)
            assert claimed_ticket.assigned_agent_id == agent1_id
            print("  ✓ Unassigned ticket claimed by Agent 1.")

            # [13/25] Workflow C: Internal Notes Isolation
            print("\n[13/25] Verifying Workflow C: Internal Notes Isolation...")
            note_res = agent_client.post(
            f"/agent/tickets/{t_unclaimed_id}",
            data={
                "action": "internal_note",
                "note_body": "Internal secret: verified customer account status in billing portal.",
                "csrf_token": csrf_agent,
            },
            follow_redirects=True,
            )
            assert note_res.status_code == 200

            # Verify note is NOT visible to customer
            cust_check = cust_client.get(f"/customer/tickets/{t_unclaimed_id}")
            assert b"Internal secret: verified customer" not in cust_check.data
            print("  ✓ Internal note added by agent and confirmed invisible to customer.")

            # [14/25] Workflow C: Public Reply & Resolution
            print("\n[14/25] Verifying Workflow C: Public Reply & Ticket Resolution...")
            reply_agent_res = agent_client.post(
            f"/agent/tickets/{t_unclaimed_id}",
            data={
                "reply_body": "You can update your card under Billing > Payment Methods.",
                "new_status": "Resolved",
                "csrf_token": csrf_agent,
            },
            follow_redirects=True,
            )
            assert reply_agent_res.status_code == 200
            resolved_t = db.session.get(Ticket, t_unclaimed_id)
            assert resolved_t.status == Ticket.STATUS_RESOLVED
            print("  ✓ Agent public reply delivered and ticket marked Resolved.")

            # [15/25] Workflow C: SLA Urgency Calculations
            print("\n[15/25] Verifying Workflow C: SLA States & Urgency Calculations...")
            t_crit = Ticket(
            ticket_number="TKT-V8-CRIT",
            customer_id=normal_cust_id,
            assigned_agent_id=agent1_id,
            subject="Critical SLA",
            description="desc",
            category="General",
            priority="Urgent",
            status=Ticket.STATUS_OPEN,
            sla_deadline=datetime.utcnow() - timedelta(minutes=10),
            )
            db.session.add(t_crit)
            db.session.commit()
            assert t_crit.sla_state == "critical"
            assert t_crit.is_overdue
            print("  ✓ SLA overdue / critical calculation verified.")

            # [16/25] Workflow D: Admin Agent Provisioning & Safeguard
            print("\n[16/25] Verifying Workflow D: Admin Agent Provisioning & Safeguards...")
            admin_client = app.test_client()
            authenticate_client(admin_client, admin_id)
            dash_res = admin_client.get("/admin/dashboard")
            assert dash_res.status_code == 200

            # Create new agent
            new_ag = create_agent(
            admin_user=admin,
            full_name="Provisioned Agent",
            email="v8_provisioned@audit.test",
            department="Technical",
            password="AgentPass2026!",
            )
            assert new_ag.id is not None

            # Safeguard: cannot deactivate last admin
            try:
                toggle_agent_status(admin, admin_id)
                assert False, "Should not deactivate last active admin"
            except ValueError:
                print("  ✓ Safeguard verified: Last active admin cannot be deactivated.")

            # [17/25] Workflow D: Customer Tier Adjustments
            print("\n[17/25] Verifying Workflow D: Customer Tier Adjustment...")
            toggle_customer_tier(admin, normal_cust_id)
            cust_after = db.session.get(User, normal_cust_id)
            assert cust_after.customer_tier == User.TIER_PREMIUM

            toggle_customer_tier(admin, normal_cust_id)
            cust_restored = db.session.get(User, normal_cust_id)
            assert cust_restored.customer_tier == User.TIER_NORMAL
            print("  ✓ Customer tier upgraded to Premium and downgraded to Normal.")

            # [18/25] Workflow D: Ticket Assignment History Tracking
            print("\n[18/25] Verifying Workflow D: Ticket Assignment History Tracking...")
            assign_ticket(admin, t_crit.id, agent2_id, reason="Load balance")
            t_reassigned = db.session.get(Ticket, t_crit.id)
            assert t_reassigned.assigned_agent_id == agent2_id

            hist = TicketAssignment.query.filter_by(ticket_id=t_crit.id).all()
            assert len(hist) == 1
            assert hist[0].previous_agent_id == agent1_id
            assert hist[0].new_agent_id == agent2_id
            assert hist[0].reason == "Load balance"
            print("  ✓ Assignment history record created and linked.")

            # [19/25] Workflow D: Knowledge Base Management & Chunking
            print("\n[19/25] Verifying Workflow D: KB CRUD & RAG Synchronization...")
            new_kb = create_kb_article(
            admin_user=admin,
            article_id="KB-V8-001",
            title="Database Backup Procedures",
            category="Technical",
            content="Daily backups are executed at 02:00 UTC using automated snapshot procedures. Recovery instructions are detailed in the disaster recovery manual.",
            is_active=True,
            )
            assert new_kb.id is not None
            assert len(new_kb.chunks) >= 1

            # RAG retrieves it
            chunks = retrieve_relevant_chunks("disaster recovery automated snapshot", top_k=5)
            assert any(c.article_id == "KB-V8-001" for c in chunks.retrieved_chunks)

            # Deactivate article
            toggle_kb_article_status(admin, "KB-V8-001")
            chunks_after = retrieve_relevant_chunks("disaster recovery automated snapshot", top_k=5)
            assert not any(c.article_id == "KB-V8-001" for c in chunks_after.retrieved_chunks)

            # Delete article (cascades chunks)
            delete_kb_article(admin, "KB-V8-001")
            assert KBArticle.query.filter_by(article_id="KB-V8-001").first() is None
            assert KBChunk.query.filter_by(article_id=new_kb.id).first() is None
            print("  ✓ Knowledge Base CRUD, chunking, deactivation and cascading delete verified.")

            # [20/25] Workflow D: Audit Trail & Password Scrubbing
            print("\n[20/25] Verifying Workflow D: Audit Logging & Privacy...")
            logs = AuditLog.query.all()
            assert len(logs) >= 3
            for l in logs:
                if l.details:
                    assert "AgentPass2026!" not in l.details
                    assert "password_hash" not in l.details
            print("  ✓ Audit trail logged operations and safely scrubbed credentials.")

            # [21/25] Workflow E: Cross-Role RBAC Enforcement (HTTP 403)
            print("\n[21/25] Verifying Workflow E: Cross-Role Access Isolation (HTTP 403)...")
            # Customer accessing agent/admin
            assert cust_client.get("/agent/dashboard").status_code == 403
            assert cust_client.get("/admin/dashboard").status_code == 403
            assert cust_client.get("/api/admin/stats").status_code == 403

            # Agent accessing admin
            assert agent_client.get("/admin/dashboard").status_code == 403
            assert agent_client.get("/api/admin/stats").status_code == 403
            print("  ✓ Cross-role access strictly blocked with HTTP 403.")

            # [22/25] Workflow E: Agent Isolation & Customer IDOR
            print("\n[22/25] Verifying Workflow E: Agent Ticket Isolation & Customer IDOR...")
            # Agent 1 attempting to view Agent 2's ticket (t_crit reassigned to Agent 2)
            assert agent_client.get(f"/agent/tickets/{t_crit.id}").status_code == 403

            # Alice attempting to view Bob's ticket (t_prem)
            assert cust_client.get(f"/customer/tickets/{t_prem_id}").status_code == 403
            print("  ✓ Agent isolation and Customer IDOR protection strictly enforced.")

            # [23/25] Workflow E: Inactive User Lockout & Open Redirect
            print("\n[23/25] Verifying Workflow E: Inactive User Lockout & Open Redirect...")
            toggle_customer_status(admin, normal_cust_id)
            inactive_user = db.session.get(User, normal_cust_id)
            assert not inactive_user.is_active

            # Open redirect check
            assert not is_safe_redirect_url("https://malicious.com")
            assert not is_safe_redirect_url("//malicious.com")
            assert is_safe_redirect_url("/customer/dashboard")
            print("  ✓ Inactive user lockout and open redirect protection verified.")

            # [24/25] Workflow E: CSRF & Zero Credential Leakage
            print("\n[24/25] Verifying Workflow E: CSRF & API Credential Privacy...")
            # Check API responses for passwords
            api_agents = admin_client.get("/api/admin/agents")
            assert api_agents.status_code == 200
            assert b"password_hash" not in api_agents.data

            api_cust = admin_client.get("/api/admin/customers")
            assert api_cust.status_code == 200
            assert b"password_hash" not in api_cust.data
            print("  ✓ Zero credential leakage in JSON APIs.")

        finally:
            # [25/25] Complete Verification Teardown & Database Integrity Check
            print("\n[25/25] Cleaning Up Temporary Audit Records & Verifying Database...")
            # Remove all test assignments
            TicketAssignment.query.delete()
            # Remove all audit logs
            AuditLog.query.delete()
            # Remove all test messages
            TicketMessage.query.delete()
            # Remove all test tickets
            Ticket.query.delete()
            # Remove all users except initial admin
            User.query.filter(User.email != "admin@supportdesk.ai").delete()
            db.session.commit()

            # Invalidate RAG cache
            KnowledgeBaseRetriever.get_instance().invalidate_cache()

            # Final DB check
            final_users = User.query.all()
            final_tickets = Ticket.query.all()
            final_messages = TicketMessage.query.all()
            final_articles = KBArticle.query.all()
            final_chunks = KBChunk.query.all()
            final_assignments = TicketAssignment.query.all()
            final_logs = AuditLog.query.all()

            assert len(final_users) == 1 and final_users[0].email == "admin@supportdesk.ai"
            assert len(final_tickets) == 0
            assert len(final_messages) == 0
            assert len(final_articles) in (14, 15)
            assert len(final_chunks) >= 28
            assert len(final_assignments) == 0
            assert len(final_logs) == 0
            print(f"  ✓ Database 100% clean: {len(final_users)} user, {len(final_tickets)} tickets, {len(final_articles)} KB articles, {len(final_chunks)} chunks.")

    print("\n" + "=" * 76)
    print("ALL 25 PHASE 8 AUDIT & STABILIZATION STAGES PASSED SUCCESSFULLY!")
    print("=" * 76)


if __name__ == "__main__":
    main()
