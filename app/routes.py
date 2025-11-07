from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, Response
from flask_login import login_user, logout_user, login_required, current_user
from io import BytesIO
from sqlalchemy import func
from .extensions import db
from .utils import whatsapp_bill_template
from .models import User, Tenant, Property, Billing, ActivityLog, OwnerProfile
from .utils import (
    log_action, generate_current_month_bills, send_due_reminders,
    whatsapp_link, generate_receipt_pdf, send_email, phonepe_upi_link, whatsapp_bill_template
)

 

bp = Blueprint("bp", __name__)

# ---------- Auth ----------
@bp.route("/login", methods=["GET","POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("bp.dashboard"))
    if request.method == "POST":
        u = User.query.filter_by(username=request.form.get("username","").strip()).first()
        if u and u.check_password(request.form.get("password","")):
            login_user(u, remember=True)
            flash("Logged in.", "success")
            return redirect(url_for("bp.dashboard"))
        flash("Invalid credentials.", "danger")
    return render_template("login.html")

@bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("bp.login"))

@bp.route("/")
def home():
    return redirect(url_for("bp.dashboard") if current_user.is_authenticated else url_for("bp.login"))

# ---------- Dashboard ----------
@bp.route("/dashboard")
@login_required
def dashboard():
    total_tenants = db.session.scalar(db.select(func.count(Tenant.id))) or 0
    occupied_properties = db.session.scalar(db.select(func.count(Property.id)).where(Property.status=="Occupied")) or 0
    available_properties = db.session.scalar(db.select(func.count(Property.id)).where(Property.status=="Available")) or 0
    pending_bills = db.session.scalar(db.select(func.count(Billing.id)).where(Billing.status=="Pending")) or 0

    last_rem = ActivityLog.query.filter_by(action="Reminders Sent").order_by(ActivityLog.timestamp.desc()).first()
    last_reminder = last_rem.timestamp.strftime("%Y-%m-%d %H:%M") if last_rem else "—"

    o = OwnerProfile.query.first()

    recent_pending = (db.session.query(Billing, Tenant)
        .join(Tenant, Tenant.id==Billing.tenant_id)
        .filter(Billing.status=="Pending")
        .order_by(Billing.due_date.asc()).limit(5).all())

    wa_rows = []
    for b, t in recent_pending:
     upi = phonepe_upi_link(o.upi_id if o else "", t.name, b.amount, b.month, b.year)
     msg = whatsapp_bill_template(t, b, upi)
     wa = whatsapp_link((t.mobile or '').strip(), msg)
     wa_rows.append((b, t, wa, upi))


    stats = dict(
        total_tenants=total_tenants,
        available_properties=available_properties,
        occupied_properties=occupied_properties,
        pending_bills=pending_bills,
        last_reminder=last_reminder,
        wa_rows=wa_rows
    )

    return render_template("dashboard.html", stats=stats)

# ---------- Owner Profile ----------
@bp.route("/owner", methods=["GET","POST"])
@login_required
def owner_profile():
    o = OwnerProfile.query.first()
    if request.method == "POST":
        if not o:
            o = OwnerProfile()
        o.name = request.form.get("name")
        o.email = request.form.get("email")
        o.phone = request.form.get("phone")
        o.address = request.form.get("address")
        o.upi_id = request.form.get("upi_id")
        db.session.add(o)
        db.session.commit()
        log_action(current_user.id, "Owner Profile Updated", f"{o.name}")
        flash("Owner profile updated.", "success")
        return redirect(url_for("bp.owner_profile"))
    return render_template("owner_profile.html", o=o)


# ---------- Property CRUD ----------
@bp.route("/properties")
@login_required
def properties():
    props = Property.query.order_by(Property.id.desc()).all()
    return render_template("properties.html", props=props)

@bp.route("/properties/new", methods=["GET","POST"])
@login_required
def property_new():
    if request.method == "POST":
        p = Property(
            name=request.form.get("name"),
            address=request.form.get("address"),
            status=request.form.get("status","Available"),
            rent_price=float(request.form.get("rent_price") or 0)
        )
        db.session.add(p)
        db.session.commit()
        log_action(current_user.id, "Property Added", f"{p.name}")
        flash("Property added.", "success")
        return redirect(url_for("bp.properties"))
    return render_template("property_form.html", p=None)

@bp.route("/properties/<int:pid>/edit", methods=["GET","POST"])
@login_required
def property_edit(pid):
    p = Property.query.get_or_404(pid)
    if request.method == "POST":
        p.name = request.form.get("name")
        p.address = request.form.get("address")
        p.status = request.form.get("status","Available")
        p.rent_price = float(request.form.get("rent_price") or 0)
        db.session.commit()
        log_action(current_user.id, "Property Edited", f"{p.name}")
        flash("Property updated.", "success")
        return redirect(url_for("bp.properties"))
    return render_template("property_form.html", p=p)

@bp.route("/properties/<int:pid>/delete", methods=["POST"])
@login_required
def property_delete(pid):
    p = Property.query.get_or_404(pid)
    db.session.delete(p)
    db.session.commit()
    log_action(current_user.id, "Property Deleted", f"{p.name}")
    flash("Property deleted.", "info")
    return redirect(url_for("bp.properties"))

# ---------- Tenant CRUD ----------

# ---------- Tenant CRUD + link occupancy ----------
@bp.route("/tenants")
@login_required
def tenants():
    q = request.args.get("q","").strip()
    status = request.args.get("status","")
    prop_id = request.args.get("property_id","")

    query = Tenant.query
    if q:
        like = f"%{q}%"
        query = query.filter(Tenant.name.ilike(like))
    if status:
        query = query.filter(Tenant.status==status)
    if prop_id:
        query = query.filter(Tenant.property_id==int(prop_id))
    ts = query.order_by(Tenant.id.desc()).all()
    props = Property.query.all()
    return render_template("tenants.html", tenants=ts, props=props)

@bp.route("/tenants/new", methods=["GET","POST"])
@login_required
def tenant_new():
    props = Property.query.all()
    if request.method == "POST":
        t = Tenant(
            name=request.form.get("name"),
            email=request.form.get("email"),
            mobile=request.form.get("mobile"),
            address=request.form.get("address"),
            property_id=int(request.form.get("property_id") or 0) or None,
            advance_paid=float(request.form.get("advance_paid") or 0.0),
            rent_amount=float(request.form.get("rent_amount") or 0.0),
            status=request.form.get("status","Active")
        )
        db.session.add(t)
        db.session.commit()
        # Update property occupancy
        if t.property_id:
            p = Property.query.get(t.property_id)
            if p: p.status = "Occupied"; db.session.commit()
        log_action(current_user.id, "Tenant Registered", f"{t.name}")
        flash("Tenant added.", "success")
        return redirect(url_for("bp.tenants"))
    return render_template("tenant_form.html", t=None, props=props)

@bp.route("/tenants/<int:tid>/edit", methods=["GET","POST"])
@login_required
def tenant_edit(tid):
    t = Tenant.query.get_or_404(tid)
    props = Property.query.all()
    if request.method == "POST":
        old_prop = t.property_id
        t.name = request.form.get("name")
        t.email = request.form.get("email")
        t.mobile = request.form.get("mobile")
        t.address = request.form.get("address")
        t.property_id = int(request.form.get("property_id") or 0) or None
        t.advance_paid = float(request.form.get("advance_paid") or 0.0)
        t.rent_amount = float(request.form.get("rent_amount") or 0.0)
        t.status = request.form.get("status","Active")
        db.session.commit()
        # sync property status
        if old_prop and old_prop != t.property_id:
            prev = Property.query.get(old_prop)
            if prev:
                # if no tenants on it, set available
                has_tenant = Tenant.query.filter_by(property_id=old_prop).count() > 0
                prev.status = "Occupied" if has_tenant else "Available"
        if t.property_id:
            cur = Property.query.get(t.property_id)
            if cur: cur.status = "Occupied"
        db.session.commit()
        log_action(current_user.id, "Tenant Edited", f"{t.name}")
        flash("Tenant updated.", "success")
        return redirect(url_for("bp.tenants"))
    return render_template("tenant_form.html", t=t, props=props)

@bp.route("/tenants/<int:tid>/delete", methods=["POST"])
@login_required
def tenant_delete(tid):
    t = Tenant.query.get_or_404(tid)
    prop = t.property
    db.session.delete(t)
    db.session.commit()
    if prop:
        has_tenant = Tenant.query.filter_by(property_id=prop.id).count() > 0
        prop.status = "Occupied" if has_tenant else "Available"
        db.session.commit()
    log_action(current_user.id, "Tenant Deleted", f"{t.name}")
    flash("Tenant deleted.", "info")
    return redirect(url_for("bp.tenants"))

# ---------- Billing ----------
@bp.route("/billing")
@login_required
def billing_list():
    tenant_id = request.args.get("tenant_id","")
    year = request.args.get("year","")
    month = request.args.get("month","")
    query = Billing.query
    if tenant_id:
        query = query.filter(Billing.tenant_id==int(tenant_id))
    if year:
        query = query.filter(Billing.year==int(year))
    if month:
        query = query.filter(Billing.month==int(month))
    bills = query.order_by(Billing.year.desc(), Billing.month.desc(), Billing.id.desc()).all()
    tenants = Tenant.query.all()
    return render_template("billing.html", bills=bills, tenants=tenants)

@bp.route("/billing/generate", methods=["POST"])
@login_required
def billing_generate():
    n = generate_current_month_bills(current_user.id)
    flash(f"Generated {n} bill(s) for this month.", "success")
    return redirect(url_for("bp.billing_list"))

@bp.route("/billing/<int:bid>/mark_paid", methods=["POST"])
@login_required
def billing_mark_paid(bid):
    b = Billing.query.get_or_404(bid)
    b.status = "Paid"
    b.paid_date = date.today()
    db.session.commit()
    log_action(current_user.id, "Rent Paid", f"Bill ID {b.id} Tenant {b.tenant_id}")
    flash("Bill marked as paid.", "success")
    return redirect(url_for("bp.billing_list"))

@bp.route("/billing/<int:bid>/receipt.pdf")
@login_required
def billing_receipt_pdf(bid):
    b = Billing.query.get_or_404(bid)
    if b.status != "Paid":
        flash("Only paid bills can generate PDF receipts.", "danger")
        return redirect(url_for("bp.billing_list"))
    pdf_bytes = generate_receipt_pdf(b)
    return send_file(BytesIO(pdf_bytes), mimetype="application/pdf",
                     as_attachment=True, download_name=f"receipt_{bid}.pdf")
@bp.route("/billing/<int:bid>/email_receipt", methods=["POST"])
@login_required
def billing_email_receipt(bid):
    b = Billing.query.get_or_404(bid)
    t = b.tenant
    if not (t and t.email):
        flash("Tenant email not set.", "danger")
        return redirect(url_for("bp.billing_list"))

    # HTML Neon A2 Theme email body
    body = f"""
    <html>
    <body style="background:#181f29;color:#e5e7eb;font-family:Arial;padding:24px;">
    <div style="max-width:600px;margin:auto;background:#111827;border:1px solid #00ffff38;border-radius:14px;padding:24px;">
        <h2 style="color:#00ffff;text-shadow:0 0 8px #00ffff;margin-top:0;">
            Rent Receipt - {b.month:02d}/{b.year}
        </h2>
        <table style="width:100%;margin-top:16px;border-collapse:collapse;">
          <tr style="border-bottom:1px solid #00ffff29;">
            <td style="padding:8px;color:#9ca3af;">Tenant</td>
            <td style="padding:8px;">{t.name}</td>
          </tr>
          <tr style="border-bottom:1px solid #00ffff29;">
            <td style="padding:8px;color:#9ca3af;">Property</td>
            <td style="padding:8px;">{t.property.name if t.property else '-'}</td>
          </tr>
          <tr style="border-bottom:1px solid #00ffff29;">
            <td style="padding:8px;color:#9ca3af;">Billing Month</td>
            <td style="padding:8px;">{b.month:02d}/{b.year}</td>
          </tr>
          <tr style="border-bottom:1px solid #00ffff29;">
            <td style="padding:8px;color:#9ca3af;">Due Date</td>
            <td style="padding:8px;">{b.due_date}</td>
          </tr>
          <tr>
            <td style="padding:8px;color:#9ca3af;">Amount Paid</td>
            <td style="padding:8px;color:#00ffff;font-weight:bold;">₹{b.amount:.2f}</td>
          </tr>
        </table>
        <p style="margin-top:22px;font-size:13px;color:#9ca3af;">
            This is a system generated receipt. PDF receipt attached also.
        </p>
    </div>
    </body>
    </html>
    """

    pdf_bytes = generate_receipt_pdf(b)

    try:
        send_email(
            to_email=t.email,
            subject=f"Rent Receipt {b.month:02d}/{b.year}",
            body=body,
            attachments=[{"data": pdf_bytes, "maintype":"application", "subtype":"pdf",
                          "filename":f"receipt_{bid}.pdf"}]
        )
        log_action(current_user.id, "Receipt Emailed", f"Bill {b.id} -> {t.email}")
        flash("Receipt emailed (Neon HTML mode).", "success")
    except Exception as e:
        flash(f"Email failed: {e}", "danger")

    return redirect(url_for("bp.billing_list"))


# ---------- Reminders ----------
@bp.route("/reminders/send", methods=["POST"])
@login_required
def reminders_send():
    sent, errors = send_due_reminders(current_user.id)
    flash(f"Reminder emails sent: {sent}, errors: {errors}", "info")
    return redirect(url_for("bp.dashboard"))

# ---------- Activity Log ----------
@bp.route("/activity")
@login_required
def activity():
    logs = ActivityLog.query.order_by(ActivityLog.timestamp.desc()).limit(200).all()
    return render_template("activity_log.html", logs=logs)

# ---------- Export CSV ----------
@bp.route("/export/tenants.csv")
@login_required
def export_tenants():
    rows = Tenant.query.all()
    def gen():
        yield "id,name,email,mobile,address,property_id,advance_paid,rent_amount,status\n"
        for r in rows:
            yield f"{r.id},{r.name},{r.email or ''},{r.mobile or ''}," \
                  f"{(r.address or '').replace(',', ' ')},{r.property_id or ''}," \
                  f"{r.advance_paid},{r.rent_amount},{r.status}\n"
    return Response(gen(), mimetype="text/csv",
                    headers={"Content-Disposition":"attachment; filename=tenants.csv"})

@bp.route("/export/billing.csv")
@login_required
def export_billing():
    tenant_id = request.args.get("tenant_id","")
    year = request.args.get("year","")
    query = Billing.query
    if tenant_id:
        query = query.filter(Billing.tenant_id==int(tenant_id))
    if year:
        query = query.filter(Billing.year==int(year))
    rows = query.order_by(Billing.year.desc(), Billing.month.desc()).all()

    def gen():
        yield "id,tenant_id,month,year,due_date,amount,status,paid_date\n"
        for r in rows:
            yield f"{r.id},{r.tenant_id},{r.month},{r.year},{r.due_date}," \
                  f"{r.amount},{r.status},{r.paid_date or ''}\n"
    return Response(gen(), mimetype="text/csv",
                    headers={"Content-Disposition":"attachment; filename=billing.csv"})
