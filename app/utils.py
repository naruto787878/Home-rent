import os, smtplib, io
from datetime import date, timedelta, datetime
from email.message import EmailMessage
from urllib.parse import quote
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from flask import current_app
from .extensions import db
from .models import Billing, Tenant, ActivityLog, OwnerProfile

CURRENCY = os.getenv("DEFAULT_CURRENCY", "₹")

def log_action(user_id, action, details=""):
    db.session.add(ActivityLog(user_id=user_id, action=action, details=details))
    db.session.commit()

def whatsapp_link(mobile, text):
    # Mobile should be in international format, e.g., 91XXXXXXXXXX
    return f"https://wa.me/{mobile}?text={quote(text)}"

# >>> NEW: build a dynamic UPI link that opens PhonePe with amount + note <<<
def phonepe_upi_link(upi_id: str, tenant_name: str, amount: float, month: int, year: int) -> str:
    """
    Returns a UPI deep link (works with PhonePe and other UPI apps) with dynamic amount & note.
    Example format: upi://pay?pa=OWNER@upi&pn=Tenant%20Name&am=8000.00&cu=INR&tn=Rent%20Tenant%2009/2025
    """
    if not upi_id:
        return "#"
    note = f"Rent {tenant_name} {month:02d}/{year}"
    # Quote the values to be URL-safe
    return (
        f"upi://pay"
        f"?pa={quote(upi_id)}"
        f"&pn={quote(tenant_name)}"
        f"&am={amount:.2f}"
        f"&cu=INR"
        f"&tn={quote(note)}"
    )

def send_email(to_email, subject, body, attachments=None):
    host = os.getenv("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER")
    pwd = os.getenv("SMTP_PASS")
    use_tls = os.getenv("SMTP_USE_TLS", "1") == "1"

    if not (host and port and user and pwd):
        raise RuntimeError("SMTP not configured. Check .env")

    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = to_email
    msg["Subject"] = subject
    # HTML-capable email
    msg.set_content("This email requires HTML capable client.")
    msg.add_alternative(body, subtype="html")

    for att in attachments or []:
        msg.add_attachment(att["data"], maintype=att["maintype"],
                           subtype=att["subtype"], filename=att["filename"])

    with smtplib.SMTP(host, port) as s:
        if use_tls:
            s.starttls()
        s.login(user, pwd)
        s.send_message(msg)

def generate_receipt_pdf(bill: Billing):
    # returns bytes
    tenant = bill.tenant
    owner = OwnerProfile.query.first()
    buff = io.BytesIO()
    c = canvas.Canvas(buff, pagesize=A4)
    w, h = A4

    y = h - 50
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, "Rent Payment Receipt")
    y -= 30

    c.setFont("Helvetica", 11)
    if owner:
        c.drawString(50, y, f"Owner: {owner.name} | UPI: {owner.upi_id}")
        y -= 16
        c.drawString(50, y, f"Contact: {owner.email} | {owner.phone}")
        y -= 16
        c.drawString(50, y, f"Address: {owner.address}")
        y -= 24

    c.drawString(50, y, f"Tenant: {tenant.name}  |  Mobile: {tenant.mobile}")
    y -= 16
    c.drawString(50, y, f"Property: {tenant.property.name if tenant.property else '-'}")
    y -= 16
    c.drawString(50, y, f"Billing Period: {bill.month:02d}/{bill.year}")
    y -= 16
    c.drawString(50, y, f"Amount: {CURRENCY}{bill.amount:.2f}")
    y -= 16
    c.drawString(50, y, f"Status: {bill.status}")
    y -= 16
    c.drawString(50, y, f"Paid Date: {bill.paid_date or '-'}")
    y -= 30

    c.drawString(50, y, f"Receipt ID: {bill.id} | Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    c.showPage()
    c.save()
    return buff.getvalue()

def month_year_today():
    today = date.today()
    return today.month, today.year

def first_due_date():
    # Default due date = 5th of the month
    m, y = month_year_today()
    return date(y, m, 5)

def generate_current_month_bills(user_id):
    m, y = month_year_today()
    from .models import Tenant, Billing
    tenants = Tenant.query.filter_by(status="Active").all()
    created = 0
    for t in tenants:
        exists = Billing.query.filter_by(tenant_id=t.id, month=m, year=y).first()
        if exists: continue
        b = Billing(
            tenant_id=t.id,
            month=m,
            year=y,
            due_date=first_due_date(),
            amount=t.rent_amount or 0.0,
            status="Pending"
        )
        db.session.add(b)
        created += 1
    db.session.commit()
    if created:
        log_action(user_id, "Generate Bills", f"Generated {created} bills for {m}/{y}")
    return created

def send_due_reminders(user_id):
    # bills with status Pending and due_date in 3 days
    today = date.today()
    target = today + timedelta(days=3)
    bills = Billing.query.filter(
        Billing.status == "Pending",
        Billing.due_date == target
    ).all()

    sent = 0
    errors = 0
    for b in bills:
        t = b.tenant
        if not t: continue
        # email
        try:
            body = (f"Hi {t.name}, your rent of {CURRENCY}{b.amount:.2f} "
                    f"for {b.month:02d}/{b.year} is due on {b.due_date}.")
            if t.email:
                # still works (we send as HTML-capable)
                send_email(t.email, "Rent Due Reminder", f"<p>{body}</p>")
            sent += 1
        except Exception as e:
            errors += 1

        # No direct send to WhatsApp; we generate link for dashboard usage
    if sent or errors:
        log_action(user_id, "Reminders Sent", f"Emails sent: {sent}, errors: {errors}, for due {target}")
    return sent, errors

def register_jobs(scheduler):
    # Daily at 09:00 Asia/Kolkata
    # run with a system user_id = 0 (not tied to a real user)
    def job():
        try:
            send_due_reminders(user_id=0)
        except Exception:
            pass
    scheduler.add_job(job, "cron", hour=3, minute=30)  # 09:00 IST ≈ 03:30 UTC
def whatsapp_bill_template(tenant, bill, upi_link):
    return f"""📌 *RENT DUE ALERT*

👤 Tenant: {tenant.name}
🏠 Property: {tenant.property.name if tenant.property else "-"}
📅 Month: {bill.month:02d}/{bill.year}
💰 Amount: ₹{bill.amount:.2f}
⏳ Due Date: {bill.due_date}

Pay via PhonePe:
{upi_link}

Thank you ✅
"""
