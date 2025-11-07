import os
from flask import Flask
from .extensions import db, login_manager, scheduler
from .routes import bp
from .utils import register_jobs
from dotenv import load_dotenv

def create_app():
    load_dotenv()

    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///rental.db")
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    login_manager.init_app(app)

    app.register_blueprint(bp)

    with app.app_context():
        from . import models  # ensure models are imported
        db.create_all()

         # APScheduler
    if not scheduler.running:
        register_jobs(scheduler)
        scheduler.start()


    return app
