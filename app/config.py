"""
SupportDeskAI - Application Configuration
-----------------------------------------
Loads and validates environment variables from .env using python-dotenv.
Configures database mapping, session security, CSRF, threshold limits, and SLA rules.
Safely detects missing external API credentials without crashing the application.
"""

import os
import secrets
import logging
from pathlib import Path
from dotenv import load_dotenv

# Base Directory: root of the SupportDeskAI project
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env file in project root
ENV_FILE = BASE_DIR / ".env"
if ENV_FILE.exists():
    load_dotenv(dotenv_path=ENV_FILE)
else:
    load_dotenv()

logger = logging.getLogger(__name__)


def _parse_float(var_name: str, default: float, min_val: float = 0.0, max_val: float = 1.0) -> float:
    """Helper to parse and clamp float thresholds from environment variables."""
    val_str = os.getenv(var_name)
    if val_str is None or not val_str.strip():
        return default
    try:
        val = float(val_str.strip())
        if val < min_val or val > max_val:
            logger.warning(
                "Environment variable %s=%.2f is outside [%.2f, %.2f]; clamping value.",
                var_name,
                val,
                min_val,
                max_val,
            )
            return max(min_val, min(max_val, val))
        return val
    except ValueError:
        logger.warning("Invalid float for %s ('%s'); falling back to default %.2f", var_name, val_str, default)
        return default


def _parse_int(var_name: str, default: int, min_val: int = 1) -> int:
    """Helper to parse and validate integer settings from environment variables."""
    val_str = os.getenv(var_name)
    if val_str is None or not val_str.strip():
        return default
    try:
        val = int(val_str.strip())
        return max(min_val, val)
    except ValueError:
        logger.warning("Invalid integer for %s ('%s'); falling back to default %d", var_name, val_str, default)
        return default


