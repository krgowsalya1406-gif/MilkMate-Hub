"""MilkMate - milk vendor management (Flask + MySQL)."""
import io
import os
import re
import secrets
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import mysql.connector
from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

import database as db
from pdf_bill import build_bill_pdf

app = Flask(__name__)

_secret = os.getenv("SECRET_KEY")
if not _secret:
    # Works for a quick start, but everyone gets logged out on each restart.
    _secret = secrets.token_hex(32)
    print("NOTE: SECRET_KEY is not set in .env - using a temporary one.")
app.secret_key = _secret
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

MILK_TYPES = ("cow", "buffalo")
METHODS = ("cash", "upi", "online")
SHIFTS = ("morning", "evening")
ZERO = Decimal("0")

app.teardown_appcontext(db.close_db)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def dec(value, minimum=ZERO, maximum=Decimal("1000000")):
    """Parse a number from a form. Returns a 2-decimal Decimal or None if bad."""
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite() or d < minimum or d > maximum:
        return None
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_date(text, default=None):
    try:
        return datetime.strptime((text or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return default or date.today()


def month_bounds(text):
    """'2026-12' -> (first day, first day of next month, 'YYYY-MM')."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text or ""):
        today = date.today()
        text = f"{today.year:04d}-{today.month:02d}"
    y, m = int(text[:4]), int(text[5:])
    start = date(y, m, 1)
    nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return start, nxt, text


def like_escape(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@app.template_filter("money")
def money_filter(value):
    d = Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return ("-" if d < 0 else "") + "\u20b9{:,.2f}".format(abs(d))


@app.template_filter("qty")
def qty_filter(value):
    text = f"{Decimal(value or 0):.2f}".rstrip("0").rstrip(".")
    return text or "0"


@app.template_filter("dmy")
def dmy_filter(value):
    return value.strftime("%d %b %Y") if value else ""


@app.context_processor
def inject_globals():
    def csrf_input():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_hex(16)
        return Markup(f'<input type="hidden" name="csrf_token" value="{session["_csrf"]}">')

    return {"csrf_input": csrf_input, "vendor": g.get("vendor"), "today": date.today()}


# --------------------------------------------------------------------------
# Request hooks, auth
# --------------------------------------------------------------------------

_schema_ready = False


@app.before_request
def before_request():
    global _schema_ready
    if request.endpoint == "static":
        return
    if not _schema_ready:
        db.init_schema()
        _schema_ready = True

    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        token = session.get("_csrf", "")
        if not token or not secrets.compare_digest(token, sent):
            abort(400)

    g.vendor = None
    vid = session.get("vendor_id")
    if vid:
        g.vendor = db.query_one(
            "SELECT id, owner_name, shop_name, phone, email FROM vendors WHERE id=%s", (vid,))
        if g.vendor is None:
            session.clear()


def login_required(view):
    from functools import wraps

    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.vendor is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


@app.errorhandler(400)
def bad_request(_e):
    return render_template(
        "error.html", title="Request expired",
        message="This page expired or the form was not valid. Go back, refresh the page and try again."), 400


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", title="Page not found",
                           message="We could not find what you were looking for."), 404


@app.errorhandler(mysql.connector.Error)
def database_error(exc):
    app.logger.exception("Database error: %s", exc)
    return render_template(
        "error.html", title="Database problem",
        message="MilkMate could not talk to MySQL. Make sure MySQL is running and the "
                "details in your .env file are correct, then refresh."), 500


@app.errorhandler(500)
def server_error(_e):
    return render_template("error.html", title="Something went wrong",
                           message="An unexpected error happened. Please try again."), 500


# --------------------------------------------------------------------------
# Vendor register / login / logout
# --------------------------------------------------------------------------

@app.route("/")
def index():
    if g.vendor:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.vendor:
        return redirect(url_for("dashboard"))
    form = {}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in
                ("owner_name", "shop_name", "phone", "email")}
        form["email"] = form["email"].lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        errors = []
        if not 2 <= len(form["owner_name"]) <= 100:
            errors.append("Enter your name (2 to 100 letters).")
        if not 2 <= len(form["shop_name"]) <= 120:
            errors.append("Enter your dairy / shop name.")
        if not re.fullmatch(r"[0-9+\-\s]{7,15}", form["phone"]):
            errors.append("Enter a valid phone number (7 to 15 digits).")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", form["email"]) or len(form["email"]) > 120:
            errors.append("Enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != confirm:
            errors.append("The two passwords do not match.")
        if not errors and db.query_one("SELECT id FROM vendors WHERE email=%s", (form["email"],)):
            errors.append("An account with this email already exists. Please log in.")
        if not errors:
            try:
                db.execute(
                    "INSERT INTO vendors (owner_name, shop_name, phone, email, password_hash) "
                    "VALUES (%s,%s,%s,%s,%s)",
                    (form["owner_name"], form["shop_name"], form["phone"], form["email"],
                     generate_password_hash(password)))
            except mysql.connector.IntegrityError:
                errors.append("An account with this email already exists. Please log in.")
            else:
                flash("Account created. Please log in.", "success")
                return redirect(url_for("login"))
        for e in errors:
            flash(e, "error")
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.vendor:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        row = db.query_one("SELECT id, password_hash FROM vendors WHERE email=%s", (email,))
        if row and check_password_hash(row["password_hash"], password):
            session.clear()
            session["vendor_id"] = row["id"]
            return redirect(url_for("dashboard"))
        flash("Wrong email or password.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Stock helpers (used by dashboard and inventory)
# --------------------------------------------------------------------------

def stock_levels(vid):
    added = {r["milk_type"]: r["t"] for r in db.query_all(
        "SELECT milk_type, SUM(litres) AS t FROM stock_entries WHERE vendor_id=%s GROUP BY milk_type", (vid,))}
    sold = {r["milk_type"]: r["t"] for r in db.query_all(
        "SELECT milk_type, SUM(quantity) AS t FROM deliveries "
        "WHERE vendor_id=%s AND status='delivered' GROUP BY milk_type", (vid,))}
    limits = {r["milk_type"]: r["low_limit"] for r in db.query_all(
        "SELECT milk_type, low_limit FROM stock_settings WHERE vendor_id=%s", (vid,))}
    levels = []
    for mt in MILK_TYPES:
        a, s = added.get(mt) or ZERO, sold.get(mt) or ZERO
        limit = limits.get(mt, Decimal("20"))
        levels.append({"milk_type": mt, "added": a, "delivered": s, "in_stock": a - s,
                       "low_limit": limit, "low": (a - s) <= limit})
    return levels


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():
    vid = g.vendor["id"]
    today = date.today()
    m_start, m_next, _ = month_bounds(None)

    customers = db.query_one(
        "SELECT COUNT(*) AS total, COALESCE(SUM(status='active'),0) AS active "
        "FROM customers WHERE vendor_id=%s", (vid,))
    todays = db.query_one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(quantity),0) AS litres FROM deliveries "
        "WHERE vendor_id=%s AND delivery_date=%s AND status='delivered'", (vid, today))
    sales = db.query_one(
        "SELECT COALESCE(SUM(ROUND(quantity*rate,2)),0) AS amt FROM deliveries "
        "WHERE vendor_id=%s AND status='delivered' AND delivery_date>=%s AND delivery_date<%s",
        (vid, m_start, m_next))
    collected = db.query_one(
        "SELECT COALESCE(SUM(amount),0) AS amt FROM payments "
        "WHERE vendor_id=%s AND paid_on>=%s AND paid_on<%s", (vid, m_start, m_next))
    pending = db.query_one(
        "SELECT COALESCE(SUM(GREATEST(bal,0)),0) AS amt, COALESCE(SUM(bal>0),0) AS n FROM ("
        " SELECT c.opening_balance"
        "  + COALESCE((SELECT SUM(ROUND(d.quantity*d.rate,2)) FROM deliveries d "
        "      WHERE d.customer_id=c.id AND d.status='delivered'),0)"
        "  - COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.customer_id=c.id),0) AS bal"
        " FROM customers c WHERE c.vendor_id=%s) t", (vid,))
    recent = db.query_all(
        "SELECT p.amount, p.method, p.paid_on, c.name FROM payments p "
        "JOIN customers c ON c.id=p.customer_id WHERE p.vendor_id=%s "
        "ORDER BY p.paid_on DESC, p.id DESC LIMIT 5", (vid,))
    low = [s for s in stock_levels(vid) if s["low"]]

    return render_template(
        "dashboard.html", customers=customers, todays=todays, sales=sales["amt"],
        collected=collected["amt"], pending=pending, recent=recent, low_stock=low)


# --------------------------------------------------------------------------
# Customers
# --------------------------------------------------------------------------

BALANCE_SQL = (
    "c.opening_balance"
    " + COALESCE((SELECT SUM(ROUND(d.quantity*d.rate,2)) FROM deliveries d "
    "     WHERE d.customer_id=c.id AND d.status='delivered'),0)"
    " - COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.customer_id=c.id),0)"
)


def get_customer_or_404(cid):
    row = db.query_one("SELECT * FROM customers WHERE id=%s AND vendor_id=%s", (cid, g.vendor["id"]))
    if row is None:
        abort(404)
    return row


def read_customer_form():
    f = request.form
    data = {
        "name": f.get("name", "").strip(),
        "phone": f.get("phone", "").strip(),
        "address": f.get("address", "").strip(),
        "milk_type": f.get("milk_type", "cow"),
        "status": f.get("status", "active"),
    }
    errors = []
    if not 1 <= len(data["name"]) <= 100:
        errors.append("Customer name is required (up to 100 letters).")
    if data["phone"] and not re.fullmatch(r"[0-9+\-\s]{7,15}", data["phone"]):
        errors.append("Phone number should be 7 to 15 digits.")
    if len(data["address"]) > 255:
        errors.append("Address is too long.")
    if data["milk_type"] not in MILK_TYPES:
        errors.append("Choose cow or buffalo milk.")
    if data["status"] not in ("active", "inactive"):
        errors.append("Choose a valid status.")
    for key, label, lo, hi in (
        ("morning_qty", "Morning litres", ZERO, Decimal("100")),
        ("evening_qty", "Evening litres", ZERO, Decimal("100")),
        ("rate_per_litre", "Rate per litre", Decimal("0.01"), Decimal("10000")),
        ("opening_balance", "Opening balance", Decimal("-1000000"), Decimal("1000000")),
    ):
        raw = f.get(key, "0" if key != "rate_per_litre" else "")
        if raw.strip() == "" and key != "rate_per_litre":
            raw = "0"
        value = dec(raw, lo, hi)
        if value is None:
            errors.append(f"{label} is not a valid number.")
        data[key] = value if value is not None else raw
    return data, errors


@app.route("/customers")
@login_required
def customers():
    vid = g.vendor["id"]
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    where, params = ["c.vendor_id=%s"], [vid]
    if q:
        like = f"%{like_escape(q)}%"
        where.append("(c.name LIKE %s OR c.phone LIKE %s OR c.address LIKE %s)")
        params += [like, like, like]
    if status in ("active", "inactive"):
        where.append("c.status=%s")
        params.append(status)
    rows = db.query_all(
        f"SELECT c.*, ({BALANCE_SQL}) AS balance FROM customers c "
        f"WHERE {' AND '.join(where)} ORDER BY c.name", tuple(params))
    return render_template("customers.html", customers=rows, q=q, status=status)


@app.route("/customers/new", methods=["GET", "POST"])
@login_required
def customer_new():
    data = {"milk_type": "cow", "status": "active", "morning_qty": "", "evening_qty": ""}
    if request.method == "POST":
        data, errors = read_customer_form()
        if not errors:
            db.execute(
                "INSERT INTO customers (vendor_id,name,phone,address,milk_type,morning_qty,"
                "evening_qty,rate_per_litre,opening_balance,status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (g.vendor["id"], data["name"], data["phone"] or None, data["address"] or None,
                 data["milk_type"], data["morning_qty"], data["evening_qty"],
                 data["rate_per_litre"], data["opening_balance"], data["status"]))
            flash(f"Customer {data['name']} added.", "success")
            return redirect(url_for("customers"))
        for e in errors:
            flash(e, "error")
    return render_template("customer_form.html", c=data, editing=False)


@app.route("/customers/<int:cid>/edit", methods=["GET", "POST"])
@login_required
def customer_edit(cid):
    existing = get_customer_or_404(cid)
    data = existing
    if request.method == "POST":
        data, errors = read_customer_form()
        if not errors:
            db.execute(
                "UPDATE customers SET name=%s, phone=%s, address=%s, milk_type=%s, morning_qty=%s,"
                " evening_qty=%s, rate_per_litre=%s, opening_balance=%s, status=%s "
                "WHERE id=%s AND vendor_id=%s",
                (data["name"], data["phone"] or None, data["address"] or None, data["milk_type"],
                 data["morning_qty"], data["evening_qty"], data["rate_per_litre"],
                 data["opening_balance"], data["status"], cid, g.vendor["id"]))
            flash("Customer updated. New rate applies to future deliveries only.", "success")
            return redirect(url_for("customers"))
        for e in errors:
            flash(e, "error")
        data["id"] = cid
    return render_template("customer_form.html", c=data, editing=True)


@app.route("/customers/<int:cid>/delete", methods=["POST"])
@login_required
def customer_delete(cid):
    c = get_customer_or_404(cid)
    used = db.query_one(
        "SELECT (SELECT COUNT(*) FROM deliveries WHERE customer_id=%s) AS d,"
        " (SELECT COUNT(*) FROM payments WHERE customer_id=%s) AS p", (cid, cid))
    if used["d"] or used["p"]:
        flash(f"{c['name']} has {used['d']} delivery and {used['p']} payment records, so they were "
              "not deleted (that would erase your bills). Set the customer to Inactive instead.", "error")
        return redirect(url_for("customers"))
    db.execute("DELETE FROM customers WHERE id=%s AND vendor_id=%s", (cid, g.vendor["id"]))
    flash(f"Customer {c['name']} deleted.", "success")
    return redirect(url_for("customers"))


# --------------------------------------------------------------------------
# Deliveries (morning / evening)
# --------------------------------------------------------------------------

@app.route("/deliveries", methods=["GET", "POST"])
@login_required
def deliveries():
    vid = g.vendor["id"]
    src = request.form if request.method == "POST" else request.args
    day = parse_date(src.get("date"))
    shift = src.get("shift", "morning")
    if shift not in SHIFTS:
        shift = "morning"
    show_all = src.get("all") == "1"

    rows = db.query_all(
        "SELECT c.id, c.name, c.phone, c.milk_type, c.status, c.morning_qty, c.evening_qty,"
        " c.rate_per_litre, d.id AS delivery_id, d.quantity AS d_qty, d.status AS d_status "
        "FROM customers c LEFT JOIN deliveries d ON d.customer_id=c.id "
        " AND d.delivery_date=%s AND d.shift=%s "
        "WHERE c.vendor_id=%s AND (c.status='active' OR d.id IS NOT NULL) ORDER BY c.name",
        (day, shift, vid))

    if request.method == "POST":
        if day > date.today():
            flash("You cannot record deliveries for a future date.", "error")
            return redirect(url_for("deliveries", date=day, shift=shift))
        saved = skipped = 0
        for r in rows:
            key = f"qty_{r['id']}"
            if key not in request.form:
                continue
            status = request.form.get(f"status_{r['id']}", "delivered")
            if status not in ("delivered", "missed"):
                status = "delivered"
            qty = dec(request.form[key], ZERO, Decimal("100"))
            if qty is None:
                skipped += 1
                continue
            if status == "missed":
                qty = ZERO
            if r["delivery_id"] is None and qty == 0 and status == "delivered":
                continue
            db.execute(
                "INSERT INTO deliveries (vendor_id,customer_id,delivery_date,shift,milk_type,"
                "quantity,rate,status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE quantity=VALUES(quantity), status=VALUES(status)",
                (vid, r["id"], day, shift, r["milk_type"], qty, r["rate_per_litre"], status))
            saved += 1
        flash(f"Saved {saved} {shift} delivery record(s)." +
              (f" {skipped} row(s) had a bad quantity and were skipped." if skipped else ""),
              "success" if not skipped else "error")
        return redirect(url_for("deliveries", date=day, shift=shift, all="1" if show_all else None))

    visible, hidden = [], 0
    for r in rows:
        default_qty = r[f"{shift}_qty"]
        if show_all or r["delivery_id"] is not None or default_qty > 0:
            r["qty"] = r["d_qty"] if r["delivery_id"] is not None else default_qty
            r["state"] = r["d_status"] or "delivered"
            visible.append(r)
        else:
            hidden += 1

    totals = db.query_all(
        "SELECT shift, COALESCE(SUM(quantity),0) AS litres, COUNT(*) AS n FROM deliveries "
        "WHERE vendor_id=%s AND delivery_date=%s AND status='delivered' GROUP BY shift", (vid, day))
    totals = {t["shift"]: t for t in totals}
    return render_template("deliveries.html", rows=visible, day=day, shift=shift,
                           show_all=show_all, hidden=hidden, totals=totals)


# --------------------------------------------------------------------------
# Monthly bills
# --------------------------------------------------------------------------

BILL_SQL = """
SELECT c.id, c.name, c.phone, c.address, c.milk_type, c.rate_per_litre, c.status,
  COALESCE((SELECT SUM(d.quantity) FROM deliveries d WHERE d.customer_id=c.id
     AND d.status='delivered' AND d.delivery_date>=%(start)s AND d.delivery_date<%(next)s),0) AS litres,
  COALESCE((SELECT SUM(ROUND(d.quantity*d.rate,2)) FROM deliveries d WHERE d.customer_id=c.id
     AND d.status='delivered' AND d.delivery_date>=%(start)s AND d.delivery_date<%(next)s),0) AS milk_amount,
  c.opening_balance
   + COALESCE((SELECT SUM(ROUND(d.quantity*d.rate,2)) FROM deliveries d WHERE d.customer_id=c.id
       AND d.status='delivered' AND d.delivery_date<%(start)s),0)
   - COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.customer_id=c.id
       AND p.paid_on<%(start)s),0) AS previous_balance,
  COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.customer_id=c.id
     AND p.paid_on>=%(start)s AND p.paid_on<%(next)s),0) AS paid
