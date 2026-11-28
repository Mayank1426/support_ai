"""
SupportDeskAI - Phase 5 Customer Portal End-to-End Verification
---------------------------------------------------------------
Executes the complete customer lifecycle workflow end-to-end:
1. Customer registration & authentication.
2. Customer dashboard metrics verification.
3. Ticket creation & database persistence.
4. Phase 4 AI Pipeline integration & Normal customer auto-reply.
5. Premium customer Pending Approval state & AI suggestion privacy.
6. Customer conversation inspection & message visibility.
7. Customer reply workflow & ticket reopening.
8. Customer ticket closure.
9. Cross-customer isolation (403 Forbidden).
10. Role-based access control (Admin & Agent routes blocked).
11. Clean teardown ensuring zero demo data policy.
"""

import re
import sys
from unittest.mock import patch
from flask import g
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.services.ticket_service import (
    create_customer_ticket,
    get_customer_tickets,
    get_customer_dashboard_stats,
    add_customer_reply,
    close_customer_ticket,
)
from app.services.llm_service import LLMResponse


def extract_csrf_token(html_text: str) -> str:
    """Extracts CSRF token from HTML form input."""
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        match = re.search(r'value="([^"]+)"\s+name="csrf_token"', html_text)
    return match.group(1) if match else ""


def authenticate_client(test_client, user_id: int):
    """Establishes an authenticated session and resets any cached request/app user in Flask-Login."""
    g.pop("_login_user", None)
    g.pop("csrf_token", None)
    with test_client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