class Config:
    """Base application configuration."""

    # --------------------------------------------------------------------------
    # Flask Environment & Core Security
    # --------------------------------------------------------------------------
    FLASK_APP = os.getenv("FLASK_APP", "run.py")
    ENV = os.getenv("FLASK_ENV", "development")
    DEBUG = os.getenv("FLASK_DEBUG", "1").lower() in ("1", "true", "yes", "on")

    # Secure Flask Secret Key
    _raw_secret = os.getenv("SECRET_KEY", "").strip()
    if not _raw_secret or _raw_secret.startswith("your-") or _raw_secret == "change-me":
        if ENV == "production":
            raise RuntimeError("CRITICAL: A secure SECRET_KEY must be set in .env for production environments!")
        # Development fallback: generate an ephemeral secure key for this session
        SECRET_KEY = secrets.token_hex(32)
        logger.info("Using generated development SECRET_KEY.")
    else:
        SECRET_KEY = _raw_secret

    # CSRF Protection via Flask-WTF
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = None  # Sessions persist token throughout login lifespan

    # Session Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = not DEBUG

    # --------------------------------------------------------------------------
    # Database Configuration (Mapping DATABASE_URL -> SQLALCHEMY_DATABASE_URI)
    # --------------------------------------------------------------------------
    _db_url = os.getenv("DATABASE_URL", "").strip()
    if not _db_url:
        _default_db_path = BASE_DIR / "supportdesk.db"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{_default_db_path}"
    else:
        # Support Render/Heroku postgres:// schema compatibility for SQLAlchemy
        if _db_url.startswith("postgres://"):
            _db_url = _db_url.replace("postgres://", "postgresql://", 1)

        # Standardize sqlite relative paths to absolute project path if needed
        if _db_url.startswith("sqlite:///") and not _db_url.startswith("sqlite:////"):
            rel_path = _db_url.replace("sqlite:///", "")
            if not os.path.isabs(rel_path):
                SQLALCHEMY_DATABASE_URI = f"sqlite:///{BASE_DIR / rel_path}"
            else:
                SQLALCHEMY_DATABASE_URI = _db_url
        else:
            SQLALCHEMY_DATABASE_URI = _db_url

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --------------------------------------------------------------------------
    # Initial Admin Bootstrap Configuration
    # --------------------------------------------------------------------------
    INITIAL_ADMIN_NAME = os.getenv("INITIAL_ADMIN_NAME", "System Administrator").strip()
    INITIAL_ADMIN_EMAIL = os.getenv("INITIAL_ADMIN_EMAIL", "admin@supportdesk.ai").strip().lower()
    INITIAL_ADMIN_PASSWORD = os.getenv("INITIAL_ADMIN_PASSWORD", "AdminSecurePass2026!").strip()

    # --------------------------------------------------------------------------
    # Google OAuth 2.0 Settings (Customer portal login only)
    # --------------------------------------------------------------------------
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()

    @classmethod
    def is_google_oauth_configured(cls) -> bool:
        """Checks if valid Google OAuth credentials are provided."""
        return bool(
            cls.GOOGLE_CLIENT_ID
            and cls.GOOGLE_CLIENT_SECRET
            and not cls.GOOGLE_CLIENT_ID.startswith("your-")
            and not cls.GOOGLE_CLIENT_SECRET.startswith("your-")
        )

    # --------------------------------------------------------------------------
    # Generative AI (Google Gemini API)
    # --------------------------------------------------------------------------
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

    @classmethod
    def is_gemini_configured(cls) -> bool:
        """Checks if a valid Google Gemini API key is provided."""
        return bool(cls.GEMINI_API_KEY and not cls.GEMINI_API_KEY.startswith("your-"))

    # --------------------------------------------------------------------------
    # AI Engine Thresholds & Quality Gates
    # --------------------------------------------------------------------------
    # Cosine similarity threshold for RAG retrieval (Exact requirement: 0.35)
    RAG_SIMILARITY_THRESHOLD = _parse_float("RAG_SIMILARITY_THRESHOLD", default=0.35, min_val=0.0, max_val=1.0)

    # Classification confidence threshold
    CLASSIFIER_CONFIDENCE_THRESHOLD = _parse_float(
        "CLASSIFIER_CONFIDENCE_THRESHOLD", default=0.70, min_val=0.0, max_val=1.0
    )

    # Grounding validation threshold: minimum TF-IDF cosine similarity
    # between Gemini's generated response and the retrieved KB context.
    # Responses below this threshold are flagged as potentially ungrounded
    # and escalated to a human agent instead of being sent automatically.
    GROUNDING_VALIDATION_THRESHOLD = _parse_float(
        "GROUNDING_VALIDATION_THRESHOLD", default=0.15, min_val=0.0, max_val=1.0
    )

    # --------------------------------------------------------------------------
    # Phase 10: Duplicate Ticket Detection Thresholds
    # --------------------------------------------------------------------------
    DUPLICATE_SIMILARITY_THRESHOLD = _parse_float(
        "DUPLICATE_SIMILARITY_THRESHOLD", default=0.80, min_val=0.0, max_val=1.0
    )
    DUPLICATE_WINDOW_HOURS = _parse_int("DUPLICATE_WINDOW_HOURS", default=24, min_val=1)

    # --------------------------------------------------------------------------
    # SLA Response Deadlines (Minutes)
    # --------------------------------------------------------------------------
    SLA_CRITICAL_MINUTES = _parse_int("SLA_CRITICAL_MINUTES", default=45, min_val=5)
    SLA_WARNING_MINUTES = _parse_int("SLA_WARNING_MINUTES", default=120, min_val=10)

    # Priority-based resolution SLA deadlines in hours (Phase 11: Urgent=2h, High=8h, Normal=24h)
    SLA_HOURS_BY_PRIORITY = {
        "Urgent": 2,
        "High": 8,
        "Normal": 24,
        # Legacy fallback mappings for compatibility with earlier phase unit tests
        "Medium": 12,
        "Low": 24,
    }
    SLA_WARNING_PERCENTAGE = 80.0  # Highlight tickets when 80% or more of SLA duration has elapsed

    # --------------------------------------------------------------------------
    # Machine Learning Model Paths & Settings
    # --------------------------------------------------------------------------
    MODEL_DIR = BASE_DIR / "ml_models"
    VECTORIZER_PATH = str(MODEL_DIR / "tfidf_vectorizer.pkl")
    CLASSIFIER_PATH = str(MODEL_DIR / "ticket_classifier.pkl")
    USE_SAVED_CLASSIFIER = os.getenv("USE_SAVED_CLASSIFIER", "1").lower() in ("1", "true", "yes", "on")


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    USE_SAVED_CLASSIFIER = False  # Retain fallback for isolated unit tests


# Map environment name to configuration class
config_by_name = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
    "default": DevelopmentConfig,
}
