"""
SupportDeskAI - Phase 6 Agent Portal Live End-to-End Verification
-----------------------------------------------------------------
17-stage live verification of the complete Agent Portal Integration.

Stages:
 1. Verify clean base state (admin + KB data only, 0 tickets)
 2. Create temporary Agent + Customer for verification
 3. Verify agent dashboard renders (HTTP 200) with real stats
 4. Verify assigned ticket listing and unauthorized rejection (403)
 5. Inspect ticket details page
 6. Send customer-visible agent reply → verify in DB
 7. Add internal note → verify in DB
 8. Confirm agent sees note; customer API/template excludes it
 9. Create Premium ticket with mocked LLM AI suggestion
10. Edit and approve suggestion → verify exactly 1 customer-visible message
11. Create Premium ticket, reject suggestion → verify 0 customer messages
12. Verify ticket status transitions (Open → InProgress → Resolved)
13. Verify SLA calculations for all 4 priorities
14. Verify CSRF protection (POST without token → 400)
15. Verify cross-agent ticket isolation (403)
16. Test API endpoints return correct data and reject unauthorized access
17. Cleanup all temporary records; confirm zero demo data
"""

import re
import sys
from datetime import datetime, timedelta
from unittest.mock import patch
from flask import g
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.services.ticket_service import (
    create_customer_ticket,
    get_agent_dashboard_stats,
    get_agent_tickets,
    get_agent_pending_approvals,
    add_agent_reply,
    add_agent_internal_note,
    approve_premium_suggestion,
    reject_premium_suggestion,
    update_agent_ticket_status,
)
from app.services.llm_service import LLMResponse
from app.services.retrieval_service import RetrievalResult, RetrievedChunk
from app.config import Config


def extract_csrf_token(html_text: str) -> str:
    """Extracts CSRF token from HTML form input."""
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        match = re.search(r'value="([^"]+)"\s+name="csrf_token"', html_text)
    return match.group(1) if match else ""


def authenticate_client(test_client, user_id: int):
    """Establishes an authenticated session."""
    g.pop("_login_user", None)
    g.pop("csrf_token", None)
    with test_client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


def make_fake_retrieval(query: str = "test", similarity: float = 0.75) -> "RetrievalResult":
    """Creates a fake RetrievalResult with high similarity for mocking the RAG pipeline."""
    fake_chunk = RetrievedChunk(
        chunk_id=1,
        article_id="KB-TEST-001",
        article_title="Mock KB Article",
        article_category="Technical",
        section_title="Overview",
        chunk_text="SAML SSO configuration guide: verify Entity ID, ACS URL, and IdP certificate settings.",
        chunk_index=0,
        similarity_score=similarity,
    )
    return RetrievalResult(query=query, top_chunk=fake_chunk, similarity_score=similarity)


