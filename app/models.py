from datetime import datetime, date
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from .extensions import db, login_manager

# ---------- User (Admin) ----------
class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, pw): self.password_hash = generate_password_hash(pw)
    def check_password(self, pw): return check_password_hash(self.password_hash, pw)

@login_manager.user_loader
def load_user(uid): return User.query.get(int(uid))

# ---------- Owner Profile (single row) ----------
class OwnerProfile(db.Model):
    __tablename__ = "owner_profile"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(50))
    address = db.Column(db.String(255))
    upi_id = db.Column(db.String(120))

# ---------- Property ----------
class Property(db.Model):
    __tablename__ = "properties"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(255))
    status = db.Column(db.String(20), default="Available")  # Available/Occupied/Maintenance
    rent_price = db.Column(db.Float)

    tenants = db.relationship("Tenant", backref="property", lazy=True)

# ---------- Tenant ----------
class Tenant(db.Model):
    __tablename__ = "tenants"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120))
    mobile = db.Column(db.String(20))
    address = db.Column(db.String(255))
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id"))
    advance_paid = db.Column(db.Float, default=0.0)
    rent_amount = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default="Active")  # Active/Inactive

    bills = db.relationship("Billing", backref="tenant", lazy=True)

# ---------- Billing ----------
class Billing(db.Model):
    __tablename__ = "billing"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id"), nullable=False)
    month = db.Column(db.Integer, nullable=False)  # 1-12
    year = db.Column(db.Integer, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    status = db.Column(db.String(20), default="Pending")  # Paid/Pending
    paid_date = db.Column(db.Date)

    __table_args__ = (
        db.UniqueConstraint("tenant_id", "month", "year", name="uniq_tenant_month_year"),
    )

# ---------- Activity Log ----------
class ActivityLog(db.Model):
    __tablename__ = "activity_log"
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(120))
    details = db.Column(db.Text)

    user = db.relationship("User")
