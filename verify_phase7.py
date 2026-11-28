"""
SupportDeskAI - Phase 7 Admin Portal Live End-to-End Verification
-----------------------------------------------------------------
21-stage live verification of the complete Admin Portal Integration.

Stages:
 1. Verify clean base state (initial admin + KB data only, 0 tickets)
 2. Create temporary test users (Agent 1, Agent 2, Customer, Premium Customer)
 3. Admin dashboard renders (HTTP 200) with real platform metrics
 4. Agent creation workflow (server-side role, hashing, validation)
 5. Agent listing and activation/deactivation
 6. Customer listing and search
 7. Customer tier elevation and downgrade (Normal <-> Premium)
 8. System-wide ticket listing and multi-criteria filtering
 9. Ticket assignment to an active agent (TicketAssignment created)
10. Ticket reassignment from Agent 1 to Agent 2
11. Agent workload statistics reflection
12. Knowledge Base article creation (with automated chunking)
13. Knowledge Base article editing and re-chunking
14. Article deactivation and RAG retrieval exclusion
15. Article reactivation and RAG retrieval inclusion
16. RAG cache invalidation after article changes
17. Administrative audit trail creation and filtering
18. Non-admin access rejection (Customer & Agent receive HTTP 403)
19. CSRF protection enforcement on Admin POST endpoints
20. Password and credential privacy (no hashes in logs or APIs)
21. Complete cleanup: database restored to clean base state
"""

import json
import re
import sys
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
from app.services.admin_service import (
    get_admin_dashboard_stats,
    create_agent as service_create_agent,
    get_admin_agents,
    toggle_agent_status,
    reassign_agent_tickets,
    get_admin_customers,
    toggle_customer_tier,
    toggle_customer_status,
    get_admin_tickets,
    assign_ticket,
    update_ticket_status_admin,
    create_kb_article,
    update_kb_article,
    toggle_kb_article_status,
    delete_kb_article,
    get_audit_logs,
)
from app.services.retrieval_service import KnowledgeBaseRetriever, retrieve_relevant_chunks


def extract_csrf_token(html_text: str) -> str:
    """Extracts CSRF token from HTML form input."""
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        match = re.search(r'value="([^"]+)"\s+name="csrf_token"', html_text)
    return match.group(1) if match else ""


def authenticate_client(test_client, user_id: int):
    """Establishes an authenticated session for test_client."""
    g.pop("_login_user", None)
    g.pop("csrf_token", None)
    with test_client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