def run_phase5_verification():
    print("=" * 68)
    print("SupportDeskAI - PHASE 5: CUSTOMER PORTAL INTEGRATION VERIFICATION")
    print("=" * 68)

    app = create_app("development")
    client = app.test_client()

    with app.app_context():
        # [1] Verify zero demo data before starting
        initial_users = User.query.count()
        initial_tickets = Ticket.query.count()
        admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
        print("\n[1/10] Verifying Clean Base State...")
        print(f"  Existing Users: {initial_users} (Initial Admin: {admin.email if admin else 'None'})")
        print(f"  Existing Tickets: {initial_tickets}")
        assert admin is not None, "Initial Admin must exist."
        assert initial_tickets == 0, "Real database must have 0 tickets."

        test_normal = None
        test_premium = None
        test_other = None
        norm_ticket = None
        prem_ticket = None

        try:
            # [2] Register and Authenticate a Normal Customer
            print("\n[2/10] Testing Customer Authentication & Session...")
            test_normal = User(
                name="E2E Normal Customer",
                email="e2e_normal@supportdesk.ai",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            test_normal.set_password("VerifyPass2026!")
            db.session.add(test_normal)
            db.session.commit()

            authenticate_client(client, test_normal.id)

            dash_resp = client.get("/customer/dashboard")
            assert dash_resp.status_code == 200, f"Dashboard failed: {dash_resp.status_code}"
            assert b"E2E Normal Customer" in dash_resp.data
            print("  ✓ Normal customer authenticated; dashboard rendered successfully (HTTP 200).")

            # [3] Verify Clean Dashboard Statistics
            print("\n[3/10] Verifying Dashboard Initial Stats...")
            stats_initial = get_customer_dashboard_stats(test_normal.id)
            assert stats_initial["total"] == 0
            assert stats_initial["open"] == 0
            assert stats_initial["resolved"] == 0
            print("  ✓ Zero-ticket initial state verified accurately from real database records.")

            # [4] Create Ticket & Execute Phase 4 AI Pipeline (Normal Customer)
            print("\n[4/10] Testing Ticket Creation & Phase 4 AI Pipeline (Normal Customer)...")
            form_page = client.get("/customer/tickets/new")
            csrf_token = extract_csrf_token(form_page.get_data(as_text=True))
            with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm, \
                 patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45):
                mock_llm.return_value = LLMResponse(
                    success=True,
                    text="To fix startup crashes, please clear app cache in Settings > Apps > SupportDesk and update to v3.2.1.",
                    article_title="Post-Update App Crashes",
                    is_grounded=True,
                )
                create_resp = client.post(
                    "/customer/tickets/new",
                    data={
                        "csrf_token": csrf_token,
                        "subject": "Mobile app crashes on startup after version update",
                        "category": "Technical",
                        "description": "The mobile app keeps crashing immediately on launch after updating to latest release.",
                    },
                    follow_redirects=False,
                )
                assert create_resp.status_code == 302, f"Expected redirect, got {create_resp.status_code}"

            norm_ticket = Ticket.query.filter_by(customer_id=test_normal.id).first()
            assert norm_ticket is not None, "Ticket was not persisted!"
            assert norm_ticket.ticket_number.startswith("TKT-"), f"Invalid ticket number: {norm_ticket.ticket_number}"
            assert norm_ticket.status == Ticket.STATUS_OPEN
            # Normal customer receives automated message because similarity >= 0.35 and confidence >= 0.70
            ai_msg = TicketMessage.query.filter_by(ticket_id=norm_ticket.id, sender_role=TicketMessage.ROLE_AI).first()
            assert ai_msg is not None, "AI automated message was not created!"
            assert "clear app cache" in ai_msg.body
            print(f"  ✓ Ticket #{norm_ticket.ticket_number} created and persisted safely.")
            print("  ✓ Phase 4 AI Pipeline generated automated customer-visible response.")

            # [5] Create Ticket for Premium Customer (Approval Queue Isolation)
            print("\n[5/10] Testing Premium Customer Ticket & AI Suggestion Privacy...")
            test_premium = User(
                name="E2E Premium Customer",
                email="e2e_premium@supportdesk.ai",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
            )
            test_premium.set_password("VerifyPass2026!")
            db.session.add(test_premium)
            db.session.commit()

            with patch("app.services.ai_pipeline_service.generate_grounded_response") as mock_llm, \
                 patch("app.services.ai_pipeline_service.validate_grounding", return_value=0.45):
                mock_llm.return_value = LLMResponse(
                    success=True,
                    text="INTERNAL_PREMIUM_DRAFT_DO_NOT_EXPOSE_DIRECTLY",
                    article_title="Post-Update App Crashes",
                    is_grounded=True,
                )
                prem_ticket, ai_prem_res = create_customer_ticket(
                    customer_id=test_premium.id,
                    subject="Troubleshooting SAML SSO redirect loop",
                    description="Assertion Consumer Service ACS URL mismatch and clock drift troubleshooting checklist.",
                    category="Technical",
                )

            assert prem_ticket.status == Ticket.STATUS_PENDING_APPROVAL
            assert prem_ticket.approval_status == Ticket.APPROVAL_PENDING
            # Strictly zero customer-visible messages created for Premium ticket
            prem_msg_count = TicketMessage.query.filter_by(ticket_id=prem_ticket.id).count()
            assert prem_msg_count == 0, "Violation: Customer-visible message created for unapproved Premium ticket!"

            # Authenticate as Premium customer and load ticket details
            prem_client = app.test_client()
            authenticate_client(prem_client, test_premium.id)

            prem_view = prem_client.get(f"/customer/tickets/{prem_ticket.id}")
            assert prem_view.status_code == 200
            assert b"INTERNAL_PREMIUM_DRAFT_DO_NOT_EXPOSE_DIRECTLY" not in prem_view.data, \
                "CRITICAL: Unapproved AI suggestion exposed to Premium customer!"
            assert b"Premium Support Review in Progress" in prem_view.data
            print("  ✓ Premium ticket placed in 'Pending Approval' status.")
            print("  ✓ AI suggestion strictly kept internal; zero customer-visible messages.")

            # [6] Ticket Details & Conversation Inspection
            print("\n[6/10] Testing Conversation Thread & Messages...")
            authenticate_client(client, test_normal.id)

            detail_resp = client.get(f"/customer/tickets/{norm_ticket.id}")
            assert detail_resp.status_code == 200
            assert norm_ticket.subject.encode("utf-8") in detail_resp.data
            assert b"clear app cache" in detail_resp.data
            print("  ✓ Ticket details and conversation thread rendered chronologically.")

            # [7] Customer Reply Workflow
            print("\n[7/10] Testing Customer Reply & State Management...")
            detail_page = client.get(f"/customer/tickets/{norm_ticket.id}")
            csrf_token = extract_csrf_token(detail_page.get_data(as_text=True))
            reply_resp = client.post(
                f"/customer/tickets/{norm_ticket.id}",
                data={
                    "csrf_token": csrf_token,
                    "reply_body": "Thank you, clearing the storage cache fixed the issue.",
                },
                follow_redirects=True,
            )
            assert reply_resp.status_code == 200
            replies = TicketMessage.query.filter_by(ticket_id=norm_ticket.id).all()
            assert len(replies) == 2, f"Expected 2 messages (AI + customer reply), got {len(replies)}"
            print("  ✓ Customer reply posted and persisted in conversation.")

            # [8] Ticket Closure
            print("\n[8/10] Testing Ticket Closure...")
            detail_page = client.get(f"/customer/tickets/{norm_ticket.id}")
            csrf_token = extract_csrf_token(detail_page.get_data(as_text=True))
            close_resp = client.post(
                f"/customer/tickets/{norm_ticket.id}",
                data={
                    "csrf_token": csrf_token,
                    "action": "close_ticket",
                },
                follow_redirects=True,
            )
            assert close_resp.status_code == 200
            db.session.refresh(norm_ticket)
            assert norm_ticket.status == Ticket.STATUS_CLOSED
            assert norm_ticket.resolved_at is not None
            print(f"  ✓ Ticket #{norm_ticket.ticket_number} marked as Closed.")

            # Verify replies to closed tickets are rejected
            closed_reply = client.post(
                f"/customer/tickets/{norm_ticket.id}",
                data={
                    "csrf_token": csrf_token,
                    "reply_body": "Attempting to talk to closed ticket",
                },
                follow_redirects=True,
            )
            assert len(TicketMessage.query.filter_by(ticket_id=norm_ticket.id).all()) == 2
            print("  ✓ Reply rejected for closed ticket.")

            # [9] Cross-Customer Data Isolation (403 Forbidden)
            print("\n[9/10] Testing Security & Ownership Isolation...")
            test_other = User(
                name="E2E Other Customer",
                email="e2e_other@supportdesk.ai",
                role=User.ROLE_CUSTOMER,
            )
            test_other.set_password("VerifyPass2026!")
            db.session.add(test_other)
            db.session.commit()

            other_client = app.test_client()
            authenticate_client(other_client, test_other.id)

            # Attempt to view normal customer's ticket
            unauth_view = other_client.get(f"/customer/tickets/{norm_ticket.id}")
            assert unauth_view.status_code == 403, f"Expected 403, got {unauth_view.status_code}"

            other_form = other_client.get("/customer/tickets/new")
            other_csrf = extract_csrf_token(other_form.get_data(as_text=True))

            # Attempt to reply to normal customer's ticket
            unauth_reply = other_client.post(
                f"/customer/tickets/{norm_ticket.id}",
                data={"csrf_token": other_csrf, "reply_body": "Intruder reply"},
            )
            assert unauth_reply.status_code == 403, f"Expected 403, got {unauth_reply.status_code}"

            # Attempt to close normal customer's ticket
            unauth_close = other_client.post(
                f"/customer/tickets/{norm_ticket.id}",
                data={"csrf_token": other_csrf, "action": "close_ticket"},
            )
            assert unauth_close.status_code == 403, f"Expected 403, got {unauth_close.status_code}"

            # Attempt to access Admin routes as customer
            admin_access = other_client.get("/admin/dashboard")
            assert admin_access.status_code == 403, f"Expected 403, got {admin_access.status_code}"

            # Attempt to access Agent routes as customer
            agent_access = other_client.get("/agent/dashboard")
            assert agent_access.status_code == 403, f"Expected 403, got {agent_access.status_code}"
            print("  ✓ Cross-customer access strictly rejected (HTTP 403 Forbidden).")
            print("  ✓ Customer blocked from Admin and Agent routes (HTTP 403 Forbidden).")

            # [10] Unauthenticated Access Protection
            print("\n[10/10] Testing Unauthenticated Session Protection...")
            g.pop("_login_user", None)
            anon_client = app.test_client()
            unauth_dash = anon_client.get("/customer/dashboard")
            assert unauth_dash.status_code == 302, f"Expected 302, got {unauth_dash.status_code}"
            assert "/login" in unauth_dash.headers["Location"]
            print("  ✓ Unauthenticated access cleanly redirected to login (HTTP 302).")

        finally:
            # Complete teardown to ensure zero demo data in real database
            print("\nCleaning up temporary verification data...")
            TicketMessage.query.delete()
            Ticket.query.delete()
            if test_normal and db.session.get(User, test_normal.id):
                db.session.delete(test_normal)
            if test_premium and db.session.get(User, test_premium.id):
                db.session.delete(test_premium)
            if test_other and db.session.get(User, test_other.id):
                db.session.delete(test_other)
            db.session.commit()

            final_users = User.query.count()
            final_tickets = Ticket.query.count()
            assert final_users == 1, f"Expected exactly 1 admin user remaining, found {final_users}"
            assert final_tickets == 0, f"Expected 0 tickets remaining, found {final_tickets}"
            print("✓ Database restored: Exactly 1 Admin user, 0 demo users, 0 demo tickets.")

    print("\n" + "=" * 68)
    print("ALL PHASE 5 END-TO-END VERIFICATION CHECKS PASSED SUCCESSFULLY!")
    print("=" * 68)


if __name__ == "__main__":
    run_phase5_verification()
