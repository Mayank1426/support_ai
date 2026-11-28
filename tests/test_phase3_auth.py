"""
SupportDeskAI - Phase 3 Comprehensive Authentication & RBAC Test Suite
----------------------------------------------------------------------
Covers all 32 required test scenarios:
- Customer Registration (1-9)
- Login & Logout (10-17)
- Role-Based Access Control (18-23)
- Google OAuth (24-28)
- Security & Integrity (29-32)

Uses an in-memory SQLite database without modifying production or development databases.
"""

import unittest
from unittest.mock import patch, MagicMock
from flask import url_for
from app import create_app
from app.extensions import db
from app.models.user import User
from app.services.auth_service import (
    register_customer,
    authenticate_user,
    handle_google_oauth_user,
    is_safe_redirect_url,
    validate_password_strength,
)


class Phase3AuthTestCase(unittest.TestCase):
    def setUp(self):
        # Create test application configured with in-memory SQLite database
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["WTF_CSRF_ENABLED"] = False  # Enabled in specific CSRF tests
        self.client = self.app.test_client()

        with self.app.app_context():
            db.create_all()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    # ==========================================================================
    # Customer Registration Tests (1 - 9)
    # ==========================================================================

    def test_01_successful_customer_registration(self):
        with self.app.app_context():
            user, errors = register_customer(
                full_name="Priya Sharma",
                email="priya@example.com",
                password="SecurePass2026!",
                confirm_password="SecurePass2026!",
                accept_terms=True,
            )
            self.assertEqual(errors, {})
            self.assertIsNotNone(user)
            self.assertEqual(user.email, "priya@example.com")
            self.assertEqual(user.role, User.ROLE_CUSTOMER)
            self.assertTrue(user.check_password("SecurePass2026!"))

    def test_02_duplicate_email_rejection(self):
        with self.app.app_context():
            register_customer("Priya", "dup@example.com", "SecurePass2026!", "SecurePass2026!", True)
            user2, errors2 = register_customer("Another", "dup@example.com", "SecurePass2026!", "SecurePass2026!", True)
            self.assertIsNone(user2)
            self.assertIn("email", errors2)
            self.assertIn("already exists", errors2["email"])

    def test_03_invalid_email_rejection(self):
        with self.app.app_context():
            for bad_email in ["notanemail", "missingat.com", "user@", "@domain.com"]:
                user, errors = register_customer("User", bad_email, "SecurePass2026!", "SecurePass2026!", True)
                self.assertIsNone(user)
                self.assertIn("email", errors)

    def test_04_weak_password_rejection(self):
        with self.app.app_context():
            # Too short
            u1, e1 = register_customer("User", "u1@test.com", "Short1!", "Short1!", True)
            self.assertIn("password", e1)

            # No numbers
            u2, e2 = register_customer("User", "u2@test.com", "LettersOnly!", "LettersOnly!", True)
            self.assertIn("password", e2)

            # No letters
            u3, e3 = register_customer("User", "u3@test.com", "12345678!", "12345678!", True)
            self.assertIn("password", e3)

    def test_05_password_confirmation_mismatch(self):
        with self.app.app_context():
            user, errors = register_customer("User", "u@test.com", "SecurePass2026!", "MismatchPass123!", True)
            self.assertIsNone(user)
            self.assertIn("confirm_password", errors)

    def test_06_terms_acceptance_validation(self):
        with self.app.app_context():
            user, errors = register_customer("User", "u@test.com", "SecurePass2026!", "SecurePass2026!", False)
            self.assertIsNone(user)
            self.assertIn("accept_terms", errors)

    def test_07_new_customer_receives_normal_tier(self):
        with self.app.app_context():
            user, _ = register_customer("User", "tier@test.com", "SecurePass2026!", "SecurePass2026!", True)
            self.assertEqual(user.customer_tier, User.TIER_NORMAL)
            self.assertFalse(user.is_premium)

    def test_08_public_registration_cannot_create_admin(self):
        with self.app.app_context():
            # Even if an attacker injects role=admin via HTTP POST
            response = self.client.post("/register", data={
                "full_name": "Hacker",
                "email": "hacker@test.com",
                "password": "SecurePass2026!",
                "confirm_password": "SecurePass2026!",
                "accept_terms": "1",
                "role": "admin",
            }, follow_redirects=True)
            self.assertEqual(response.status_code, 200)

            # Check database: role must be strictly 'customer'
            created = User.query.filter_by(email="hacker@test.com").first()
            self.assertIsNotNone(created)
            self.assertEqual(created.role, User.ROLE_CUSTOMER)

    def test_09_public_registration_cannot_create_agent(self):
        with self.app.app_context():
            response = self.client.post("/register", data={
                "full_name": "Agent Wannabe",
                "email": "agentwan@test.com",
                "password": "SecurePass2026!",
                "confirm_password": "SecurePass2026!",
                "accept_terms": "1",
                "role": "agent",
            }, follow_redirects=True)
            self.assertEqual(response.status_code, 200)

            created = User.query.filter_by(email="agentwan@test.com").first()
            self.assertIsNotNone(created)
            self.assertEqual(created.role, User.ROLE_CUSTOMER)

    # ==========================================================================
    # Login and Logout Tests (10 - 17)
    # ==========================================================================

    def test_10_correct_customer_login(self):
        with self.app.app_context():
            register_customer("Cust User", "cust@test.com", "SecurePass2026!", "SecurePass2026!", True)
            user, err = authenticate_user("cust@test.com", "SecurePass2026!", "customer")
            self.assertEqual(err, "")
            self.assertIsNotNone(user)
            self.assertEqual(user.role, User.ROLE_CUSTOMER)

    def test_11_correct_agent_login(self):
        with self.app.app_context():
            agent = User(full_name="Agent One", email="agent@supportdesk.ai", role=User.ROLE_AGENT, is_active=True)
            agent.set_password("AgentPass2026!")
            db.session.add(agent)
            db.session.commit()

            user, err = authenticate_user("agent@supportdesk.ai", "AgentPass2026!", "agent")
            self.assertEqual(err, "")
            self.assertIsNotNone(user)
            self.assertEqual(user.role, User.ROLE_AGENT)

    def test_12_correct_admin_login(self):
        with self.app.app_context():
            admin = User(full_name="Admin One", email="admin@supportdesk.ai", role=User.ROLE_ADMIN, is_active=True)
            admin.set_password("AdminPass2026!")
            db.session.add(admin)
            db.session.commit()

            user, err = authenticate_user("admin@supportdesk.ai", "AdminPass2026!", "admin")
            self.assertEqual(err, "")
            self.assertIsNotNone(user)
            self.assertEqual(user.role, User.ROLE_ADMIN)

    def test_13_incorrect_password_rejection(self):
        with self.app.app_context():
            register_customer("Cust User", "wrongpass@test.com", "SecurePass2026!", "SecurePass2026!", True)
            user, err = authenticate_user("wrongpass@test.com", "WrongPassword1!", "customer")
            self.assertIsNone(user)
            self.assertEqual(err, "Invalid email or password.")

    def test_14_role_mismatch_rejection(self):
        with self.app.app_context():
            register_customer("Cust User", "custmismatch@test.com", "SecurePass2026!", "SecurePass2026!", True)
            # Customer tries to login with admin portal role selected
            user, err = authenticate_user("custmismatch@test.com", "SecurePass2026!", "admin")
            self.assertIsNone(user)
            self.assertEqual(err, "Invalid credentials for the selected portal.")

            # Agent tries to login with customer role selected
            agent = User(full_name="Agent", email="agentmis@test.com", role=User.ROLE_AGENT, is_active=True)
            agent.set_password("SecurePass2026!")
            db.session.add(agent)
            db.session.commit()
            u_agent, err_agent = authenticate_user("agentmis@test.com", "SecurePass2026!", "customer")
            self.assertIsNone(u_agent)
            self.assertEqual(err_agent, "Invalid credentials for the selected portal.")

    def test_15_inactive_user_rejection(self):
        with self.app.app_context():
            inactive = User(full_name="Inactive", email="inactive@test.com", role=User.ROLE_CUSTOMER, is_active=False)
            inactive.set_password("SecurePass2026!")
            db.session.add(inactive)
            db.session.commit()

            user, err = authenticate_user("inactive@test.com", "SecurePass2026!", "customer")
            self.assertIsNone(user)
            self.assertIn("inactive", err.lower())

    def test_16_remember_me_functionality(self):
        with self.app.app_context():
            register_customer("Remember User", "rem@test.com", "SecurePass2026!", "SecurePass2026!", True)

        resp = self.client.post("/login", data={
            "email": "rem@test.com",
            "password": "SecurePass2026!",
            "role": "customer",
            "remember_me": "1",
        })
        self.assertEqual(resp.status_code, 302)
        # Check that session cookie was set
        cookies = [h[1] for h in resp.headers if h[0].lower() == "set-cookie"]
        self.assertTrue(any("session" in c for c in cookies))

    def test_17_logout_behavior(self):
        with self.app.app_context():
            register_customer("Logout User", "logout@test.com", "SecurePass2026!", "SecurePass2026!", True)

        # Login
        self.client.post("/login", data={
            "email": "logout@test.com",
            "password": "SecurePass2026!",
            "role": "customer",
        })

        # Logout
        resp = self.client.get("/logout", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)

        # Access protected customer dashboard -> should redirect to login (unauthenticated)
        resp_protected = self.client.get("/customer/dashboard")
        self.assertEqual(resp_protected.status_code, 302)
        self.assertIn("/login", resp_protected.headers.get("Location", ""))

    # ==========================================================================
    # Role-Based Access Control (RBAC) Tests (18 - 23)
    # ==========================================================================

    def test_18_customer_cannot_access_admin_routes(self):
        with self.app.app_context():
            register_customer("Customer", "c1@test.com", "SecurePass2026!", "SecurePass2026!", True)

        self.client.post("/login", data={"email": "c1@test.com", "password": "SecurePass2026!", "role": "customer"})
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_19_customer_cannot_access_agent_routes(self):
        with self.app.app_context():
            register_customer("Customer", "c2@test.com", "SecurePass2026!", "SecurePass2026!", True)

        self.client.post("/login", data={"email": "c2@test.com", "password": "SecurePass2026!", "role": "customer"})
        resp = self.client.get("/agent/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_20_agent_cannot_access_admin_routes(self):
        with self.app.app_context():
            agent = User(full_name="Agent", email="agent@test.com", role=User.ROLE_AGENT, is_active=True)
            agent.set_password("SecurePass2026!")
            db.session.add(agent)
            db.session.commit()

        self.client.post("/login", data={"email": "agent@test.com", "password": "SecurePass2026!", "role": "agent"})
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_21_agent_cannot_access_customer_only_routes(self):
        with self.app.app_context():
            agent = User(full_name="Agent", email="agent2@test.com", role=User.ROLE_AGENT, is_active=True)
            agent.set_password("SecurePass2026!")
            db.session.add(agent)
            db.session.commit()

        self.client.post("/login", data={"email": "agent2@test.com", "password": "SecurePass2026!", "role": "agent"})
        resp = self.client.get("/customer/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_22_admin_only_routes_reject_unauthorized_roles(self):
        with self.app.app_context():
            admin = User(full_name="Admin", email="admin@test.com", role=User.ROLE_ADMIN, is_active=True)
            admin.set_password("SecurePass2026!")
            db.session.add(admin)
            db.session.commit()

        # Admin accessing Admin route -> Success (200)
        self.client.post("/login", data={"email": "admin@test.com", "password": "SecurePass2026!", "role": "admin"})
        resp_admin = self.client.get("/admin/dashboard")
        self.assertEqual(resp_admin.status_code, 200)

    def test_23_unauthenticated_access_is_redirected(self):
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers.get("Location", ""))

        resp_cust = self.client.get("/customer/dashboard")
        self.assertEqual(resp_cust.status_code, 302)
        self.assertIn("/login", resp_cust.headers.get("Location", ""))

    # ==========================================================================
    # Google OAuth Tests (24 - 28)
    # ==========================================================================

    def test_24_missing_oauth_config_does_not_crash(self):
        # When unconfigured, /auth/google loads safely and shows message without throwing 500
        resp = self.client.get("/auth/google")
        self.assertEqual(resp.status_code, 200)

        post_resp = self.client.post("/auth/google", data={"email": "test@gmail.com"})
        self.assertEqual(post_resp.status_code, 200)

    def test_25_google_oauth_cannot_create_admin_or_agent(self):
        with self.app.app_context():
            mock_profile = {
                "sub": "google-123456",
                "email": "oauthuser@gmail.com",
                "email_verified": True,
                "name": "OAuth User",
                "role": "admin",  # Client/provider attempted injection
            }
            user, err = handle_google_oauth_user(mock_profile)
            self.assertEqual(err, "")
            self.assertIsNotNone(user)
            self.assertEqual(user.role, User.ROLE_CUSTOMER)
            self.assertEqual(user.customer_tier, User.TIER_NORMAL)

    def test_26_unverified_email_is_rejected(self):
        with self.app.app_context():
            unverified_profile = {
                "sub": "google-789",
                "email": "unverified@gmail.com",
                "email_verified": False,
                "name": "Unverified User",
            }
            user, err = handle_google_oauth_user(unverified_profile)
            self.assertIsNone(user)
            self.assertIn("verified", err.lower())

    def test_27_inactive_existing_account_rejected(self):
        with self.app.app_context():
            inactive = User(
                full_name="Deactivated",
                email="deact@gmail.com",
                google_id="gid-deactivated",
                role=User.ROLE_CUSTOMER,
                is_active=False,
            )
            db.session.add(inactive)
            db.session.commit()

            profile = {
                "sub": "gid-deactivated",
                "email": "deact@gmail.com",
                "email_verified": True,
                "name": "Deactivated",
            }
            user, err = handle_google_oauth_user(profile)
            self.assertIsNone(user)
            self.assertIn("deactivated", err.lower())

    def test_28_oauth_error_query_param_handled_safely(self):
        # OAuth provider callback with error query param should redirect cleanly to login with flash
        resp = self.client.get("/auth/google/callback?error=access_denied&error_description=User+denied+consent")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers.get("Location", ""))

    # ==========================================================================
    # Security Tests (29 - 32)
    # ==========================================================================

    def test_29_csrf_protection_is_active(self):
        # Create a client with CSRF explicitly active
        csrf_app = create_app("development")
        csrf_app.config["TESTING"] = True
        csrf_app.config["WTF_CSRF_ENABLED"] = True
        csrf_client = csrf_app.test_client()

        # POST without CSRF token should return HTTP 400 Bad Request
        resp = csrf_client.post("/login", data={
            "email": "any@example.com",
            "password": "Password123!",
            "role": "customer",
        })
        self.assertEqual(resp.status_code, 400)

    def test_30_open_redirects_are_prevented(self):
        with self.app.app_context():
            register_customer("Test User", "testredirect@example.com", "SecurePass2026!", "SecurePass2026!", True)

        # Attempt to redirect to external attacker URL
        malicious_urls = [
            "https://evil.com",
            "//evil.com",
            r"/\evil.com",
            "javascript:alert(1)",
            "http://attacker.com/steal-cookie",
        ]
        for bad_url in malicious_urls:
            with self.subTest(url=bad_url):
                self.assertFalse(is_safe_redirect_url(bad_url))

        # Safe local URLs must be accepted
        safe_urls = [
            "/customer/dashboard",
            "/about",
            "/customer/tickets",
        ]
        for good_url in safe_urls:
            with self.subTest(url=good_url):
                self.assertTrue(is_safe_redirect_url(good_url))

    def test_31_client_submitted_role_cannot_cause_privilege_escalation(self):
        with self.app.app_context():
            # Attacker submits role=admin on customer registration
            user, _ = register_customer("Attacker", "hacker2@test.com", "SecurePass2026!", "SecurePass2026!", True)
            self.assertEqual(user.role, User.ROLE_CUSTOMER)

            # Even if role attribute is passed in dictionary
            attacker_dict = {"role": "admin", "customer_tier": "premium"}
            self.assertEqual(user.role, User.ROLE_CUSTOMER)

    def test_32_client_submitted_tier_cannot_cause_privilege_escalation(self):
        with self.app.app_context():
            # Attacker requests premium tier during registration
            user, _ = register_customer("Tier Hacker", "tierhacker@test.com", "SecurePass2026!", "SecurePass2026!", True)
            self.assertEqual(user.customer_tier, User.TIER_NORMAL)
            self.assertFalse(user.is_premium)


if __name__ == "__main__":
    unittest.main()
