"""
SupportDeskAI - Phase 11: Priority & SLA Management Test Suite
--------------------------------------------------------------
Tests all business and academic requirements for Phase 11:
1. Support exactly three priorities: Urgent, High, Normal.
2. SLA targets:
   - Urgent: 2 hours
   - High: 8 hours
   - Normal: 24 hours
3. Keyword-based priority detection (Urgent, High).
4. Sentiment-based priority detection (Positive, Neutral, Negative).
5. Rule 5: If a customer is Premium and the ticket has negative sentiment, assign Urgent priority.
6. Calculate SLA deadlines, remaining time, and elapsed percentage using start time and deadline.
7. Highlight tickets when 80% of their SLA duration has elapsed (last 20% remaining).
8. SLA states: Below 80% = Normal, >=80% = Warning, Deadline passed = Overdue.
9. Backend authority: Customer-submitted priority values are never trusted.
10. Agent dashboard displays priority, SLA information, and filters correctly.
11. Migration safety: Legacy Medium and Low mapped to Normal; existing records preserved.
"""

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from app import create_app, db
from app.models.ticket import Ticket, SLAState
from app.models.user import User
from app.services.priority_service import (
    analyze_sentiment,
    detect_priority_by_keywords,
    determine_ticket_priority,
    calculate_sla_deadline,
    normalize_priority_string,
)
from app.services.ticket_service import create_customer_ticket, get_agent_tickets