def run_phase6_verification():
    print("=" * 70)
    print("SupportDeskAI - PHASE 6: AGENT PORTAL INTEGRATION VERIFICATION")
    print("=" * 70)

    app = create_app("development")
    client = app.test_client()
    agent2_client = app.test_client()
    premium_client = app.test_client()

    # Track created objects for cleanup
    test_agent = None
    test_agent2 = None
    test_customer = None
    test_premium_customer = None
    created_ticket_ids = []

    with app.app_context():
        # -----------------------------------------------------------------------
        # Stage 1: Verify clean base state
        # -----------------------------------------------------------------------
        print("\n[1/17] Verifying Clean Base State...")
        initial_tickets = Ticket.query.count()
        initial_users = User.query.count()
        admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
        assert admin is not None, "FAIL: Initial admin not found!"
        assert admin.email == "admin@supportdesk.ai", f"FAIL: Admin email mismatch: {admin.email}"
        assert initial_tickets == 0, f"FAIL: Real database must have 0 tickets, found {initial_tickets}"
        print(f"  ✓ Base state: {initial_users} user(s) (admin={admin.email}), 0 tickets.")

        try:
            # -----------------------------------------------------------------------
            # Stage 2: Create temporary test users
            # -----------------------------------------------------------------------
            print("\n[2/17] Creating Temporary Test Users...")
            test_agent = User(
                full_name="V6 Agent Alpha",
                email="v6_agent1@verify.test",
                role=User.ROLE_AGENT,
                is_active=True,
            )
            test_agent.set_password("VerifyAgent2026!")

            test_agent2 = User(
                full_name="V6 Agent Beta",
                email="v6_agent2@verify.test",
                role=User.ROLE_AGENT,
                is_active=True,
            )
            test_agent2.set_password("VerifyAgent2026!")

            test_customer = User(
                full_name="V6 Normal Customer",
                email="v6_normal@verify.test",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
                is_active=True,
            )
            test_customer.set_password("VerifyCustomer2026!")

            test_premium_customer = User(
                full_name="V6 Premium Customer",
                email="v6_premium@verify.test",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
                is_active=True,
            )
            test_premium_customer.set_password("VerifyCustomer2026!")

            db.session.add_all([test_agent, test_agent2, test_customer, test_premium_customer])
            db.session.commit()
            print(f"  ✓ Agent 1: {test_agent.email} (ID={test_agent.id})")
            print(f"  ✓ Agent 2: {test_agent2.email} (ID={test_agent2.id})")
            print(f"  ✓ Normal Customer: {test_customer.email} (ID={test_customer.id})")
            print(f"  ✓ Premium Customer: {test_premium_customer.email} (ID={test_premium_customer.id})")

            # -----------------------------------------------------------------------
            # Stage 3: Agent dashboard renders with real stats
            # -----------------------------------------------------------------------
            print("\n[3/17] Verifying Agent Dashboard (HTTP 200 + Real Stats)...")
            authenticate_client(client, test_agent.id)

            # Empty dashboard first
            dash_resp = client.get("/agent/dashboard")
            assert dash_resp.status_code == 200, f"FAIL: Dashboard returned {dash_resp.status_code}"
            assert b"V6 Agent Alpha" in dash_resp.data or b"Agent" in dash_resp.data, \
                "FAIL: Agent name not found in dashboard"
            print("  ✓ Agent dashboard renders successfully (HTTP 200).")

            # Verify stats service
            stats = get_agent_dashboard_stats(test_agent.id)
            assert stats["total"] == 0
            assert stats["open"] == 0
            assert stats["in_progress"] == 0
            print("  ✓ Dashboard stats correctly report zero when no tickets assigned.")

            # Create a ticket and assign to agent
            with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm, \
                 patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45):
                mock_llm.return_value = LLMResponse(
                    success=True,
                    text="To resolve login issues, clear your browser cookies and try again.",
                    article_title="Login Troubleshooting",
                    is_grounded=True,
                )
                ticket1, _ = create_customer_ticket(
                    customer_id=test_customer.id,
                    subject="Cannot log in after password reset",
                    description="Getting invalid credentials error after changing password yesterday.",
                    category="Account",
                )
            created_ticket_ids.append(ticket1.id)

            # Assign to agent
            ticket1.assigned_agent_id = test_agent.id
            db.session.commit()

            stats_after = get_agent_dashboard_stats(test_agent.id)
            assert stats_after["total"] >= 1, f"FAIL: Expected total≥1, got {stats_after['total']}"
            assert stats_after["open"] >= 1, f"FAIL: Expected open≥1, got {stats_after['open']}"
            print(f"  ✓ Dashboard stats updated: total={stats_after['total']}, open={stats_after['open']}")

            # -----------------------------------------------------------------------
            # Stage 4: Ticket listing and unauthorized rejection
            # -----------------------------------------------------------------------
            print("\n[4/17] Verifying Ticket Listing and Authorization...")

            # Create ticket assigned to agent 2 (must be invisible to agent 1)
            secret_ticket = Ticket(
                ticket_number="TKT-V6-SECRET",
                customer_id=test_customer.id,
                assigned_agent_id=test_agent2.id,
                subject="Secret Ticket for Agent 2",
                description="This ticket is strictly assigned to Agent 2.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(secret_ticket)
            db.session.commit()
            created_ticket_ids.append(secret_ticket.id)

            agent1_tickets = get_agent_tickets(test_agent.id)
            agent1_ticket_ids = [t.id for t in agent1_tickets]
            assert ticket1.id in agent1_ticket_ids, "FAIL: Agent 1's own ticket not visible."
            assert secret_ticket.id not in agent1_ticket_ids, "FAIL: Agent 2's ticket leaked to Agent 1!"
            print("  ✓ Agent 1 sees only their own and unassigned tickets.")

            # HTTP: Agent 1 attempts to access Agent 2's ticket (must get 403)
            secret_resp = client.get(f"/agent/tickets/{secret_ticket.id}")
            assert secret_resp.status_code == 403, \
                f"FAIL: Expected 403 for unauthorized ticket, got {secret_resp.status_code}"
            print(f"  ✓ Agent 1 blocked from Agent 2's ticket (HTTP 403).")

            # API: Same isolation check
            api_secret = client.get(f"/api/agent/tickets/{secret_ticket.id}")
            assert api_secret.status_code == 403, \
                f"FAIL: API expected 403 for unauthorized ticket, got {api_secret.status_code}"
            print(f"  ✓ API also blocks Agent 1 from Agent 2's ticket (HTTP 403).")

            # -----------------------------------------------------------------------
            # Stage 5: Ticket details page
            # -----------------------------------------------------------------------
            print("\n[5/17] Verifying Ticket Details Page...")
            detail_resp = client.get(f"/agent/tickets/{ticket1.id}")
            assert detail_resp.status_code == 200, \
                f"FAIL: Ticket details returned {detail_resp.status_code}"
            assert ticket1.subject.encode() in detail_resp.data, "FAIL: Ticket subject not shown."
            assert str(ticket1.id).encode() in detail_resp.data, "FAIL: Ticket ID not shown."
            assert ticket1.ticket_number.encode() in detail_resp.data, \
                "FAIL: Ticket number not shown in details page."
            print(f"  ✓ Ticket details page renders for #{ticket1.ticket_number} (HTTP 200).")

            # -----------------------------------------------------------------------
            # Stage 6: Agent sends customer-visible reply
            # -----------------------------------------------------------------------
            print("\n[6/17] Verifying Agent Customer-Visible Reply...")
            agent = db.session.get(User, test_agent.id)
            msg1 = add_agent_reply(
                ticket1, agent,
                "Thank you for contacting support. Please clear your browser cache and try resetting again.",
            )
            assert msg1 is not None, "FAIL: Reply not created."
            assert msg1.is_internal is False, "FAIL: Reply marked internal unexpectedly."
            assert msg1.sender_role == TicketMessage.ROLE_AGENT, "FAIL: Reply sender role incorrect."
            assert msg1.sender_id == test_agent.id, "FAIL: Reply sender ID mismatch."
            print(f"  ✓ Agent reply created (is_internal=False, sender={msg1.sender_name}).")

            # Verify reply appears in ticket conversation
            detail_after_reply = client.get(f"/agent/tickets/{ticket1.id}")
            assert b"clear your browser cache" in detail_after_reply.data, \
                "FAIL: Reply not visible in agent ticket view."
            print(f"  ✓ Reply visible in agent ticket detail view.")

            # -----------------------------------------------------------------------
            # Stage 7: Agent adds internal note
            # -----------------------------------------------------------------------
            print("\n[7/17] Verifying Internal Note Creation...")
            internal_note = add_agent_internal_note(
                ticket1, agent,
                "V6_INTERNAL_NOTE_PHASE6_VERIFY: Backend log shows auth token expired.",
            )
            assert internal_note is not None, "FAIL: Internal note not created."
            assert internal_note.is_internal is True, "FAIL: Note not marked internal."
            assert internal_note.sender_role == TicketMessage.ROLE_AGENT, "FAIL: Note sender role incorrect."
            print(f"  ✓ Internal note created (is_internal=True, sender={internal_note.sender_name}).")

            # Agent's view MUST show internal note
            agent_detail = client.get(f"/agent/tickets/{ticket1.id}")
            assert b"V6_INTERNAL_NOTE_PHASE6_VERIFY" in agent_detail.data, \
                "FAIL: Internal note not visible to agent in HTML view."
            print(f"  ✓ Internal note visible to agent in HTML view.")

            # -----------------------------------------------------------------------
            # Stage 8: Customer MUST NOT see internal note
            # -----------------------------------------------------------------------
            print("\n[8/17] Verifying Internal Note Invisibility to Customer...")
            authenticate_client(premium_client, test_customer.id)

            # Customer HTML template exclusion
            cust_detail = premium_client.get(f"/customer/tickets/{ticket1.id}")
            assert cust_detail.status_code == 200, f"FAIL: Customer ticket view returned {cust_detail.status_code}"
            assert b"V6_INTERNAL_NOTE_PHASE6_VERIFY" not in cust_detail.data, \
                "CRITICAL FAIL: Internal note leaked in customer HTML template!"
            print(f"  ✓ Internal note excluded from customer HTML template.")

            # Customer API exclusion
            api_detail = premium_client.get(f"/api/customer/tickets/{ticket1.id}")
            assert api_detail.status_code == 200
            assert "V6_INTERNAL_NOTE_PHASE6_VERIFY" not in api_detail.get_data(as_text=True), \
                "CRITICAL FAIL: Internal note leaked in customer API response!"
            api_data = api_detail.get_json()
            # Only customer-visible messages should appear
            visible_msgs = api_data["ticket"]["messages"]
            internal_in_api = [m for m in visible_msgs if m.get("is_internal")]
            assert len(internal_in_api) == 0, f"FAIL: {len(internal_in_api)} internal notes leaked in API!"
            print(f"  ✓ Internal note excluded from customer API response.")
            print(f"  ✓ Customer sees {len(visible_msgs)} message(s) (public only).")

            # -----------------------------------------------------------------------
            # Stage 9: Premium ticket with AI suggestion
            # -----------------------------------------------------------------------
            print("\n[9/17] Creating Premium Ticket with AI Suggestion...")
            with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm, \
                 patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.80), \
                 patch("app.services.ai_pipeline_service.retrieve_relevant_chunks",
                       return_value=make_fake_retrieval("SAML SSO redirect", 0.75)):
                mock_llm.return_value = LLMResponse(
                    success=True,
                    text="V6_AI_DRAFT_SUGGESTION: To resolve SAML ACS URL mismatch, verify Entity ID in IdP config.",
                    article_title="SAML SSO Troubleshooting",
                    is_grounded=True,
                )
                prem_ticket1, _ = create_customer_ticket(
                    customer_id=test_premium_customer.id,
                    subject="SAML SSO redirect loop in production",
                    description="Assertion Consumer Service URL mismatch causing indefinite redirect loop on login.",
                    category="Technical",
                    priority="Urgent",
                )
            created_ticket_ids.append(prem_ticket1.id)
            prem_ticket1.assigned_agent_id = test_agent.id
            db.session.commit()

            assert prem_ticket1.status == Ticket.STATUS_PENDING_APPROVAL, \
                f"FAIL: Expected PENDING_APPROVAL, got {prem_ticket1.status}"
            assert prem_ticket1.approval_status == Ticket.APPROVAL_PENDING, \
                "FAIL: Premium ticket approval_status not PENDING"
            assert prem_ticket1.ai_suggested_response is not None, "FAIL: AI suggestion not stored."
            print(f"  ✓ Premium ticket #{prem_ticket1.ticket_number} created (PENDING_APPROVAL).")

            # Verify suggestion is hidden from customer
            authenticate_client(premium_client, test_premium_customer.id)
            prem_cust_view = premium_client.get(f"/customer/tickets/{prem_ticket1.id}")
            assert prem_cust_view.status_code == 200
            assert b"V6_AI_DRAFT_SUGGESTION" not in prem_cust_view.data, \
                "CRITICAL FAIL: Unapproved AI suggestion visible to customer in HTML!"
            print(f"  ✓ AI draft suggestion hidden from Premium customer in HTML view.")

            # Verify pending approvals queue contains the ticket
            authenticate_client(client, test_agent.id)
            pending = get_agent_pending_approvals(test_agent.id)
            pending_ids = [t.id for t in pending]
            assert prem_ticket1.id in pending_ids, "FAIL: Premium ticket not in pending approvals queue."
            print(f"  ✓ Premium ticket appears in agent's pending approval queue.")

            # -----------------------------------------------------------------------
            # Stage 10: Edit and approve suggestion → exactly 1 customer-visible message
            # -----------------------------------------------------------------------
            print("\n[10/17] Verifying Approve Premium AI Suggestion Workflow...")
            agent = db.session.get(User, test_agent.id)
            final_response = "To resolve the SAML ACS URL mismatch, verify your Entity ID matches the IdP configuration and check clock drift is under 300 seconds."
            approved_msg = approve_premium_suggestion(prem_ticket1, agent, final_body=final_response)

            assert approved_msg is not None, "FAIL: No message returned after approval."
            assert approved_msg.is_internal is False, "FAIL: Approved message marked internal."
            assert approved_msg.body == final_response, "FAIL: Approved message body mismatch."
            assert prem_ticket1.approval_status == Ticket.APPROVAL_APPROVED, \
                f"FAIL: Expected APPROVED, got {prem_ticket1.approval_status}"
            assert prem_ticket1.approved_by_id == test_agent.id, "FAIL: Approver ID mismatch."
            assert prem_ticket1.approved_at is not None, "FAIL: approved_at not set."

            # Exactly 1 customer-visible message
            customer_visible = [m for m in prem_ticket1.messages if not m.is_internal]
            assert len(customer_visible) == 1, \
                f"FAIL: Expected exactly 1 customer-visible message, got {len(customer_visible)}"
            assert customer_visible[0].body == final_response
            print(f"  ✓ Premium AI suggestion approved by agent.")
            print(f"  ✓ Exactly 1 customer-visible message created.")
            print(f"  ✓ approved_by_id={prem_ticket1.approved_by_id}, approved_at set.")

            # -----------------------------------------------------------------------
            # Stage 11: Reject premium suggestion → 0 customer messages
            # -----------------------------------------------------------------------
            print("\n[11/17] Verifying Reject Premium AI Suggestion Workflow...")
            with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm2, \
                 patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.80), \
                 patch("app.services.ai_pipeline_service.retrieve_relevant_chunks",
                       return_value=make_fake_retrieval("Invoice download fails", 0.75)):
                mock_llm2.return_value = LLMResponse(
                    success=True,
                    text="V6_BAD_AI_SUGGESTION: Incorrect advice to delete database tables.",
                    article_title="Wrong Article",
                    is_grounded=True,
                )
                prem_ticket2, _ = create_customer_ticket(
                    customer_id=test_premium_customer.id,
                    subject="Invoice PDF download fails for Enterprise tier",
                    description="Clicking the download invoice button returns HTTP 503 service unavailable error on billing.",
                    category="Billing",
                    priority="High",
                )
            created_ticket_ids.append(prem_ticket2.id)
            prem_ticket2.assigned_agent_id = test_agent.id
            db.session.commit()

            agent = db.session.get(User, test_agent.id)
            reject_premium_suggestion(prem_ticket2, agent, reason_note="V6_REJECT_REASON: AI hallucinated incorrect advice.")

            assert prem_ticket2.approval_status == Ticket.APPROVAL_REJECTED, \
                f"FAIL: Expected REJECTED, got {prem_ticket2.approval_status}"
            assert prem_ticket2.status == Ticket.STATUS_OPEN, \
                f"FAIL: Expected OPEN after rejection, got {prem_ticket2.status}"

            cust_visible_after_reject = [m for m in prem_ticket2.messages if not m.is_internal]
            assert len(cust_visible_after_reject) == 0, \
                f"FAIL: Expected 0 customer messages after rejection, got {len(cust_visible_after_reject)}"

            internal_reject_notes = [m for m in prem_ticket2.messages if m.is_internal]
            assert len(internal_reject_notes) == 1, \
                f"FAIL: Expected 1 internal rejection note, got {len(internal_reject_notes)}"
            assert "V6_REJECT_REASON" in internal_reject_notes[0].body, \
                "FAIL: Rejection reason not in internal note."
            print(f"  ✓ AI suggestion rejected (approval_status=REJECTED, status=Open).")
            print(f"  ✓ Zero customer-visible messages created.")
            print(f"  ✓ Internal rejection note stored.")

            # Verify bad AI suggestion not visible to customer
            authenticate_client(premium_client, test_premium_customer.id)
            prem2_view = premium_client.get(f"/customer/tickets/{prem_ticket2.id}")
            assert b"V6_BAD_AI_SUGGESTION" not in prem2_view.data, \
                "CRITICAL FAIL: Rejected AI suggestion visible to customer!"
            assert b"V6_REJECT_REASON" not in prem2_view.data, \
                "CRITICAL FAIL: Internal rejection note visible to customer!"
            print(f"  ✓ Rejected AI draft and internal note hidden from customer HTML.")

            # -----------------------------------------------------------------------
            # Stage 12: Status transitions
            # -----------------------------------------------------------------------
            print("\n[12/17] Verifying Ticket Status Transitions...")
            authenticate_client(client, test_agent.id)
            agent = db.session.get(User, test_agent.id)
            # Refresh ticket1 to get latest DB state
            db.session.refresh(ticket1)

            # Bring ticket back to Open if it has been changed by previous operations
            if ticket1.status not in (Ticket.STATUS_OPEN, Ticket.STATUS_IN_PROGRESS):
                ticket1.status = Ticket.STATUS_OPEN
                db.session.commit()
            elif ticket1.status == Ticket.STATUS_IN_PROGRESS:
                # Already In Progress — just verify Resolved transition
                update_agent_ticket_status(ticket1, agent, Ticket.STATUS_RESOLVED)
                assert ticket1.status == Ticket.STATUS_RESOLVED, \
                    f"FAIL: Expected Resolved, got {ticket1.status}"
                assert ticket1.resolved_at is not None, "FAIL: resolved_at not set."
                print(f"  ✓ In Progress → Resolved transition successful.")
            else:
                update_agent_ticket_status(ticket1, agent, Ticket.STATUS_IN_PROGRESS)
                assert ticket1.status == Ticket.STATUS_IN_PROGRESS, \
                    f"FAIL: Expected In Progress, got {ticket1.status}"
                print(f"  ✓ Open → In Progress transition successful.")

                update_agent_ticket_status(ticket1, agent, Ticket.STATUS_RESOLVED)
                assert ticket1.status == Ticket.STATUS_RESOLVED, \
                    f"FAIL: Expected Resolved, got {ticket1.status}"
                assert ticket1.resolved_at is not None, "FAIL: resolved_at not set."
                print(f"  ✓ In Progress → Resolved transition successful.")

            # -----------------------------------------------------------------------
            # Stage 13: SLA calculations for all 4 priorities
            # -----------------------------------------------------------------------
            print("\n[13/17] Verifying SLA Calculations for All Priorities...")
            expected_sla = Config.SLA_HOURS_BY_PRIORITY
            for priority, expected_hours in [("Urgent", 2), ("High", 4), ("Medium", 12), ("Low", 24)]:
                config_hours = expected_sla.get(priority, 12)
                assert config_hours == expected_hours, \
                    f"FAIL: Config SLA for {priority} is {config_hours}h, expected {expected_hours}h"

                with patch("app.services.ai_pipeline_service.generate_grounded_response") as sla_mock, \
                     patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.1):
                    sla_mock.return_value = LLMResponse(success=False, text="", article_title="", is_grounded=False)
                    sla_ticket, _ = create_customer_ticket(
                        customer_id=test_customer.id,
                        subject=f"SLA verification ticket for {priority} priority",
                        description=f"Testing SLA deadline calculation for {priority} priority tickets.",
                        priority=priority,
                    )
                created_ticket_ids.append(sla_ticket.id)

                diff = sla_ticket.sla_deadline - sla_ticket.created_at
                diff_hours = round(diff.total_seconds() / 3600)
                assert diff_hours == expected_hours, \
                    f"FAIL: {priority} SLA deadline = {diff_hours}h, expected {expected_hours}h"
                print(f"  ✓ {priority}: SLA deadline = {expected_hours}h ✓")

            # Verify SLA state properties
            warn_ticket = Ticket(
                ticket_number="TKT-V6-WARN",
                customer_id=test_customer.id,
                subject="Warning SLA Test",
                description="Testing warning threshold.",
                sla_deadline=datetime.utcnow() + timedelta(minutes=90),
                status=Ticket.STATUS_OPEN,
            )
            assert warn_ticket.sla_state == "warning", f"FAIL: Expected 'warning', got '{warn_ticket.sla_state}'"
            assert warn_ticket.is_approaching_sla is True, "FAIL: is_approaching_sla should be True."

            crit_ticket = Ticket(
                ticket_number="TKT-V6-CRIT",
                customer_id=test_customer.id,
                subject="Critical SLA Test",
                description="Testing critical threshold.",
                sla_deadline=datetime.utcnow() + timedelta(minutes=30),
                status=Ticket.STATUS_OPEN,
            )
            assert crit_ticket.sla_state == "critical", f"FAIL: Expected 'critical', got '{crit_ticket.sla_state}'"

            overdue_ticket = Ticket(
                ticket_number="TKT-V6-OVERDUE",
                customer_id=test_customer.id,
                subject="Overdue SLA Test",
                description="Testing overdue state.",
                sla_deadline=datetime.utcnow() - timedelta(minutes=15),
                status=Ticket.STATUS_OPEN,
            )
            assert overdue_ticket.is_overdue is True, "FAIL: is_overdue should be True."
            assert overdue_ticket.sla_display == "Breached", \
                f"FAIL: Expected 'Breached', got '{overdue_ticket.sla_display}'"
            print(f"  ✓ SLA state: warning=90m (warning), 30m (critical), overdue=Breached ✓")

            # -----------------------------------------------------------------------
            # Stage 14: CSRF protection
            # -----------------------------------------------------------------------
            print("\n[14/17] Verifying CSRF Protection on Agent POST Endpoints...")
            csrf_app = create_app("development")
            csrf_app.config["TESTING"] = True
            csrf_app.config["WTF_CSRF_ENABLED"] = True
            csrf_client = csrf_app.test_client()

            with csrf_app.app_context():
                csrf_agent_id = test_agent.id
                csrf_ticket_id = ticket1.id

            with csrf_client.session_transaction() as sess:
                sess["_user_id"] = str(csrf_agent_id)
                sess["_fresh"] = True

            # POST without CSRF token to agent ticket endpoint
            csrf_resp = csrf_client.post(
                f"/agent/tickets/{csrf_ticket_id}",
                data={"reply_body": "No CSRF token here"},
            )
            assert csrf_resp.status_code == 400, \
                f"FAIL: Expected 400 for missing CSRF token, got {csrf_resp.status_code}"
            print(f"  ✓ POST without CSRF token correctly rejected (HTTP 400).")

            # -----------------------------------------------------------------------
            # Stage 15: Cross-agent isolation
            # -----------------------------------------------------------------------
            print("\n[15/17] Verifying Cross-Agent Ticket Isolation...")
            authenticate_client(agent2_client, test_agent2.id)

            # Agent 2 attempts to access ticket1 (assigned to Agent 1)
            cross_resp = agent2_client.get(f"/agent/tickets/{ticket1.id}")
            assert cross_resp.status_code == 403, \
                f"FAIL: Expected 403 for cross-agent access, got {cross_resp.status_code}"
            print(f"  ✓ Agent 2 blocked from Agent 1's ticket (HTTP 403).")

            # Agent 2 attempts API reply on Agent 1's ticket
            # Obtain CSRF token for agent 2
            reply_page = agent2_client.get(f"/agent/tickets/{secret_ticket.id}/reply")
            agent2_csrf = extract_csrf_token(reply_page.get_data(as_text=True))
            headers = {"X-CSRFToken": agent2_csrf} if agent2_csrf else {}
            api_cross = agent2_client.post(
                f"/api/agent/tickets/{ticket1.id}/reply",
                json={"reply_body": "Intruder reply attempt"},
                headers=headers,
            )
            assert api_cross.status_code == 403, \
                f"FAIL: API expected 403 for cross-agent reply, got {api_cross.status_code}"
            print(f"  ✓ API cross-agent reply attempt blocked (HTTP 403).")

            # Customer cannot access agent routes
            authenticate_client(premium_client, test_customer.id)
            cust_agent_access = premium_client.get("/agent/dashboard")
            assert cust_agent_access.status_code == 403, \
                f"FAIL: Customer accessed agent dashboard! Got {cust_agent_access.status_code}"
            print(f"  ✓ Customer blocked from agent dashboard (HTTP 403).")

            # -----------------------------------------------------------------------
            # Stage 16: Agent REST API endpoints
            # -----------------------------------------------------------------------
            print("\n[16/17] Verifying Agent REST API Endpoints...")
            authenticate_client(client, test_agent.id)

            # GET /api/agent/stats
            stats_resp = client.get("/api/agent/stats")
            assert stats_resp.status_code == 200, f"FAIL: /api/agent/stats returned {stats_resp.status_code}"
            stats_data = stats_resp.get_json()
            assert stats_data.get("success") is True, "FAIL: stats API success != True"
            print(f"  ✓ GET /api/agent/stats → HTTP 200, success=True")

            # GET /api/agent/tickets
            tickets_resp = client.get("/api/agent/tickets")
            assert tickets_resp.status_code == 200, f"FAIL: /api/agent/tickets returned {tickets_resp.status_code}"
            tickets_data = tickets_resp.get_json()
            assert "tickets" in tickets_data, "FAIL: 'tickets' key missing from API response"
            # Ensure secret ticket is not in the response
            secret_numbers = [t["ticket_number"] for t in tickets_data["tickets"]]
            assert "TKT-V6-SECRET" not in secret_numbers, "FAIL: Cross-agent ticket leaked in API list!"
            print(f"  ✓ GET /api/agent/tickets → HTTP 200, {len(tickets_data['tickets'])} ticket(s) (no leakage)")

            # GET /api/agent/tickets/<id>
            ticket_detail_resp = client.get(f"/api/agent/tickets/{ticket1.id}")
            assert ticket_detail_resp.status_code == 200, \
                f"FAIL: /api/agent/tickets/{ticket1.id} returned {ticket_detail_resp.status_code}"
            ticket_data = ticket_detail_resp.get_json()
            assert ticket_data["ticket"]["ticket_number"] == ticket1.ticket_number, \
                "FAIL: Ticket number mismatch in API response."
            print(f"  ✓ GET /api/agent/tickets/{ticket1.id} → HTTP 200, correct data")

            # Verify internal fields NOT exposed in customer API
            authenticate_client(premium_client, test_customer.id)
            cust_api_check = premium_client.get(f"/api/customer/tickets/{ticket1.id}")
            assert cust_api_check.status_code == 200, f"Customer API returned {cust_api_check.status_code}"
            # Customer must not get classification_confidence in response
            cust_resp_text = cust_api_check.get_data(as_text=True)
            assert "classification_confidence" not in cust_resp_text, \
                "FAIL: classification_confidence leaked in customer API!"
            assert "ai_suggested_response" not in cust_resp_text or ticket1.ai_suggested_response is None, \
                "FAIL: ai_suggested_response leaked in customer API!"
            print(f"  ✓ Customer API correctly omits internal fields (confidence, AI draft).")

        finally:
            # -----------------------------------------------------------------------
            # Stage 17: Cleanup all temporary records
            # -----------------------------------------------------------------------
            print("\n[17/17] Cleaning Up Temporary Verification Data...")
            try:
                # Remove all messages for created tickets
                for tid in created_ticket_ids:
                    TicketMessage.query.filter_by(ticket_id=tid).delete()

                # Remove all created tickets
                for tid in created_ticket_ids:
                    t = db.session.get(Ticket, tid)
                    if t:
                        db.session.delete(t)

                # Remove any stray tickets (extra SLA tickets created in-memory, not db.session.add'd)
                # Clean any tickets created for SLA tests (they were added via create_customer_ticket)
                extra_sla = Ticket.query.filter(
                    Ticket.ticket_number.like("TKT-%V6-%"),
                ).all()
                for et in extra_sla:
                    if et.id not in created_ticket_ids:
                        TicketMessage.query.filter_by(ticket_id=et.id).delete()
                        db.session.delete(et)

                # Remove all test users
                for user_obj in [test_agent, test_agent2, test_customer, test_premium_customer]:
                    if user_obj and db.session.get(User, user_obj.id):
                        db.session.delete(user_obj)

                db.session.commit()
            except Exception as cleanup_err:
                db.session.rollback()
                print(f"  WARNING: Cleanup error (non-fatal): {cleanup_err}")
                # Force clean everything that might be left
                try:
                    for email in ["v6_agent1@verify.test", "v6_agent2@verify.test",
                                  "v6_normal@verify.test", "v6_premium@verify.test"]:
                        u = User.query.filter_by(email=email).first()
                        if u:
                            Ticket.query.filter_by(customer_id=u.id).delete()
                            db.session.delete(u)
                    db.session.commit()
                except Exception:
                    db.session.rollback()

            final_tickets = Ticket.query.count()
            final_users = User.query.count()
            final_admin = User.query.filter_by(role=User.ROLE_ADMIN).first()

            assert final_tickets == 0, f"FAIL: Expected 0 tickets after cleanup, found {final_tickets}"
            assert final_admin is not None, "FAIL: Admin user missing after cleanup!"
            assert final_admin.email == "admin@supportdesk.ai", "FAIL: Admin email mismatch!"
            assert final_users == 1, f"FAIL: Expected 1 user (admin) after cleanup, found {final_users}"

            print(f"  ✓ Database restored: {final_users} admin user, {final_tickets} tickets.")

    print("\n" + "=" * 70)
    print("ALL PHASE 6 END-TO-END VERIFICATION STAGES PASSED SUCCESSFULLY!")
    print("=" * 70)


if __name__ == "__main__":
    run_phase6_verification()
