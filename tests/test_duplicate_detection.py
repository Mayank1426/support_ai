"""
SupportDeskAI - Automated Tests: Duplicate Ticket Detection (Phase 10)
---------------------------------------------------------------------
Verifies:
1. Duplicate detection when similarity >= 0.80 for the same customer within 24h.
2. No duplicate detected when similarity < 0.80.
3. 24-hour time window enforcement (tickets older than 24h are ignored).
4. Ticket status enforcement (only Open tickets are eligible candidates).
5. Multiple matches: links to highest-scoring candidate.
6. Cross-customer isolation (tickets of different customers are NEVER linked).
7. Zero-vector and empty tokens edge case handling.
8. Ticket creation workflow integration and prevention of auto-generated replies on duplicates.
9. Self-exclusion (a ticket is never linked to itself).
10. Model properties and template helper behavior.
"""

import unittest
from datetime import datetime, timedelta

from app import create_app
from app.extensions import db
from app.models.message import TicketMessage
from app.models.ticket import Ticket
from app.models.user import User
from app.services.duplicate_service import detect_duplicate_ticket
from app.services.ticket_service import create_customer_ticket


class TestDuplicateTicketDetection(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["WTF_CSRF_ENABLED"] = False

        self.client = self.app.test_client()

        with self.app.app_context():
            db.create_all()

            # Create test customers
            self.customer_a = User(
                email="customer.a@example.com",
                full_name="Customer Alice",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            self.customer_a.set_password("AliceSecure2026!")

            self.customer_b = User(
                email="customer.b@example.com",
                full_name="Customer Bob",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            self.customer_b.set_password("BobSecure2026!")

            self.agent = User(
                email="agent.dave@supportdesk.ai",
                full_name="Agent Dave",
                role=User.ROLE_AGENT,
            )
            self.agent.set_password("AgentSecure2026!")

            db.session.add_all([self.customer_a, self.customer_b, self.agent])
            db.session.commit()

            self.cust_a_id = self.customer_a.id
            self.cust_b_id = self.customer_b.id
            self.agent_id = self.agent.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_01_identical_ticket_detected_as_duplicate(self):
        """Identical subject and description within 24h for same customer should detect duplicate with score >= 0.80."""
        with self.app.app_context():
            # Create original ticket
            orig = Ticket(
                ticket_number="TKT-2026-0001",
                customer_id=self.cust_a_id,
                subject="Cannot login to account",
                description="I am getting an invalid password error whenever I try to log into my dashboard.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=2),
            )
            db.session.add(orig)
            db.session.commit()

            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="Cannot login to account",
                description="I am getting an invalid password error whenever I try to log into my dashboard.",
            )

            self.assertIsNotNone(matched)
            self.assertEqual(matched.id, orig.id)
            self.assertGreaterEqual(score, 0.80)

    def test_02_paraphrased_high_similarity_detected_as_duplicate(self):
        """Paraphrased ticket sharing core terminology >= 0.80 should be detected."""
        with self.app.app_context():
            orig = Ticket(
                ticket_number="TKT-2026-0002",
                customer_id=self.cust_a_id,
                subject="Subscription billing payment failed unexpectedly",
                description="My credit card subscription payment failed unexpectedly on renewal date invoice #9921.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=5),
            )
            db.session.add(orig)
            db.session.commit()

            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="Subscription billing payment failed renewal",
                description="My credit card subscription payment failed unexpectedly on renewal invoice #9921.",
            )

            self.assertIsNotNone(matched)
            self.assertEqual(matched.id, orig.id)
            self.assertGreaterEqual(score, 0.80)

    def test_03_different_topic_not_detected_as_duplicate(self):
        """Low-similarity tickets (< 0.80) should NOT be flagged as duplicates."""
        with self.app.app_context():
            orig = Ticket(
                ticket_number="TKT-2026-0003",
                customer_id=self.cust_a_id,
                subject="Database query timeout error",
                description="Postgres database query timeout error while generating heavy monthly financial ledger report.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=3),
            )
            db.session.add(orig)
            db.session.commit()

            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="How to invite team members",
                description="I would like to know how to add new collaborators and team members to our organization.",
            )

            self.assertIsNone(matched)
            self.assertLess(score, 0.80)

    def test_04_older_than_24h_ignored(self):
        """Tickets created more than 24 hours ago MUST be ignored even if identical."""
        with self.app.app_context():
            old_ticket = Ticket(
                ticket_number="TKT-2026-OLD1",
                customer_id=self.cust_a_id,
                subject="Cannot reset password link expired",
                description="Password reset email link expired before I could open it and reset my password.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=25),  # 25 hours ago (> 24h)
            )
            db.session.add(old_ticket)
            db.session.commit()

            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="Cannot reset password link expired",
                description="Password reset email link expired before I could open it and reset my password.",
            )

            self.assertIsNone(matched)
            self.assertEqual(score, 0.0)

    def test_05_closed_and_resolved_tickets_ignored(self):
        """Only tickets with status 'Open' are considered; Closed and Resolved tickets are ignored."""
        with self.app.app_context():
            closed_ticket = Ticket(
                ticket_number="TKT-2026-CLOSED",
                customer_id=self.cust_a_id,
                subject="Refund request for duplicate charge",
                description="Please refund the duplicate charge on my credit card statement for transaction #4411.",
                status=Ticket.STATUS_CLOSED,
                created_at=datetime.utcnow() - timedelta(hours=2),
            )
            resolved_ticket = Ticket(
                ticket_number="TKT-2026-RESOLVED",
                customer_id=self.cust_a_id,
                subject="Refund request for duplicate charge",
                description="Please refund the duplicate charge on my credit card statement for transaction #4411.",
                status=Ticket.STATUS_RESOLVED,
                created_at=datetime.utcnow() - timedelta(hours=3),
            )
            db.session.add_all([closed_ticket, resolved_ticket])
            db.session.commit()

            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="Refund request for duplicate charge",
                description="Please refund the duplicate charge on my credit card statement for transaction #4411.",
            )

            self.assertIsNone(matched)
            self.assertEqual(score, 0.0)

    def test_06_cross_customer_isolation_never_links(self):
        """Identical tickets belonging to DIFFERENT customers must NEVER be linked."""
        with self.app.app_context():
            ticket_a = Ticket(
                ticket_number="TKT-2026-CUSTA",
                customer_id=self.cust_a_id,
                subject="API rate limit exceeded unexpectedly",
                description="We are receiving 429 Too Many Requests errors even though we have not hit the rate limit quota.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=1),
            )
            db.session.add(ticket_a)
            db.session.commit()

            # Customer B submits identical ticket
            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_b_id,  # Customer B
                subject="API rate limit exceeded unexpectedly",
                description="We are receiving 429 Too Many Requests errors even though we have not hit the rate limit quota.",
            )

            self.assertIsNone(matched)
            self.assertEqual(score, 0.0)

    def test_07_multiple_candidate_matches_links_to_highest_score(self):
        """When multiple eligible open tickets exist, links to the highest-scoring candidate."""
        with self.app.app_context():
            cand1 = Ticket(
                ticket_number="TKT-2026-CAND1",
                customer_id=self.cust_a_id,
                subject="VPN connection drops repeatedly",
                description="My VPN connection drops every 10 minutes when connected to the European regional gateway.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=10),
            )
            cand2 = Ticket(
                ticket_number="TKT-2026-CAND2",
                customer_id=self.cust_a_id,
                subject="VPN connection gateway timeout European server",
                description="VPN connection gateway timeout European regional server drops repeatedly every 10 minutes.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=2),
            )
            db.session.add_all([cand1, cand2])
            db.session.commit()

            # Query text matching cand2 much more closely
            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="VPN connection gateway timeout European server",
                description="VPN connection gateway timeout European regional server drops repeatedly every 10 minutes.",
            )

            self.assertIsNotNone(matched)
            self.assertEqual(matched.id, cand2.id)
            self.assertGreaterEqual(score, 0.95)

    def test_08_zero_vector_and_empty_tokens_handled_safely(self):
        """Text consisting solely of punctuation, spaces, or stop words handles gracefully without error."""
        with self.app.app_context():
            orig = Ticket(
                ticket_number="TKT-2026-EMPTY1",
                customer_id=self.cust_a_id,
                subject="General Inquiry",
                description="Help me please with this issue.",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=1),
            )
            db.session.add(orig)
            db.session.commit()

            # Punctuation and whitespace only
            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="???",
                description="... !!!",
            )
            self.assertIsNone(matched)
            self.assertEqual(score, 0.0)

    def test_09_create_customer_ticket_workflow_integration(self):
        """create_customer_ticket() persists duplicate ticket, links it, and skips automated AI response."""
        with self.app.app_context():
            # First ticket
            ticket1, ai1 = create_customer_ticket(
                customer_id=self.cust_a_id,
                subject="How do I change my account email address?",
                description="I need assistance changing the primary contact email address associated with my account.",
            )
            self.assertIsNotNone(ticket1)
            self.assertFalse(ticket1.is_duplicate)
            self.assertIsNone(ticket1.duplicate_of_id)

            # Second ticket submitted shortly after by same customer
            ticket2, ai2 = create_customer_ticket(
                customer_id=self.cust_a_id,
                subject="How do I change my account email address?",
                description="I need assistance changing the primary contact email address associated with my account.",
            )

            self.assertIsNotNone(ticket2)
            # Ticket 2 must exist as its own distinct record
            self.assertNotEqual(ticket1.id, ticket2.id)
            self.assertNotEqual(ticket1.ticket_number, ticket2.ticket_number)

            # Must be linked as duplicate
            self.assertTrue(ticket2.is_duplicate)
            self.assertEqual(ticket2.duplicate_of_id, ticket1.id)
            self.assertGreaterEqual(ticket2.duplicate_similarity_score, 0.80)
            self.assertEqual(ticket2.duplicate_of_ticket_number, ticket1.ticket_number)

            # AI Decision for duplicate must NOT be auto_answer
            self.assertIsNotNone(ai2)
            self.assertEqual(ai2.decision, "duplicate_linked")

            # Must NOT create an automated AI message on the duplicate ticket
            ai_messages = TicketMessage.query.filter_by(
                ticket_id=ticket2.id,
                sender_role=TicketMessage.ROLE_AI,
            ).all()
            self.assertEqual(len(ai_messages), 0)

            # Parent ticket's duplicates relationship should reflect the child
            parent_dups = ticket1.duplicates.all()
            self.assertEqual(len(parent_dups), 1)
            self.assertEqual(parent_dups[0].id, ticket2.id)

    def test_10_self_exclusion_prevents_linking_to_itself(self):
        """exclude_ticket_id parameter prevents a ticket from comparing against or linking to itself."""
        with self.app.app_context():
            ticket = Ticket(
                ticket_number="TKT-2026-SELF1",
                customer_id=self.cust_a_id,
                subject="Export data to CSV format",
                description="How can I export my monthly analytics data into a downloadable CSV spreadsheet?",
                status=Ticket.STATUS_OPEN,
                created_at=datetime.utcnow() - timedelta(hours=1),
            )
            db.session.add(ticket)
            db.session.commit()

            matched, score = detect_duplicate_ticket(
                customer_id=self.cust_a_id,
                subject="Export data to CSV format",
                description="How can I export my monthly analytics data into a downloadable CSV spreadsheet?",
                exclude_ticket_id=ticket.id,
            )

            self.assertIsNone(matched)
            self.assertEqual(score, 0.0)

    def test_11_customer_ticket_details_renders_duplicate_banner(self):
        """Customer viewing their own duplicate ticket sees the linked duplicate alert banner."""
        with self.app.app_context():
            orig = Ticket(
                ticket_number="TKT-2026-PAR1",
                customer_id=self.cust_a_id,
                subject="Unable to upgrade subscription plan",
                description="The upgrade subscription plan button on the billing settings page is disabled.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(orig)
            db.session.commit()

            dup = Ticket(
                ticket_number="TKT-2026-DUP1",
                customer_id=self.cust_a_id,
                subject="Unable to upgrade subscription plan",
                description="The upgrade subscription plan button on the billing settings page is disabled.",
                status=Ticket.STATUS_OPEN,
                duplicate_of_id=orig.id,
                duplicate_similarity_score=0.98,
            )
            db.session.add(dup)
            db.session.commit()
            dup_id = dup.id
            orig_id = orig.id

        # Login as customer A
        with self.client:
            self.client.post("/login", data={"email": "customer.a@example.com", "password": "AliceSecure2026!"})
            response = self.client.get(f"/customer/tickets/{dup_id}")
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Linked Request Notice", response.data)
            self.assertIn(b"TKT-2026-PAR1", response.data)
            self.assertIn(b"Linked Duplicate", response.data)

            # View parent ticket: should see linked submissions banner
            response_parent = self.client.get(f"/customer/tickets/{orig_id}")
            self.assertEqual(response_parent.status_code, 200)
            self.assertIn(b"Linked Submissions", response_parent.data)
            self.assertIn(b"TKT-2026-DUP1", response_parent.data)

    def test_12_cross_customer_access_forbidden_403(self):
        """Customer B attempting to access Customer A's duplicate ticket receives 403 Forbidden."""
        with self.app.app_context():
            ticket_a = Ticket(
                ticket_number="TKT-2026-PRIV1",
                customer_id=self.cust_a_id,
                subject="Private account data inquiry",
                description="Please provide copies of my billing statements and invoices for the past six months.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(ticket_a)
            db.session.commit()
            priv_id = ticket_a.id

        # Login as customer B
        with self.client:
            self.client.post("/login", data={"email": "customer.b@example.com", "password": "BobSecure2026!"})
            response = self.client.get(f"/customer/tickets/{priv_id}")
            self.assertEqual(response.status_code, 403)

    def test_13_agent_ticket_details_renders_duplicate_alert_and_sidebar(self):
        """Agent inspecting a duplicate ticket sees similarity score and parent ticket link."""
        with self.app.app_context():
            parent = Ticket(
                ticket_number="TKT-2026-AGPAR",
                customer_id=self.cust_a_id,
                subject="Domain DNS verification failed",
                description="Our custom domain DNS TXT verification record is not propagating after 48 hours.",
                status=Ticket.STATUS_OPEN,
            )
            db.session.add(parent)
            db.session.commit()

            child = Ticket(
                ticket_number="TKT-2026-AGCHD",
                customer_id=self.cust_a_id,
                subject="Domain DNS verification failed propagation",
                description="Our custom domain DNS TXT verification record is not propagating after 48 hours.",
                status=Ticket.STATUS_OPEN,
                duplicate_of_id=parent.id,
                duplicate_similarity_score=0.92,
            )
            db.session.add(child)
            db.session.commit()
            child_id = child.id

        # Login as agent
        with self.client:
            self.client.post(
                "/login",
                data={"email": "agent.dave@supportdesk.ai", "password": "AgentSecure2026!", "role": "agent"},
            )
            response = self.client.get(f"/agent/tickets/{child_id}")
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Duplicate Ticket Detected", response.data)
            self.assertIn(b"92.0%", response.data)
            self.assertIn(b"TKT-2026-AGPAR", response.data)
            self.assertIn(b"Duplicate Match", response.data)


if __name__ == "__main__":
    unittest.main()
