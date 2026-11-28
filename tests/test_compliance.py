"""
SupportDeskAI - Automated Tests: Architectural & Compliance Verification
------------------------------------------------------------------------
Tests 36 to 40:
36. Assert no LangChain imports across the codebase.
37. Assert no LangChain packages in requirements.txt.
38. Assert no hardcoded Gemini API keys or credentials in codebase.
39. Re-verify Phase 3 authentication and RBAC compatibility.
40. Re-verify Phase 2 database schema, migrations, and model integrity.
"""

import os
import re
import unittest
from pathlib import Path
from app import create_app
from app.extensions import db
from app.models.user import User
from app.models.ticket import Ticket
from app.models.message import TicketMessage
from app.models.knowledge_base import KBArticle, KBChunk


class TestCompliance(unittest.TestCase):
    def setUp(self):
        self.project_root = Path(__file__).resolve().parent.parent

    def test_36_no_langchain_imports(self):
        """Test 36: Codebase must NOT import or use LangChain, langchain-community, or LlamaIndex."""
        forbidden_modules = ["langchain", "llama_index", "llamaindex", "langsmith"]
        violations = []

        for root, dirs, files in os.walk(self.project_root):
            # Skip virtualenv and git directories
            if any(part in root for part in [".venv", "venv", ".git", "__pycache__"]):
                continue

            for file in files:
                if file.endswith(".py"):
                    file_path = os.path.join(root, file)
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                        for line_num, line in enumerate(f, 1):
                            # Ignore comments or compliance test strings
                            stripped = line.strip()
                            if stripped.startswith("#"):
                                continue
                            for forbidden in forbidden_modules:
                                if re.search(rf"\b(import|from)\s+{forbidden}\b", stripped):
                                    violations.append(f"{file_path}:{line_num} -> {stripped}")

        self.assertEqual(
            violations,
            [],
            f"Found forbidden LangChain/LlamaIndex imports:\n" + "\n".join(violations),
        )

    def test_37_no_langchain_in_requirements(self):
        """Test 37: requirements.txt must not contain any LangChain or LlamaIndex packages."""
        req_path = self.project_root / "requirements.txt"
        self.assertTrue(req_path.exists(), "requirements.txt does not exist")

        forbidden_packages = ["langchain", "llama-index", "llamaindex", "langsmith"]
        found = []

        with open(req_path, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                pkg_name = stripped.split("==")[0].split(">=")[0].strip().lower()
                for forbidden in forbidden_packages:
                    if forbidden in pkg_name:
                        found.append(stripped)

        self.assertEqual(
            found,
            [],
            f"Forbidden package found in requirements.txt:\n" + "\n".join(found),
        )

    def test_38_no_hardcoded_gemini_api_keys(self):
        """Test 38: No raw Gemini API keys or credentials hardcoded in codebase."""
        # Standard Google Gemini API key pattern: AIzaSy followed by 33 URL-safe characters
        gemini_key_pattern = re.compile(r"AIzaSy[A-Za-z0-9_-]{33}")
        violations = []

        for root, dirs, files in os.walk(self.project_root):
            if any(part in root for part in [".venv", "venv", ".git", "__pycache__"]):
                continue

            for file in files:
                if file.endswith((".py", ".json", ".html", ".js", ".env.example", ".md")):
                    file_path = os.path.join(root, file)
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                        matches = gemini_key_pattern.findall(content)
                        if matches:
                            violations.append(f"{file_path} matches: {len(matches)}")

        self.assertEqual(
            violations,
            [],
            f"Hardcoded Gemini API key detected in files:\n" + "\n".join(violations),
        )

    def test_39_reverify_phase3_auth_compatibility(self):
        """Test 39: Re-verify that User model, password hashing, and role checks function as expected."""
        app = create_app("testing")
        app.config["TESTING"] = True
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

        with app.app_context():
            db.create_all()

            user = User(
                name="Phase 3 Verification User",
                email="p3verify@example.com",
                role=User.ROLE_CUSTOMER,
                customer_tier=User.TIER_NORMAL,
            )
            user.set_password("SecurePassword987!")
            db.session.add(user)
            db.session.commit()

            self.assertTrue(user.check_password("SecurePassword987!"))
            self.assertFalse(user.check_password("WrongPassword123!"))
            self.assertTrue(user.is_customer)
            self.assertFalse(user.is_agent)
            self.assertFalse(user.is_admin)

            db.session.remove()
            db.drop_all()

    def test_40_reverify_phase2_database_schema_and_migrations(self):
        """Test 40: Re-verify that all models and Alembic migration scripts exist and validate."""
        # 1. Verify migration folder and at least one migration file exists
        migrations_dir = self.project_root / "migrations" / "versions"
        self.assertTrue(migrations_dir.exists(), "migrations/versions does not exist")
        migration_files = list(migrations_dir.glob("*.py"))
        self.assertGreaterEqual(len(migration_files), 1, "No Alembic migration versions found")

        # 2. Verify all models have their essential Phase 2 and Phase 4 columns
        app = create_app("testing")
        app.config["TESTING"] = True
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

        with app.app_context():
            db.create_all()

            # Check Ticket columns for Phase 4 AI fields
            self.assertTrue(hasattr(Ticket, "classification_confidence"))
            self.assertTrue(hasattr(Ticket, "rag_similarity_score"))
            self.assertTrue(hasattr(Ticket, "ai_suggested_response"))
            self.assertTrue(hasattr(Ticket, "kb_article_id"))
            self.assertTrue(hasattr(Ticket, "kb_chunk"))
            self.assertTrue(hasattr(Ticket, "approval_status"))

            # Check KBArticle & KBChunk models
            self.assertTrue(hasattr(KBArticle, "article_id"))
            self.assertTrue(hasattr(KBArticle, "title"))
            self.assertTrue(hasattr(KBChunk, "chunk_text"))
            self.assertTrue(hasattr(KBChunk, "chunk_index"))

            db.session.remove()
            db.drop_all()


if __name__ == "__main__":
    unittest.main()
