"""
SupportDeskAI - Database & Core Flask Extensions
------------------------------------------------
Initializes centralized SQLAlchemy, Migrate, LoginManager, and CSRFProtect instances.
Imported by the application factory to avoid circular dependencies.
"""

from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from authlib.integrations.flask_client import OAuth

# Centralized extension singletons
db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()
oauth = OAuth()

# Configure login manager defaults
login_manager.login_view = "login"
login_manager.login_message = "Please sign in to access this page."
login_manager.login_message_category = "info"