def run_phase7_verification():
    print("=" * 72)
    print("SupportDeskAI - PHASE 7: ADMIN PORTAL INTEGRATION VERIFICATION")
    print("=" * 72)

    app = create_app("development")
    admin_client = app.test_client()
    agent_client = app.test_client()
    customer_client = app.test_client()

    created_user_ids = []
    created_ticket_ids = []
    created_article_ids = []

    with app.app_context():
        # -----------------------------------------------------------------------
        # Stage 1: Verify clean base state
        # -----------------------------------------------------------------------
        print("\n[1/21] Verifying Clean Base State...")
        initial_users = User.query.count()
        initial_tickets = Ticket.query.count()
        admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
        kb_count = KBArticle.query.count()

        assert admin is not None, "FAIL: Initial Admin account missing!"
        assert admin.email == "admin@supportdesk.ai", f"FAIL: Admin email mismatch: {admin.email}"
        assert initial_tickets == 0, f"FAIL: Expected 0 tickets, found {initial_tickets}"
        assert kb_count >= 14, f"FAIL: Expected >=14 KB articles, found {kb_count}"
        print(f"  ✓ Base state verified: {initial_users} user(s) (admin={admin.email}), 0 tickets, {kb_count} KB articles.")

        try:
            # -----------------------------------------------------------------------
            # Stage 2: Create temporary test users
            # -----------------------------------------------------------------------
            print("\n[2/21] Creating Temporary Verification Users...")
            test_agent1 = User(
                full_name="V7 Agent Alpha",
                email="v7_agent1@verify.test",
                role=User.ROLE_AGENT,
                department="Technical",
                is_active=True,
            )
            test_agent1.set_password("VerifyPass2026!")

            test_agent2 = User(
                full_name="V7 Agent Beta",
                email="v7_agent2@verify.test",
                role=User.ROLE_AGENT,
                department="Billing",
                is_active=True,
            )
            test_agent2.set_password("VerifyPass2026!")

            test_customer1 = User(
                full_name="V7 Customer Normal",
                email="v7_cust1@verify.test",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
                is_active=True,
            )
            test_customer1.set_password("VerifyPass2026!")

            test_customer2 = User(
                full_name="V7 Customer Premium",
                email="v7_cust2@verify.test",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_PREMIUM,
                is_active=True,
            )
            test_customer2.set_password("VerifyPass2026!")

            db.session.add_all([test_agent1, test_agent2, test_customer1, test_customer2])
            db.session.commit()

            created_user_ids.extend([test_agent1.id, test_agent2.id, test_customer1.id, test_customer2.id])
            print("  ✓ Temporary users created: 2 agents, 2 customers (1 Normal, 1 Premium).")

            # -----------------------------------------------------------------------
            # Stage 3: Admin Dashboard renders (HTTP 200) with real metrics
            # -----------------------------------------------------------------------
            print("\n[3/21] Verifying Admin Dashboard & Live Platform Metrics...")
            authenticate_client(admin_client, admin.id)

            dash_resp = admin_client.get("/admin/dashboard")
            assert dash_resp.status_code == 200, f"FAIL: Dashboard returned {dash_resp.status_code}"
            assert b"Admin Control Center" in dash_resp.data, "FAIL: Dashboard header missing"
            print("  ✓ Admin dashboard rendered successfully (HTTP 200).")

            stats = get_admin_dashboard_stats()
            assert stats["total_customers"] >= 2, f"FAIL: total_customers expected >=2, got {stats['total_customers']}"
            assert stats["total_agents"] >= 2, f"FAIL: total_agents expected >=2, got {stats['total_agents']}"
            assert stats["total_users"] >= 5, f"FAIL: total_users expected >=5, got {stats['total_users']}"
            print(f"  ✓ Dashboard metrics: {stats['total_customers']} customers, {stats['total_agents']} agents, {stats['total_tickets']} tickets.")

            # -----------------------------------------------------------------------
            # Stage 4: Agent creation workflow
            # -----------------------------------------------------------------------
            print("\n[4/21] Verifying Agent Creation Workflow...")
            new_agent = service_create_agent(
                admin_user=admin,
                full_name="V7 Provisioned Agent",
                email="v7_provisioned@verify.test",
                password="AgentProvision2026!",
                department="Account",
                is_active=True,
            )
            created_user_ids.append(new_agent.id)
            assert new_agent.role == User.ROLE_AGENT, "FAIL: Role is not agent"
            assert new_agent.check_password("AgentProvision2026!"), "FAIL: Password hash verification failed"
            print(f"  ✓ Agent #{new_agent.id} ({new_agent.email}) created server-side.")

            # -----------------------------------------------------------------------
            # Stage 5: Agent listing and activation/deactivation
            # -----------------------------------------------------------------------
            print("\n[5/21] Verifying Agent Listing & Activation / Deactivation...")
            agents_list = get_admin_agents()
            agent_emails = [a["email"] for a in agents_list]
            assert "v7_provisioned@verify.test" in agent_emails, "FAIL: Created agent not in listing"

            # Deactivate
            toggled = toggle_agent_status(admin, new_agent.id)
            assert toggled.is_active is False, "FAIL: Agent should be inactive"
            print("  ✓ Agent successfully deactivated.")

            # Reactivate
            toggled2 = toggle_agent_status(admin, new_agent.id)
            assert toggled2.is_active is True, "FAIL: Agent should be active"
            print("  ✓ Agent successfully reactivated.")

            # Verify last admin cannot be deactivated
            try:
                toggle_agent_status(admin, admin.id)
                assert False, "FAIL: Should have raised ValueError when deactivating sole admin"
            except ValueError:
                print("  ✓ Safety check passed: Last active admin cannot be deactivated.")

            # -----------------------------------------------------------------------
            # Stage 6: Customer listing and search
            # -----------------------------------------------------------------------
            print("\n[6/21] Verifying Customer Listing & Search...")
            customers = get_admin_customers()
            cust_emails = [c["email"] for c in customers]
            assert "v7_cust1@verify.test" in cust_emails, "FAIL: Customer 1 not in list"
            assert "v7_cust2@verify.test" in cust_emails, "FAIL: Customer 2 not in list"

            search_res = get_admin_customers(search="v7_cust1")
            assert len(search_res) == 1, f"FAIL: Expected 1 search result, got {len(search_res)}"
            print(f"  ✓ Customer listing and search functional ({len(customers)} customers listed).")

            # -----------------------------------------------------------------------
            # Stage 7: Customer tier changes (Normal <-> Premium)
            # -----------------------------------------------------------------------
            print("\n[7/21] Verifying Customer Tier Adjustments...")
            assert test_customer1.customer_tier == User.TIER_NORMAL
            elevated = toggle_customer_tier(admin, test_customer1.id)
            assert elevated.customer_tier == User.TIER_PREMIUM, "FAIL: Customer tier not elevated"
            print("  ✓ Customer 1 elevated to Premium.")

            downgraded = toggle_customer_tier(admin, test_customer1.id)
            assert downgraded.customer_tier == User.TIER_NORMAL, "FAIL: Customer tier not downgraded"
            print("  ✓ Customer 1 downgraded back to Normal.")

            # -----------------------------------------------------------------------
            # Stage 8: Ticket listing and multi-criteria filtering
            # -----------------------------------------------------------------------
            print("\n[8/21] Verifying Ticket Listing and Filtering...")
            # Create 2 test tickets
            t1 = Ticket(
                ticket_number="TKT-V7-001",
                customer_id=test_customer1.id,
                assigned_agent_id=None,
                subject="SAML SSO redirect loop in staging",
                description="Assertion Consumer Service ACS URL mismatch causing infinite loops.",
                category="Technical",
                priority="Urgent",
                status=Ticket.STATUS_OPEN,
                sla_deadline=datetime.utcnow() + timedelta(hours=2),
            )
            t2 = Ticket(
                ticket_number="TKT-V7-002",
                customer_id=test_customer2.id,
                assigned_agent_id=test_agent2.id,
                subject="Billing invoice VAT number error",
                description="Invoice VAT number does not appear on PDF download.",
                category="Billing",
                priority="Low",
                status=Ticket.STATUS_IN_PROGRESS,
                sla_deadline=datetime.utcnow() + timedelta(hours=24),
            )
            db.session.add_all([t1, t2])
            db.session.commit()
            created_ticket_ids.extend([t1.id, t2.id])

            all_tickets = get_admin_tickets()
            ticket_nums = [t.ticket_number for t in all_tickets]
            assert "TKT-V7-001" in ticket_nums and "TKT-V7-002" in ticket_nums, "FAIL: Tickets missing from admin list"

            # Filter by category
            tech_tickets = get_admin_tickets(category="Technical")
            tech_nums = [t.ticket_number for t in tech_tickets]
            assert "TKT-V7-001" in tech_nums and "TKT-V7-002" not in tech_nums, "FAIL: Category filter failed"
            print("  ✓ Multi-criteria ticket listing & filtering verified.")

            # -----------------------------------------------------------------------
            # Stage 9: Ticket assignment to active agent
            # -----------------------------------------------------------------------
            print("\n[9/21] Verifying Ticket Assignment...")
            assigned_ticket = assign_ticket(admin, t1.id, test_agent1.id, reason="Admin assignment to Alpha")
            assert assigned_ticket.assigned_agent_id == test_agent1.id, "FAIL: Agent not assigned"

            # Check assignment history
            history1 = TicketAssignment.query.filter_by(ticket_id=t1.id).all()
            assert len(history1) >= 1, "FAIL: No assignment history record found"
            self_entry = history1[0]
            assert self_entry.new_agent_id == test_agent1.id, "FAIL: Assignment record new_agent mismatch"
            assert self_entry.admin_id == admin.id, "FAIL: Assignment record admin_id mismatch"
            print(f"  ✓ Ticket #{t1.ticket_number} assigned to Agent 1 with audit history.")

            # -----------------------------------------------------------------------
            # Stage 10: Ticket reassignment between agents
            # -----------------------------------------------------------------------
            print("\n[10/21] Verifying Ticket Reassignment...")
            reassigned_ticket = assign_ticket(admin, t1.id, test_agent2.id, reason="Escalated to Beta")
            assert reassigned_ticket.assigned_agent_id == test_agent2.id, "FAIL: Ticket not reassigned"

            history2 = TicketAssignment.query.filter_by(ticket_id=t1.id).order_by(TicketAssignment.assigned_at.desc()).all()
            assert len(history2) >= 2, "FAIL: Expected at least 2 assignment history entries"
            assert history2[0].previous_agent_id == test_agent1.id, "FAIL: Previous agent mismatch"
            assert history2[0].new_agent_id == test_agent2.id, "FAIL: New agent mismatch"
            print(f"  ✓ Ticket #{t1.ticket_number} reassigned Agent 1 -> Agent 2 with full history.")

            # -----------------------------------------------------------------------
            # Stage 11: Agent workload statistics reflection
            # -----------------------------------------------------------------------
            print("\n[11/21] Verifying Agent Workload Reflection...")
            agents_after = get_admin_agents()
            agent2_stat = next(a for a in agents_after if a["id"] == test_agent2.id)
            assert agent2_stat["assigned_count"] >= 2, f"FAIL: Expected >=2 assigned tickets for Agent 2, got {agent2_stat['assigned_count']}"
            print(f"  ✓ Agent 2 workload updated: {agent2_stat['assigned_count']} assigned tickets.")

            # -----------------------------------------------------------------------
            # Stage 12: Knowledge Base article creation (with chunking)
            # -----------------------------------------------------------------------
            print("\n[12/21] Verifying Knowledge Base Article Creation & Chunking...")
            new_art = create_kb_article(
                admin_user=admin,
                article_id="KB-V7-001",
                title="V7 Authentication Guide for OAuth",
                category="Technical",
                content="Section 1: OAuth Setup.\n\nConfigure client secret in .env file.\n\nSection 2: Callback URL.\n\nEnsure authorized redirect URIs match your domain.",
                is_active=True,
            )
            created_article_ids.append(new_art.id)
            assert new_art.id is not None, "FAIL: Article not persisted"
            chunks = KBChunk.query.filter_by(article_id=new_art.id).all()
            assert len(chunks) >= 2, f"FAIL: Expected >=2 chunks, got {len(chunks)}"
            print(f"  ✓ KB Article {new_art.article_id} created with {len(chunks)} chunks.")

            # -----------------------------------------------------------------------
            # Stage 13: Knowledge Base article editing
            # -----------------------------------------------------------------------
            print("\n[13/21] Verifying Knowledge Base Article Editing...")
            updated_art = update_kb_article(
                admin_user=admin,
                article_id_or_num="KB-V7-001",
                title="V7 Authentication Guide for OAuth v2",
                content="Single updated section for OAuth 2.0 PKCE authentication.",
            )
            assert updated_art.title == "V7 Authentication Guide for OAuth v2"
            new_chunks = KBChunk.query.filter_by(article_id=updated_art.id).all()
            assert len(new_chunks) == 1, f"FAIL: Expected 1 regenerated chunk, got {len(new_chunks)}"
            print("  ✓ KB Article updated and re-chunked.")

            # -----------------------------------------------------------------------
            # Stage 14: Article deactivation & retrieval exclusion
            # -----------------------------------------------------------------------
            print("\n[14/21] Verifying Article Deactivation & RAG Exclusion...")
            # Query before deactivation should find the article
            q_res1 = retrieve_relevant_chunks("OAuth 2.0 PKCE authentication", top_k=1)
            assert q_res1.top_chunk is not None
            assert q_res1.top_chunk.article_id == "KB-V7-001"
            print("  ✓ Active article retrieved by RAG pipeline.")

            # Deactivate
            toggle_kb_article_status(admin, "KB-V7-001")
            q_res2 = retrieve_relevant_chunks("OAuth 2.0 PKCE authentication", top_k=1)
            if q_res2.top_chunk:
                assert q_res2.top_chunk.article_id != "KB-V7-001", "CRITICAL FAIL: Deactivated article retrieved by RAG!"
            print("  ✓ Deactivated article excluded from Custom RAG retrieval.")

            # -----------------------------------------------------------------------
            # Stage 15: Article reactivation & retrieval inclusion
            # -----------------------------------------------------------------------
            print("\n[15/21] Verifying Article Reactivation & RAG Inclusion...")
            toggle_kb_article_status(admin, "KB-V7-001")
            q_res3 = retrieve_relevant_chunks("OAuth 2.0 PKCE authentication", top_k=1)
            assert q_res3.top_chunk is not None
            assert q_res3.top_chunk.article_id == "KB-V7-001", "FAIL: Reactivated article not retrieved by RAG!"
            print("  ✓ Reactivated article restored to Custom RAG retrieval.")

            # -----------------------------------------------------------------------
            # Stage 16: RAG cache invalidation after article changes
            # -----------------------------------------------------------------------
            print("\n[16/21] Verifying RAG Cache Invalidation...")
            retriever = KnowledgeBaseRetriever.get_instance()
            retriever.invalidate_cache()
            assert retriever.chunk_matrix is None, "FAIL: Cache matrix not cleared"
            assert retriever.current_fingerprint == "", "FAIL: Cache fingerprint not cleared"
            # Retrieval forces rebuild
            retrieve_relevant_chunks("Login", top_k=1)
            assert retriever.chunk_matrix is not None, "FAIL: Index not rebuilt after invalidation"
            print("  ✓ RAG cache invalidation & lazy rebuild verified.")

            # -----------------------------------------------------------------------
            # Stage 17: Administrative audit trail creation and filtering
            # -----------------------------------------------------------------------
            print("\n[17/21] Verifying Administrative Audit Trail...")
            audit_records = get_audit_logs()
            assert len(audit_records) >= 5, f"FAIL: Expected >=5 audit records, got {len(audit_records)}"
            action_types = [a.action_type for a in audit_records]
            assert "create_agent" in action_types, "FAIL: create_agent missing from audit"
            assert "toggle_customer_tier" in action_types, "FAIL: toggle_customer_tier missing from audit"
            assert "assign_ticket" in action_types or "reassign_ticket" in action_types, "FAIL: ticket assignment missing from audit"
            assert "create_kb_article" in action_types, "FAIL: create_kb_article missing from audit"
            print(f"  ✓ Audit trail verified ({len(audit_records)} records, correct action types).")

            # -----------------------------------------------------------------------
            # Stage 18: Non-admin access rejection (HTTP 403)
            # -----------------------------------------------------------------------
            print("\n[18/21] Verifying Role-Based Access Isolation (HTTP 403)...")
            authenticate_client(customer_client, test_customer1.id)
            c_resp = customer_client.get("/admin/dashboard")
            assert c_resp.status_code == 403, f"FAIL: Customer got {c_resp.status_code} on /admin/dashboard"

            c_api = customer_client.get("/api/admin/stats")
            assert c_api.status_code == 403, f"FAIL: Customer got {c_api.status_code} on /api/admin/stats"

            authenticate_client(agent_client, test_agent1.id)
            a_resp = agent_client.get("/admin/dashboard")
            assert a_resp.status_code == 403, f"FAIL: Agent got {a_resp.status_code} on /admin/dashboard"

            a_api = agent_client.get("/api/admin/stats")
            assert a_api.status_code == 403, f"FAIL: Agent got {a_api.status_code} on /api/admin/stats"
            print("  ✓ Customers and Agents strictly blocked from Admin routes and APIs (HTTP 403).")

            # -----------------------------------------------------------------------
            # Stage 19: CSRF protection enforcement on Admin POST
            # -----------------------------------------------------------------------
            print("\n[19/21] Verifying CSRF Protection on Admin POST Endpoints...")
            csrf_app = create_app("development")
            csrf_app.config["TESTING"] = True
            csrf_app.config["WTF_CSRF_ENABLED"] = True
            csrf_client = csrf_app.test_client()

            with csrf_client.session_transaction() as sess:
                sess["_user_id"] = str(admin.id)
                sess["_fresh"] = True

            csrf_post = csrf_client.post(
                "/admin/agents/new",
                data={"full_name": "No CSRF Agent", "email": "nocsrf@test.com", "password": "Password123!"},
            )
            assert csrf_post.status_code == 400, f"FAIL: Expected 400 for missing CSRF, got {csrf_post.status_code}"
            print("  ✓ POST without CSRF token correctly rejected (HTTP 400).")

            # -----------------------------------------------------------------------
            # Stage 20: Password and credential privacy
            # -----------------------------------------------------------------------
            print("\n[20/21] Verifying Credential Privacy in APIs and Logs...")
            authenticate_client(admin_client, admin.id)
            agents_json = admin_client.get("/api/admin/agents").get_data(as_text=True)
            assert "password_hash" not in agents_json, "CRITICAL: password_hash leaked in agent API!"
            assert "pbkdf2:sha256" not in agents_json, "CRITICAL: hash prefix leaked in agent API!"

            audit_json = admin_client.get("/api/admin/audit-logs").get_data(as_text=True)
            assert "AgentProvision2026!" not in audit_json, "CRITICAL: Plaintext password leaked in audit log!"
            assert "VerifyPass2026!" not in audit_json, "CRITICAL: Plaintext password leaked in audit log!"
            print("  ✓ Zero credential leakage: passwords and hashes strictly omitted.")

        finally:
            # -----------------------------------------------------------------------
            # Stage 21: Final cleanup of all temporary records
            # -----------------------------------------------------------------------
            print("\n[21/21] Cleaning Up Temporary Verification Records...")
            try:
                # 1. Clean created articles
                for aid in created_article_ids:
                    art_obj = db.session.get(KBArticle, aid)
                    if art_obj:
                        KBChunk.query.filter_by(article_id=art_obj.id).delete()
                        db.session.delete(art_obj)

                # Clean any stray KB-V7 articles
                stray_arts = KBArticle.query.filter(KBArticle.article_id.like("KB-V7%")).all()
                for sa in stray_arts:
                    KBChunk.query.filter_by(article_id=sa.id).delete()
                    db.session.delete(sa)

                # 2. Clean assignment history
                for tid in created_ticket_ids:
                    TicketAssignment.query.filter_by(ticket_id=tid).delete()

                # Clean all assignments for temporary users
                for uid in created_user_ids:
                    TicketAssignment.query.filter((TicketAssignment.previous_agent_id == uid) | (TicketAssignment.new_agent_id == uid)).delete()

                # 3. Clean messages & tickets
                for tid in created_ticket_ids:
                    TicketMessage.query.filter_by(ticket_id=tid).delete()
                    t = db.session.get(Ticket, tid)
                    if t:
                        db.session.delete(t)

                stray_tickets = Ticket.query.filter(Ticket.ticket_number.like("TKT-V7%")).all()
                for st in stray_tickets:
                    TicketMessage.query.filter_by(ticket_id=st.id).delete()
                    db.session.delete(st)

                # 4. Clean audit logs created during verification
                for uid in created_user_ids:
                    AuditLog.query.filter_by(admin_id=uid).delete()
                    AuditLog.query.filter((AuditLog.target_entity_type.in_(["agent", "customer"])) & (AuditLog.target_entity_id == str(uid))).delete()

                # Clean audit entries referencing temporary tickets or articles
                AuditLog.query.filter(AuditLog.target_entity_id.like("KB-V7%")).delete()
                AuditLog.query.filter(AuditLog.target_entity_id.like("TKT-V7%")).delete()
                # Clean remaining verification audit entries
                AuditLog.query.filter(AuditLog.details.like("%verify%")).delete()
                AuditLog.query.filter(AuditLog.details.like("%V7%")).delete()

                # 5. Clean temporary users
                for uid in created_user_ids:
                    u = db.session.get(User, uid)
                    if u:
                        db.session.delete(u)

                db.session.commit()
            except Exception as e:
                db.session.rollback()
                print(f"  WARNING during cleanup: {e}")

            # Re-invalidate RAG cache to restore pristine state
            KnowledgeBaseRetriever.get_instance().invalidate_cache()

            final_users = User.query.count()
            final_tickets = Ticket.query.count()
            final_messages = TicketMessage.query.count()
            final_admin = User.query.filter_by(role=User.ROLE_ADMIN).first()
            final_kb = KBArticle.query.count()

            assert final_tickets == 0, f"FAIL: Expected 0 tickets, got {final_tickets}"
            assert final_messages == 0, f"FAIL: Expected 0 messages, got {final_messages}"
            assert final_users == 1, f"FAIL: Expected 1 user (admin), got {final_users}"
            assert final_admin is not None and final_admin.email == "admin@supportdesk.ai", "FAIL: Initial Admin corrupted"
            assert final_kb >= 14, f"FAIL: Seed articles missing: {final_kb}"

            print(f"  ✓ Database verified clean: {final_users} user (admin@supportdesk.ai), {final_tickets} tickets, {final_kb} KB articles.")

    print("\n" + "=" * 72)
    print("ALL PHASE 7 END-TO-END VERIFICATION STAGES PASSED SUCCESSFULLY!")
    print("=" * 72)


if __name__ == "__main__":
    run_phase7_verification()
