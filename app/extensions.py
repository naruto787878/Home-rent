from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from apscheduler.schedulers.background import BackgroundScheduler

# Database
db = SQLAlchemy()

# Login Manager
login_manager = LoginManager()
login_manager.login_view = "bp.login"
login_manager.login_message_category = "info"

# APScheduler background scheduler
scheduler = BackgroundScheduler(timezone="UTC")