FROM customers c
WHERE c.vendor_id=%(vid)s {extra}
ORDER BY c.name
"""


def finish_bill(row):
    row["total"] = row["previous_balance"] + row["milk_amount"]
    row["due"] = row["total"] - row["paid"]
    if row["total"] == 0 and row["paid"] == 0:
        row["state"] = "none"
    elif row["due"] <= 0:
        row["state"] = "paid"
    elif row["paid"] > 0:
        row["state"] = "partial"
    else:
        row["state"] = "unpaid"
    return row


@app.route("/billing")
@login_required
def billing():
    start, nxt, ym = month_bounds(request.args.get("month"))
    rows = db.query_all(BILL_SQL.format(extra=""), {"vid": g.vendor["id"], "start": start, "next": nxt})
    bills = [finish_bill(r) for r in rows
             if r["status"] == "active" or r["milk_amount"] or r["previous_balance"] or r["paid"]]
    totals = {
        "milk": sum((b["milk_amount"] for b in bills), ZERO),
        "paid": sum((b["paid"] for b in bills), ZERO),
        "due": sum((b["due"] for b in bills if b["due"] > 0), ZERO),
    }
    return render_template("billing.html", bills=bills, month=ym, month_label=start.strftime("%B %Y"),
                           totals=totals)


def load_bill(cid, ym):
    start, nxt, ym = month_bounds(ym)
    get_customer_or_404(cid)
    rows = db.query_all(BILL_SQL.format(extra="AND c.id=%(cid)s"),
                        {"vid": g.vendor["id"], "start": start, "next": nxt, "cid": cid})
    bill = finish_bill(rows[0])
    per_day = db.query_all(
        "SELECT delivery_date AS day,"
        " COALESCE(SUM(CASE WHEN shift='morning' THEN quantity END),0) AS morning,"
        " COALESCE(SUM(CASE WHEN shift='evening' THEN quantity END),0) AS evening,"
        " COALESCE(SUM(ROUND(quantity*rate,2)),0) AS amount "
        "FROM deliveries WHERE customer_id=%s AND status='delivered' "
        " AND delivery_date>=%s AND delivery_date<%s GROUP BY delivery_date ORDER BY delivery_date",
        (cid, start, nxt))
    bill["days"] = [{"date": d["day"], "morning": d["morning"], "evening": d["evening"],
                     "amount": d["amount"]} for d in per_day]
    bill["payments"] = db.query_all(
        "SELECT paid_on, method, amount FROM payments WHERE customer_id=%s "
        "AND paid_on>=%s AND paid_on<%s ORDER BY paid_on, id", (cid, start, nxt))
    return bill, start, ym


@app.route("/billing/<int:cid>")
@login_required
def bill_detail(cid):
    bill, start, ym = load_bill(cid, request.args.get("month"))
    return render_template("bill_detail.html", bill=bill, month=ym, month_label=start.strftime("%B %Y"))


@app.route("/billing/<int:cid>/pdf")
@login_required
def bill_pdf(cid):
    bill, start, ym = load_bill(cid, request.args.get("month"))
    customer = get_customer_or_404(cid)
    pdf = build_bill_pdf(g.vendor, customer, bill, start.strftime("%B %Y"))
    safe = re.sub(r"[^A-Za-z0-9]+", "_", customer["name"]).strip("_") or "customer"
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
                     download_name=f"Bill_{safe}_{ym}.pdf")


# --------------------------------------------------------------------------
# Payments (cash / UPI / online)
# --------------------------------------------------------------------------

@app.route("/payments", methods=["GET", "POST"])
@login_required
def payments():
    vid = g.vendor["id"]
    if request.method == "POST":
        f = request.form
        errors = []
        cust = None
        try:
            cust = db.query_one("SELECT id, name FROM customers WHERE id=%s AND vendor_id=%s",
                                (int(f.get("customer_id", "")), vid))
        except ValueError:
            pass
        if cust is None:
            errors.append("Choose a customer.")
        amount = dec(f.get("amount", ""), Decimal("0.01"), Decimal("10000000"))
        if amount is None:
            errors.append("Enter an amount greater than 0.")
        method = f.get("method", "")
        if method not in METHODS:
            errors.append("Choose Cash, UPI or Online.")
        paid_on = parse_date(f.get("paid_on"))
        if paid_on > date.today():
            errors.append("Payment date cannot be in the future.")
        note = f.get("note", "").strip()[:255]
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            db.execute("INSERT INTO payments (vendor_id,customer_id,amount,method,paid_on,note) "
                       "VALUES (%s,%s,%s,%s,%s,%s)",
                       (vid, cust["id"], amount, method, paid_on, note or None))
            flash(f"Recorded {money_filter(amount)} ({method.upper()}) from {cust['name']}.", "success")
        return redirect(url_for("payments", month=f"{paid_on:%Y-%m}" if not errors else None))

    start, nxt, ym = month_bounds(request.args.get("month"))
    rows = db.query_all(
        "SELECT p.id, p.amount, p.method, p.paid_on, p.note, c.name FROM payments p "
        "JOIN customers c ON c.id=p.customer_id "
        "WHERE p.vendor_id=%s AND p.paid_on>=%s AND p.paid_on<%s ORDER BY p.paid_on DESC, p.id DESC",
        (vid, start, nxt))
    by_method = {m: ZERO for m in METHODS}
    for r in rows:
        by_method[r["method"]] += r["amount"]
    custs = db.query_all(
        f"SELECT c.id, c.name, c.status, ({BALANCE_SQL}) AS balance FROM customers c "
        "WHERE c.vendor_id=%s ORDER BY c.name", (vid,))
    return render_template("payments.html", payments=rows, customers=custs, month=ym,
                           month_label=start.strftime("%B %Y"), by_method=by_method,
                           total=sum(by_method.values(), ZERO))


@app.route("/payments/<int:pid>/delete", methods=["POST"])
@login_required
def payment_delete(pid):
    _, n = db.execute("DELETE FROM payments WHERE id=%s AND vendor_id=%s", (pid, g.vendor["id"]))
    if not n:
        abort(404)
    flash("Payment removed.", "success")
    _, _, ym = month_bounds(request.form.get("month"))
    return redirect(url_for("payments", month=ym))


# --------------------------------------------------------------------------
# Inventory / milk stock
# --------------------------------------------------------------------------

@app.route("/inventory")
@login_required
def inventory():
    vid = g.vendor["id"]
    entries = db.query_all(
        "SELECT id, milk_type, entry_date, litres, note FROM stock_entries WHERE vendor_id=%s "
        "ORDER BY entry_date DESC, id DESC LIMIT 20", (vid,))
    return render_template("inventory.html", levels=stock_levels(vid), entries=entries)


@app.route("/inventory/add", methods=["POST"])
@login_required
def inventory_add():
    f = request.form
    milk_type = f.get("milk_type", "")
    action = f.get("action", "add")
    litres = dec(f.get("litres", ""), Decimal("0.01"), Decimal("100000"))
    entry_date = parse_date(f.get("entry_date"))
    if milk_type not in MILK_TYPES or action not in ("add", "remove") or litres is None:
        flash("Choose the milk type and enter litres greater than 0.", "error")
    elif entry_date > date.today():
        flash("Date cannot be in the future.", "error")
    else:
        signed = litres if action == "add" else -litres
        db.execute("INSERT INTO stock_entries (vendor_id,milk_type,entry_date,litres,note) "
                   "VALUES (%s,%s,%s,%s,%s)",
                   (g.vendor["id"], milk_type, entry_date, signed, f.get("note", "").strip()[:255] or None))
        flash(("Added " if action == "add" else "Removed ") + f"{qty_filter(litres)} L of {milk_type} milk.",
              "success")
    return redirect(url_for("inventory"))


@app.route("/inventory/limits", methods=["POST"])
@login_required
def inventory_limits():
    new = {}
    for mt in MILK_TYPES:
        v = dec(request.form.get(f"limit_{mt}", ""), ZERO, Decimal("100000"))
        if v is None:
            flash("Low-stock limits must be numbers (0 or more).", "error")
            return redirect(url_for("inventory"))
        new[mt] = v
    for mt, v in new.items():
        db.execute("INSERT INTO stock_settings (vendor_id, milk_type, low_limit) VALUES (%s,%s,%s) "
                   "ON DUPLICATE KEY UPDATE low_limit=VALUES(low_limit)", (g.vendor["id"], mt, v))
    flash("Low-stock limits saved.", "success")
    return redirect(url_for("inventory"))


@app.route("/inventory/<int:eid>/delete", methods=["POST"])
@login_required
def inventory_delete(eid):
    _, n = db.execute("DELETE FROM stock_entries WHERE id=%s AND vendor_id=%s", (eid, g.vendor["id"]))
    if not n:
        abort(404)
    flash("Stock entry removed.", "success")
    return redirect(url_for("inventory"))


# --------------------------------------------------------------------------

if __name__ == "__main__":
    try:
        db.init_schema()
        _schema_ready = True
    except mysql.connector.Error as exc:
        print("\nCould not connect to MySQL:", exc)
        print("Check that MySQL is running and that DB_USER / DB_PASSWORD in your .env file are right.")
        sys.exit(1)
    app.run(debug=os.getenv("FLASK_DEBUG") == "1")