class TestPriorityAndSLAManagement(unittest.TestCase):
    """Phase 11 Priority and SLA test suite."""

    def setUp(self):
        self.app = create_app("testing")
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.client = self.app.test_client()
        db.create_all()

        # Create test users
        self.normal_customer = User(
            email="normal_cust@test.com",
            full_name="Normal Customer",
            role="customer",
            customer_tier=User.TIER_NORMAL,
        )
        self.normal_customer.set_password("TestPass123!")

        self.premium_customer = User(
            email="premium_cust@test.com",
            full_name="Premium Customer",
            role="customer",
            customer_tier=User.TIER_PREMIUM,
        )
        self.premium_customer.set_password("TestPass123!")

        self.agent = User(
            email="agent1@supportdesk.ai",
            full_name="Support Agent One",
            role="agent",
        )
        self.agent.set_password("AgentPass123!")

        db.session.add_all([self.normal_customer, self.premium_customer, self.agent])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    # --------------------------------------------------------------------------
    # 1. Three Priority Levels & Exact SLA Targets
    # --------------------------------------------------------------------------
    def test_01_three_priority_levels_and_sla_targets(self):
        """Verify exactly three priorities supported with targets: Urgent=2h, High=8h, Normal=24h."""
        self.assertEqual(Ticket.VALID_PRIORITIES, ("Urgent", "High", "Normal"))
        self.assertEqual(len(Ticket.VALID_PRIORITIES), 3)

        now = datetime(2026, 6, 1, 10, 0, 0)
        self.assertEqual(calculate_sla_deadline("Urgent", now), now + timedelta(hours=2))
        self.assertEqual(calculate_sla_deadline("High", now), now + timedelta(hours=8))
        self.assertEqual(calculate_sla_deadline("Normal", now), now + timedelta(hours=24))

    def test_02_legacy_priority_normalization(self):
        """Legacy 'Medium' and 'Low' values safely normalize to 'Normal'."""
        self.assertEqual(normalize_priority_string("Medium"), "Normal")
        self.assertEqual(normalize_priority_string("Low"), "Normal")
        self.assertEqual(normalize_priority_string("normal"), "Normal")
        self.assertEqual(normalize_priority_string("high"), "High")
        self.assertEqual(normalize_priority_string("urgent"), "Urgent")
        self.assertEqual(normalize_priority_string(None), "Normal")
        self.assertEqual(normalize_priority_string("invalid_xyz"), "Normal")

    # --------------------------------------------------------------------------
    # 2. Keyword-Based Priority Detection
    # --------------------------------------------------------------------------
    def test_03_keyword_detection_urgent(self):
        """Emergency, outage, system down, and critical terms trigger Urgent priority."""
        urgent_cases = [
            "Emergency: production server down and unreachable",
            "Critical outage impacting all customer payments",
            "System crashed with severe data loss, need help asap",
            "Service offline immediately after update",
            "Urgent: database completely broken",
        ]
        for text in urgent_cases:
            detected = detect_priority_by_keywords(text)
            self.assertEqual(detected, "Urgent", f"Failed for text: {text}")

    def test_04_keyword_detection_high(self):
        """Major bugs, login lockouts, and billing disputes trigger High priority."""
        high_cases = [
            "Major bug in the reporting export feature",
            "I was charged twice on my credit card for invoice 402",
            "Cannot login to my account after password reset",
            "Unable to access the customer dashboard error 500",
            "Billing dispute regarding unauthorized charge",
            "We have a strict deadline and this issue is time sensitive",
        ]
        for text in high_cases:
            detected = detect_priority_by_keywords(text)
            self.assertEqual(detected, "High", f"Failed for text: {text}")

    def test_05_keyword_detection_normal(self):
        """Standard inquiries without urgency keywords trigger Normal priority."""
        normal_cases = [
            "Where can I find the user manual for feature settings?",
            "How do I update my profile notification preferences?",
            "Question regarding upcoming product roadmap",
            "General inquiry about supported file formats",
        ]
        for text in normal_cases:
            detected = detect_priority_by_keywords(text)
            self.assertEqual(detected, "Normal", f"Failed for text: {text}")

    # --------------------------------------------------------------------------
    # 3. Sentiment Analysis (Positive, Neutral, Negative)
    # --------------------------------------------------------------------------
    def test_06_sentiment_analysis_categories(self):
        """Verify deterministic positive, neutral, and negative sentiment classification."""
        # Positive
        pos_score, pos_label = analyze_sentiment("Thank you so much! Great support, very helpful and wonderful agent.")
        self.assertGreater(pos_score, 0.05)
        self.assertEqual(pos_label, "positive")

        # Neutral
        neu_score, neu_label = analyze_sentiment("Please tell me the procedure to download invoice copies.")
        self.assertAlmostEqual(neu_score, 0.0, places=1)
        self.assertEqual(neu_label, "neutral")

        # Negative
        neg_score, neg_label = analyze_sentiment("I am extremely frustrated and angry. Terrible service and completely broken app.")
        self.assertLess(neg_score, -0.05)
        self.assertEqual(neg_label, "negative")

    def test_07_sentiment_negation_handling(self):
        """Negation words flip sentiment polarity properly (e.g. 'not good' -> negative)."""
        score, label = analyze_sentiment("The recent patch is not good and does not work.")
        self.assertLess(score, 0.0)
        self.assertEqual(label, "negative")

    # --------------------------------------------------------------------------
    # 4. Rule 5: Premium Customer + Negative Sentiment = Urgent Priority
    # --------------------------------------------------------------------------
    def test_08_premium_negative_sentiment_triggers_urgent(self):
        """Rule 5: Premium customer with negative sentiment ALWAYS gets Urgent priority (2-hour SLA)."""
        # Even without outage keywords, negative sentiment + Premium = Urgent
        subject = "Account portal issue"
        description = "I am deeply disappointed and frustrated with the recurring glitches on my profile."

        ticket, _ = create_customer_ticket(
            customer_id=self.premium_customer.id,
            subject=subject,
            description=description,
        )

        self.assertEqual(ticket.priority, "Urgent")
        self.assertEqual(ticket.sentiment_label, "negative")
        self.assertLess(ticket.sentiment_score, -0.05)
        # SLA must be 2 hours for Urgent
        diff_hours = int(round((ticket.sla_deadline - ticket.created_at).total_seconds() / 3600))
        self.assertEqual(diff_hours, 2)

    def test_09_normal_customer_negative_sentiment_does_not_trigger_urgent(self):
        """Normal customer with negative sentiment gets High priority (not Urgent unless outage keywords)."""
        subject = "Account portal issue"
        description = "I am deeply disappointed and frustrated with the recurring glitches on my profile."

        ticket, _ = create_customer_ticket(
            customer_id=self.normal_customer.id,
            subject=subject,
            description=description,
        )

        self.assertEqual(ticket.priority, "High")
        self.assertEqual(ticket.sentiment_label, "negative")
        # SLA must be 8 hours for High
        diff_hours = int(round((ticket.sla_deadline - ticket.created_at).total_seconds() / 3600))
        self.assertEqual(diff_hours, 8)

    # --------------------------------------------------------------------------
    # 5. Backend Authority (Never trust customer-submitted priority)
    # --------------------------------------------------------------------------
    def test_10_backend_authority_ignores_customer_priority(self):
        """Customer-submitted priority is ignored; backend logic assigns priority authoritatively."""
        # Customer claims ticket is "Normal", but text contains emergency outage keywords -> Urgent
        ticket, _ = create_customer_ticket(
            customer_id=self.normal_customer.id,
            subject="Emergency: production server down",
            description="Our primary server is offline and services are crashed.",
            priority="Normal",  # Customer passed Normal
        )
        self.assertEqual(ticket.priority, "Urgent")

        # Customer claims ticket is "Urgent", but text is a routine question with neutral sentiment -> Normal
        ticket2, _ = create_customer_ticket(
            customer_id=self.normal_customer.id,
            subject="How to export logs",
            description="Could you please guide me on how to export CSV activity logs?",
            priority="Urgent",  # Customer tried to jump queue
        )
        self.assertEqual(ticket2.priority, "Normal")
        diff_hours2 = int(round((ticket2.sla_deadline - ticket2.created_at).total_seconds() / 3600))
        self.assertEqual(diff_hours2, 24)

    # --------------------------------------------------------------------------
    # 6. SLA Elapsed Percentage & State Calculations (Rule 4 & 7)
    # --------------------------------------------------------------------------
    def test_11_sla_elapsed_percentage_calculation(self):
        """SLA elapsed percentage calculates correctly from start time and deadline."""
        start = datetime.utcnow() - timedelta(hours=6)
        deadline = start + timedelta(hours=8)  # 8 hour High SLA, 6 hours elapsed = 75%

        t = Ticket(
            ticket_number="TKT-SLA-TEST",
            customer_id=self.normal_customer.id,
            subject="Test subject",
            description="Test description text for ticket",
            priority="High",
            created_at=start,
            sla_deadline=deadline,
        )

        self.assertAlmostEqual(t.sla_elapsed_percentage, 75.0, delta=1.0)
        self.assertFalse(t.is_overdue)
        self.assertFalse(t.is_approaching_sla)
        self.assertEqual(t.sla_state, "Normal")

    def test_12_sla_warning_state_at_80_percent_elapsed(self):
        """Rule 4 & 7: When 80% or more of SLA duration has elapsed, ticket state is Warning."""
        start = datetime.utcnow() - timedelta(hours=7)
        deadline = start + timedelta(hours=8)  # 8h SLA, 7h elapsed = 87.5% (>= 80%)

        t = Ticket(
            ticket_number="TKT-SLA-WARN",
            customer_id=self.normal_customer.id,
            subject="Test warning ticket",
            description="Testing warning state transition at 80% duration elapsed.",
            priority="High",
            created_at=start,
            sla_deadline=deadline,
        )

        self.assertGreaterEqual(t.sla_elapsed_percentage, 80.0)
        self.assertFalse(t.is_overdue)
        self.assertTrue(t.is_approaching_sla)
        self.assertEqual(t.sla_state, "Warning")

    def test_13_sla_overdue_state_when_deadline_passed(self):
        """Rule 4: When deadline has passed, ticket state is Overdue."""
        start = datetime.utcnow() - timedelta(hours=3)
        deadline = start + timedelta(hours=2)  # Urgent 2h SLA, 3 hours elapsed (past deadline)

        t = Ticket(
            ticket_number="TKT-SLA-OVERDUE",
            customer_id=self.normal_customer.id,
            subject="Overdue ticket",
            description="Ticket that has exceeded its SLA commitment time.",
            priority="Urgent",
            created_at=start,
            sla_deadline=deadline,
        )

        self.assertTrue(t.is_overdue)
        self.assertEqual(t.sla_state, "Overdue")
        self.assertEqual(t.sla_display, "Overdue")

    # --------------------------------------------------------------------------
    # 7. Agent Dashboard Display and Filtering
    # --------------------------------------------------------------------------
    def test_14_agent_dashboard_priority_filtering(self):
        """Agent can filter tickets strictly by Urgent, High, and Normal."""
        t1, _ = create_customer_ticket(
            self.normal_customer.id,
            "Urgent: server down",
            "Emergency critical outage issue on server.",
        )
        t2, _ = create_customer_ticket(
            self.normal_customer.id,
            "Charged twice on subscription",
            "I have an unauthorized duplicate charge on my bill.",
        )
        t3, _ = create_customer_ticket(
            self.normal_customer.id,
            "General questions on product",
            "Where can I find the product documentation for v2?",
        )

        urgent_tickets = get_agent_tickets(self.agent.id, priority="Urgent")
        self.assertTrue(any(t.ticket_number == t1.ticket_number for t in urgent_tickets))
        self.assertFalse(any(t.ticket_number == t3.ticket_number for t in urgent_tickets))

        high_tickets = get_agent_tickets(self.agent.id, priority="High")
        self.assertTrue(any(t.ticket_number == t2.ticket_number for t in high_tickets))

        normal_tickets = get_agent_tickets(self.agent.id, priority="Normal")
        self.assertTrue(any(t.ticket_number == t3.ticket_number for t in normal_tickets))

    def test_15_agent_dashboard_renders_with_phase11_priorities(self):
        """Agent dashboard HTML renders with new priority options and SLA pill states."""
        # Authenticate agent
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(self.agent.id)
            sess["_fresh"] = True

        res = self.client.get("/agent/dashboard")
        self.assertEqual(res.status_code, 200)
        html = res.data.decode("utf-8")

        # Verify priority filter contains Urgent, High, Normal
        self.assertIn('<option value="Urgent">Urgent</option>', html)
        self.assertIn('<option value="High">High</option>', html)
        self.assertIn('<option value="Normal">Normal</option>', html)
        # Verify legacy Medium and Low options are removed from the filter
        self.assertNotIn('<option value="Medium">Medium</option>', html)
        self.assertNotIn('<option value="Low">Low</option>', html)


if __name__ == "__main__":
    unittest.main()
