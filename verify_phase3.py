"""
SupportDeskAI - Phase 3 End-to-End Live Integration Verification
----------------------------------------------------------------
Tests real Flask application instance with CSRF tokens, session cookies,
database persistence, and RBAC enforcement against development database.
"""

import re
import sys
from app import create_app
from app.config import Config
from app.extensions import db
from app.models.user import User
from app.models.knowledge_base import KBArticle, KBChunk


def extract_csrf_token(html_text: str) -> str:
    """Extracts CSRF token from HTML form input."""
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        match = re.search(r'value="([^"]+)"\s+name="csrf_token"', html_text)
    return match.group(1) if match else ""


def run_e2e_verification():
    print("=" * 68)
    print("SupportDeskAI - Phase 3 Live Integration Verification")
    print("=" * 68)

    app = create_app("development")
    client = app.test_client()

    with app.app_context():
        # 1. Verify Database Integrity & Zero-Demo Policy from Phase 2
        print("\n[1] Verifying Phase 2 Database Preservation:")
        admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
        if not admin or admin.email != Config.INITIAL_ADMIN_EMAIL:
            print("  ✗ Admin account missing or mismatch!")
            sys.exit(1)
        if not admin.check_password(Config.INITIAL_ADMIN_PASSWORD):
            print("  ✗ Admin password verification failed!")
            sys.exit(1)
        print(f"  ✓ Preserved Initial Admin:    {admin.email} (Active={admin.is_active})")

        kb_count = KBArticle.query.count()
        chunk_count = KBChunk.query.count()
        print(f"  ✓ Preserved KB Articles:      {kb_count} articles, {chunk_count} chunks")
        if kb_count < 14 or chunk_count < 28:
            print("  ✗ Knowledge-base data was corrupted or missing!")
            sys.exit(1)

        # 2. Test Public & Auth Pages
        print("\n[2] Verifying Auth Page HTTP Delivery & CSRF Token Generation:")
        resp_login = client.get("/login?role=customer")
        assert resp_login.status_code == 200, f"Login GET failed: {resp_login.status_code}"
        csrf_login = extract_csrf_token(resp_login.get_data(as_text=True))
        assert csrf_login, "CSRF token missing on login page!"
        print("  ✓ Login page loads (HTTP 200) with active CSRF token")

        resp_reg = client.get("/register")
        assert resp_reg.status_code == 200, f"Register GET failed: {resp_reg.status_code}"
        csrf_reg = extract_csrf_token(resp_reg.get_data(as_text=True))
        assert csrf_reg, "CSRF token missing on register page!"
        print("  ✓ Register page loads (HTTP 200) with active CSRF token")

        resp_oauth = client.get("/auth/google")
        assert resp_oauth.status_code == 200, f"Google OAuth page failed: {resp_oauth.status_code}"
        print("  ✓ Google OAuth endpoint handles unconfigured credentials gracefully (HTTP 200)")

        # 3. Test Admin Authentication & RBAC
        print("\n[3] Testing Admin Login & Route Protection:")
        login_resp = client.post("/login", data={
            "csrf_token": csrf_login,
            "email": Config.INITIAL_ADMIN_EMAIL,
            "password": Config.INITIAL_ADMIN_PASSWORD,
            "role": "admin",
        }, follow_redirects=False)
        assert login_resp.status_code == 302, f"Admin login failed: {login_resp.status_code}"
        assert "/admin/dashboard" in login_resp.headers.get("Location", ""), "Admin not redirected to admin dashboard!"
        print("  ✓ Admin authentication successful -> redirected to /admin/dashboard")

        # Access admin dashboard
        dash_resp = client.get("/admin/dashboard")
        assert dash_resp.status_code == 200, f"Admin dashboard returned {dash_resp.status_code}"
        print("  ✓ Admin accesses /admin/dashboard successfully (HTTP 200)")

        # Admin attempting to access customer-only route -> HTTP 403
        cust_route_resp = client.get("/customer/dashboard")
        assert cust_route_resp.status_code == 403, f"Admin was not restricted from customer portal: {cust_route_resp.status_code}"
        print("  ✓ Admin restricted from Customer-only route (HTTP 403 Forbidden)")

        # Logout
        client.get("/logout")
        print("  ✓ Admin logged out successfully")

        # 4. Test Customer Registration, Role Enforcement, and Portal Verification
        print("\n[4] Testing Customer Registration & Role Mismatch Protection:")
        test_email = "verified_cust_test@example.com"
        reg_resp = client.post("/register", data={
            "csrf_token": csrf_reg,
            "full_name": "Verification Customer",
            "email": test_email,
            "password": "CustomerSecurePass2026!",
            "confirm_password": "CustomerSecurePass2026!",
            "accept_terms": "1",
        }, follow_redirects=False)
        assert reg_resp.status_code == 302, f"Customer registration failed: {reg_resp.status_code}"
        print(f"  ✓ Customer registered -> redirected to login")

        # Fetch fresh CSRF token for customer login
        csrf_login_cust = extract_csrf_token(client.get("/login").get_data(as_text=True))

        # Attempt to login with role 'admin' -> MUST BE REJECTED
        mismatch_resp = client.post("/login", data={
            "csrf_token": csrf_login_cust,
            "email": test_email,
            "password": "CustomerSecurePass2026!",
            "role": "admin",
        }, follow_redirects=True)
        assert "Invalid credentials for the selected portal" in mismatch_resp.get_data(as_text=True), "Role mismatch was not rejected!"
        print("  ✓ Customer attempting login on Admin portal rejected with generic error")

        # Login with correct role 'customer'
        csrf_login_cust2 = extract_csrf_token(client.get("/login").get_data(as_text=True))
        good_login = client.post("/login", data={
            "csrf_token": csrf_login_cust2,
            "email": test_email,
            "password": "CustomerSecurePass2026!",
            "role": "customer",
        }, follow_redirects=False)
        assert good_login.status_code == 302, f"Customer login failed: {good_login.status_code}"
        assert "/customer/dashboard" in good_login.headers.get("Location", "")
        print("  ✓ Customer authenticated -> redirected to /customer/dashboard")

        # Customer accesses customer dashboard -> HTTP 200
        cust_dash = client.get("/customer/dashboard")
        assert cust_dash.status_code == 200, f"Customer dashboard returned {cust_dash.status_code}"
        print("  ✓ Customer accesses /customer/dashboard (HTTP 200)")

        # Customer attempting to access admin dashboard -> HTTP 403 Forbidden
        admin_blocked = client.get("/admin/dashboard")
        assert admin_blocked.status_code == 403, f"Customer was not blocked from admin dashboard: {admin_blocked.status_code}"
        print("  ✓ Customer blocked from Admin dashboard (HTTP 403 Forbidden)")

        # Customer attempting to access agent dashboard -> HTTP 403 Forbidden
        agent_blocked = client.get("/agent/dashboard")
        assert agent_blocked.status_code == 403, f"Customer was not blocked from agent dashboard: {agent_blocked.status_code}"
        print("  ✓ Customer blocked from Agent dashboard (HTTP 403 Forbidden)")

        # Logout
        client.get("/logout")

        # Clean up the verification customer from the database to preserve zero-demo policy!
        created_cust = User.query.filter_by(email=test_email).first()
        if created_cust:
            db.session.delete(created_cust)
            db.session.commit()
            print("  ✓ Verification customer removed to maintain strict zero-demo state")

        # Confirm database is back to exactly 1 Admin user
        assert User.query.count() == 1, "Database does not have exactly 1 user!"
        print("  ✓ Database user count verified: Exactly 1 (the initial Admin)")

        print("\n" + "=" * 68)
        print("ALL PHASE 3 LIVE INTEGRATION CHECKS PASSED WITH ZERO ERRORS!")
        print("=" * 68)


if __name__ == "__main__":
    run_e2e_verification()
