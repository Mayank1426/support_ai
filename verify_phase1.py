"""
Phase 1 Verification Script
---------------------------
Verifies all installed packages, imports, and configuration loading.
Does not start the server or modify database/frontend.
"""

import sys

def verify():
    print("=" * 60)
    print("SupportDeskAI - Phase 1 Verification")
    print("=" * 60)

    # 1. Test Package Imports
    packages = [
        ("flask", "Flask"),
        ("flask_sqlalchemy", "Flask-SQLAlchemy"),
        ("flask_migrate", "Flask-Migrate"),
        ("flask_login", "Flask-Login"),
        ("flask_wtf", "Flask-WTF"),
        ("authlib", "Authlib"),
        ("dotenv", "python-dotenv"),
        ("sklearn", "scikit-learn"),
        ("numpy", "numpy"),
        ("google.genai", "google-genai"),
    ]

    print("\n[1] Verifying Package Imports:")
    all_imports_passed = True
    for mod_name, label in packages:
        try:
            __import__(mod_name)
            print(f"  ✓ {label:20} -> IMPORT OK")
        except ImportError as e:
            print(f"  ✗ {label:20} -> FAILED ({e})")
            all_imports_passed = False

    if not all_imports_passed:
        print("\nERROR: One or more package imports failed.")
        sys.exit(1)

    # 2. Test Configuration Loading
    print("\n[2] Verifying Config Loading (app/config.py):")
    try:
        from app.config import Config, DevelopmentConfig

        print(f"  ✓ FLASK_APP:                  {Config.FLASK_APP}")
        print(f"  ✓ ENV:                        {Config.ENV}")
        print(f"  ✓ DEBUG:                      {Config.DEBUG}")
        print(f"  ✓ SQLALCHEMY_DATABASE_URI:    {Config.SQLALCHEMY_DATABASE_URI}")
        print(f"  ✓ SECRET_KEY configured:      {'YES (Securely Set/Generated)' if Config.SECRET_KEY else 'NO'}")
        print(f"  ✓ RAG_SIMILARITY_THRESHOLD:   {Config.RAG_SIMILARITY_THRESHOLD}")
        print(f"  ✓ CLASSIFIER_CONFIDENCE:      {Config.CLASSIFIER_CONFIDENCE_THRESHOLD}")
        print(f"  ✓ SLA_CRITICAL_MINUTES:       {Config.SLA_CRITICAL_MINUTES}")
        print(f"  ✓ SLA_WARNING_MINUTES:        {Config.SLA_WARNING_MINUTES}")
        print(f"  ✓ Initial Admin Email:        {Config.INITIAL_ADMIN_EMAIL}")
        print(f"  ✓ Initial Admin Password:     {'*' * len(Config.INITIAL_ADMIN_PASSWORD)}")
        print(f"  ✓ Google OAuth Configured:    {Config.is_google_oauth_configured()}")
        print(f"  ✓ Gemini API Configured:      {Config.is_gemini_configured()}")
    except Exception as e:
        print(f"  ✗ Configuration loading failed: {e}")
        sys.exit(1)

    print("\n" + "=" * 60)
    print("ALL PHASE 1 CHECKS PASSED SUCCESSFULLY!")
    print("=" * 60)

if __name__ == "__main__":
    verify()
