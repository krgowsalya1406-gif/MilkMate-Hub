"""End-to-end test of every MilkMate page against a REAL MySQL database.

Run it against a spare/test database (it creates its own vendors and does not
delete anything). Uses the same DB_* settings as the app, e.g.:

    set DB_NAME=milkmate_test      (Windows)
    export DB_NAME=milkmate_test   (Mac/Linux)
    python tests/test_app.py
"""
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as milkmate  # noqa: E402
import database as db  # noqa: E402

results = []


def check(name, condition, detail=""):
    results.append((bool(condition), name, detail))
    print(("PASS  " if condition else "FAIL  ") + name + ("" if condition else f"   <-- {detail}"))


def post(client, url, data=None, **kw):
    with client.session_transaction() as s:
        s.setdefault("_csrf", "test-token")
        token = s["_csrf"]
    data = dict(data or {})
    data["csrf_token"] = token
    return client.post(url, data=data, **kw)


def text(resp):
    return resp.get_data(as_text=True)


def first_id(sql, params=()):
    with milkmate.app.app_context():
        return db.query_one(sql, params)["id"]


def main():
    app = milkmate.app
    app.config["TESTING"] = False  # keep real error handlers on
    today = date.today()
    this_first = date(today.year, today.month, 1)
    prev_last = this_first - timedelta(days=1)
    p1 = date(prev_last.year, prev_last.month, 1)
    p2 = p1 + timedelta(days=1)
    c1 = this_first
    c2 = today
    ym_now, ym_prev = f"{c1:%Y-%m}", f"{p1:%Y-%m}"
    email = f"vendor_{secrets.token_hex(4)}@example.com"
    email2 = f"vendor_{secrets.token_hex(4)}@example.com"
    pw = secrets.token_urlsafe(12)

    c = app.test_client()

    # ---------- public pages & protection ----------
    print("\n== Public pages and protection ==")
    for url in ("/", "/login", "/register"):
        r = c.get(url)
        check(f"GET {url} -> 200", r.status_code == 200, r.status_code)
    check("login form has CSRF token", 'name="csrf_token"' in text(c.get("/login")))
    check("CSS file is served", c.get("/static/css/style.css").status_code == 200)
    check("JS file is served", c.get("/static/js/main.js").status_code == 200)
    for url in ("/dashboard", "/customers", "/deliveries", "/billing", "/payments", "/inventory",
                "/customers/new", "/billing/1/pdf"):
        r = c.get(url)
        check(f"{url} redirects to login when logged out",
              r.status_code == 302 and "/login" in r.headers["Location"], r.status_code)
    r = c.post("/login", data={"email": "a@b.co", "password": "x"})
    check("POST without CSRF token is rejected (400)", r.status_code == 400, r.status_code)
    check("unknown page -> 404", c.get("/nope").status_code == 404)

    # ---------- register / login / logout ----------
    print("\n== Register, login, logout ==")
    base = {"owner_name": "Ravi Kumar", "shop_name": "Ravi Dairy", "phone": "9876543210",
            "email": email, "password": pw, "confirm": pw}
    r = post(c, "/register", {**base, "password": "short", "confirm": "short"})
    check("register: short password rejected", r.status_code == 200 and "at least 8" in text(r))
    r = post(c, "/register", {**base, "confirm": "different-pass"})
    check("register: mismatched passwords rejected", "do not match" in text(r))
    r = post(c, "/register", {**base, "email": "not-an-email"})
    check("register: bad email rejected", "valid email" in text(r))
    r = post(c, "/register", {**base, "phone": "abc"})
    check("register: bad phone rejected", "valid phone" in text(r))
    r = post(c, "/register", base, follow_redirects=True)
    check("register: valid account created", "Account created" in text(r), text(r)[:200])
    r = post(c, "/register", base)
    check("register: duplicate email rejected", "already exists" in text(r))
    with app.app_context():
        row = db.query_one("SELECT password_hash FROM vendors WHERE email=%s", (email,))
    check("password is stored hashed (not plain text)", row and pw not in row["password_hash"]
          and row["password_hash"].startswith(("scrypt:", "pbkdf2:")))
    r = post(c, "/login", {"email": email, "password": "wrong-password"})
    check("login: wrong password rejected", "Wrong email or password" in text(r))
    r = post(c, "/login", {"email": email, "password": pw})
    check("login: correct password -> redirect to dashboard",
          r.status_code == 302 and r.headers["Location"].endswith("/dashboard"), r.status_code)

    # ---------- customers ----------
    print("\n== Customers: add / edit / search / delete ==")
    r = c.get("/dashboard")
    check("dashboard loads when logged in", r.status_code == 200 and "Dashboard" in text(r))
    check("dashboard (empty) shows zero totals", "No payments recorded yet" in text(r))
    check("GET /customers (empty)", c.get("/customers").status_code == 200 and "No customers yet" in text(c.get("/customers")))
    check("GET /customers/new", c.get("/customers/new").status_code == 200)
    r = post(c, "/customers/new", {"name": "", "rate_per_litre": "50"})
    check("add customer: empty name rejected", "name is required" in text(r))
    r = post(c, "/customers/new", {"name": "X", "rate_per_litre": "abc", "milk_type": "cow"})
    check("add customer: bad rate rejected", "Rate per litre is not a valid number" in text(r))
    r = post(c, "/customers/new", {"name": "X", "rate_per_litre": "NaN", "milk_type": "cow"})
    check("add customer: NaN rate rejected", "not a valid number" in text(r))
    r = post(c, "/customers/new", {"name": "X", "rate_per_litre": "50", "milk_type": "goat"})
    check("add customer: bad milk type rejected", "cow or buffalo" in text(r))

    def add_customer(**kw):
        d = {"name": "", "phone": "", "address": "", "milk_type": "cow", "morning_qty": "0",
             "evening_qty": "0", "rate_per_litre": "50", "opening_balance": "0", "status": "active"}
        d.update(kw)
        return post(c, "/customers/new", d, follow_redirects=True)

    r = add_customer(name="Anand", phone="9000000001", address="12 Main Road", morning_qty="2",
                     rate_per_litre="50", opening_balance="100")
    check("add customer A (Anand)", "Customer Anand added" in text(r))
    r = add_customer(name="Bala", phone="9000000002", address="5 Temple Street", milk_type="buffalo",
                     morning_qty="1", evening_qty="1.5", rate_per_litre="70")
    check("add customer B (Bala)", "Customer Bala added" in text(r))
    r = add_customer(name="Chitra Old", phone="9000000003", status="inactive", morning_qty="1")
    check("add customer C (inactive)", "added" in text(r))
    r = add_customer(name="<script>alert(1)</script>", phone="")
    check("XSS: script in name is escaped on list", "<script>alert(1)</script>" not in text(c.get("/customers"))
          and "&lt;script&gt;" in text(c.get("/customers")))
    xss_id = first_id("SELECT id FROM customers WHERE name LIKE '<script>%' ORDER BY id DESC LIMIT 1")
    r = post(c, f"/customers/{xss_id}/delete", follow_redirects=True)
    check("delete customer with no records works", "deleted" in text(r))

    A = first_id("SELECT id FROM customers WHERE name='Anand' ORDER BY id DESC LIMIT 1")
    B = first_id("SELECT id FROM customers WHERE name='Bala' ORDER BY id DESC LIMIT 1")
    Cc = first_id("SELECT id FROM customers WHERE name='Chitra Old' ORDER BY id DESC LIMIT 1")

    page = text(c.get("/customers"))
    check("list shows all 3 customers", all(n in page for n in ("Anand", "Bala", "Chitra Old")))
    check("search by name", "<b>Anand</b>" in text(c.get("/customers?q=anan")) and "<b>Bala</b>" not in text(c.get("/customers?q=anan")))
    check("search by phone", "<b>Bala</b>" in text(c.get("/customers?q=9000000002")) and "<b>Anand</b>" not in text(c.get("/customers?q=9000000002")))
    check("search by address", "<b>Bala</b>" in text(c.get("/customers?q=Temple")) and "<b>Anand</b>" not in text(c.get("/customers?q=Temple")))
    check("search with no match", "No customers match" in text(c.get("/customers?q=zzzzqq")))
    check("search: % is not a wildcard", "No customers match" in text(c.get("/customers?q=%25")))
    check("search: SQL injection text is harmless",
          c.get("/customers?q=%27%20OR%201%3D1%20--").status_code == 200
          and "Anand" not in text(c.get("/customers?q=%27%20OR%201%3D1%20--")))
    check("filter status=inactive", "Chitra Old" in text(c.get("/customers?status=inactive"))
          and "Anand" not in text(c.get("/customers?status=inactive")))

    r = c.get(f"/customers/{A}/edit")
    check("GET edit page shows existing values", r.status_code == 200 and 'value="Anand"' in text(r))
    r = post(c, f"/customers/{A}/edit", {"name": "Anand K", "phone": "9000000001", "address": "12 Main Road",
             "milk_type": "cow", "morning_qty": "2", "evening_qty": "0", "rate_per_litre": "50",
             "opening_balance": "100", "status": "active"}, follow_redirects=True)
    check("edit customer saves", "Customer updated" in text(r) and "Anand K" in text(r))
    r = post(c, f"/customers/{A}/edit", {"name": "", "rate_per_litre": "50"})
    check("edit customer: validation error keeps form", r.status_code == 200 and "name is required" in text(r))
    check("edit non-existent customer -> 404", c.get("/customers/999999/edit").status_code == 404)
    post(c, f"/customers/{A}/edit", {"name": "Anand", "phone": "9000000001", "address": "12 Main Road",
         "milk_type": "cow", "morning_qty": "2", "evening_qty": "0", "rate_per_litre": "50",
         "opening_balance": "100", "status": "active"})

    # ---------- stock (before deliveries) ----------
    print("\n== Stock ==")
    check("GET /inventory (empty)", c.get("/inventory").status_code == 200)
    r = post(c, "/inventory/add", {"milk_type": "cow", "action": "add", "litres": "30",
                                   "entry_date": p1.isoformat(), "note": "opening stock"}, follow_redirects=True)
    check("add cow stock 30 L", "Added 30 L of cow" in text(r))
    r = post(c, "/inventory/add", {"milk_type": "buffalo", "action": "add", "litres": "10",
                                   "entry_date": p1.isoformat()}, follow_redirects=True)
    check("add buffalo stock 10 L", "Added 10 L of buffalo" in text(r))
    r = post(c, "/inventory/add", {"milk_type": "cow", "action": "add", "litres": "-5",
                                   "entry_date": p1.isoformat()}, follow_redirects=True)
    check("negative litres rejected", "greater than 0" in text(r))
    r = post(c, "/inventory/add", {"milk_type": "cow", "action": "add", "litres": "5",
                                   "entry_date": (today + timedelta(days=3)).isoformat()}, follow_redirects=True)
    check("future-dated stock rejected", "future" in text(r))

    # ---------- deliveries ----------
    print("\n== Deliveries ==")
    r = c.get(f"/deliveries?date={p1}&shift=morning")
    check("GET deliveries page", r.status_code == 200 and "Anand" in text(r) and "Bala" in text(r))
    check("inactive customer without record hidden", "Chitra Old" not in text(r))
    check("evening sheet hides customers with 0 default", "Anand" not in text(c.get(f"/deliveries?date={p1}&shift=evening")))
    check("'show all' reveals them", "Anand" in text(c.get(f"/deliveries?date={p1}&shift=evening&all=1")))
    check("garbage date/shift falls back safely", c.get("/deliveries?date=zzz&shift=night").status_code == 200)

    def save_deliv(day, shift, fields):
        data = {"date": day.isoformat(), "shift": shift}
        data.update(fields)
        return post(c, "/deliveries", data, follow_redirects=True)

    r = save_deliv(p1, "morning", {f"qty_{A}": "2", f"status_{A}": "delivered", f"qty_{B}": "1", f"status_{B}": "delivered"})
    check("save p1 morning", "Saved 2 morning" in text(r), text(r)[:300])
    r = save_deliv(p1, "evening", {f"qty_{B}": "1.5", f"status_{B}": "delivered", f"qty_{A}": "0", f"status_{A}": "delivered"})
    check("save p1 evening (A with 0 creates nothing)", "Saved 1 evening" in text(r))
    r = save_deliv(p2, "morning", {f"qty_{A}": "2", f"status_{A}": "delivered"})
    check("save p2 morning", "Saved 1 morning" in text(r))
    r = save_deliv(c1, "morning", {f"qty_{A}": "2", f"status_{A}": "delivered", f"qty_{B}": "1", f"status_{B}": "delivered"})
    check("save c1 morning", "Saved 2 morning" in text(r))
    r = save_deliv(c1, "evening", {f"qty_{B}": "1.5", f"status_{B}": "delivered"})
    check("save c1 evening", "Saved 1 evening" in text(r))
    if c2 != c1:
        r = save_deliv(c2, "morning", {f"qty_{A}": "2", f"status_{A}": "missed", f"qty_{B}": "1", f"status_{B}": "delivered"})
        check("save today morning (A missed, B delivered)", "Saved 2 morning" in text(r))
        r = save_deliv(c2, "morning", {f"qty_{A}": "2", f"status_{A}": "missed", f"qty_{B}": "1", f"status_{B}": "delivered"})
        with app.app_context():
            n = db.query_one("SELECT COUNT(*) AS n FROM deliveries WHERE customer_id=%s AND delivery_date=%s", (B, c2))["n"]
        check("re-saving the same sheet updates, never duplicates", n == 1, n)
        with app.app_context():
            q = db.query_one("SELECT quantity, status FROM deliveries WHERE customer_id=%s AND delivery_date=%s", (A, c2))
        check("missed delivery stored with 0 litres", q and q["quantity"] == 0 and q["status"] == "missed", q)
    r = save_deliv(today + timedelta(days=2), "morning", {f"qty_{A}": "2", f"status_{A}": "delivered"})
    check("future-date delivery rejected", "future date" in text(r))
    r = save_deliv(p1, "morning", {f"qty_{A}": "abc", f"status_{A}": "delivered"})
    check("bad quantity is skipped, not crashed", "bad quantity" in text(r))
    r = c.get(f"/deliveries?date={p1}&shift=morning")
    check("saved rows show 'Saved' badge", "Saved" in text(r))

    # ---------- payments ----------
    print("\n== Payments ==")
    check("GET /payments", c.get("/payments").status_code == 200)
    r = post(c, "/payments", {"customer_id": str(A), "amount": "150", "method": "cash", "paid_on": p2.isoformat()}, follow_redirects=True)
    check("record cash payment (prev month)", "Recorded" in text(r) and "CASH" in text(r))
    r = post(c, "/payments", {"customer_id": str(A), "amount": "40", "method": "upi", "paid_on": c1.isoformat(), "note": "ref 123"}, follow_redirects=True)
    check("record UPI payment (this month)", "Recorded" in text(r))
    r = post(c, "/payments", {"customer_id": str(B), "amount": "20", "method": "online", "paid_on": c1.isoformat()}, follow_redirects=True)
    check("record online payment", "Recorded" in text(r))
    r = post(c, "/payments", {"customer_id": str(A), "amount": "0", "method": "cash", "paid_on": c1.isoformat()}, follow_redirects=True)
    check("zero amount rejected", "greater than 0" in text(r))
    r = post(c, "/payments", {"customer_id": str(A), "amount": "10", "method": "bitcoin", "paid_on": c1.isoformat()}, follow_redirects=True)
    check("unknown method rejected", "Cash, UPI or Online" in text(r))
    r = post(c, "/payments", {"customer_id": "", "amount": "10", "method": "cash", "paid_on": c1.isoformat()}, follow_redirects=True)
    check("missing customer rejected", "Choose a customer" in text(r))
    r = post(c, "/payments", {"customer_id": str(A), "amount": "10", "method": "cash", "paid_on": (today + timedelta(days=1)).isoformat()}, follow_redirects=True)
    check("future payment date rejected", "future" in text(r))
    page = text(c.get(f"/payments?month={ym_now}"))
    check("payments page lists this month's UPI + online", "UPI" in page and "ONLINE" in page and "ref 123" in page)
    check("payments page totals by method (cash/UPI/online cards)", "\u20b940.00" in page and "\u20b920.00" in page and "\u20b960.00" in page)
    check("payments: bad month param falls back", c.get("/payments?month=garbage").status_code == 200)
    pay_B = first_id("SELECT id FROM payments WHERE customer_id=%s AND method='online' ORDER BY id DESC LIMIT 1", (B,))
    r = post(c, f"/payments/{pay_B}/delete", {"month": ym_now}, follow_redirects=True)
    check("remove a payment", "Payment removed" in text(r))
    check("remove missing payment -> 404", post(c, "/payments/999999/delete").status_code == 404)

    # ---------- billing ----------
    print("\n== Billing (numbers checked against hand calculation) ==")
    check("GET /billing", c.get(f"/billing?month={ym_now}").status_code == 200)

    def bill_of(cid, ym):
        with app.app_context():
            start, nxt, _ = milkmate.month_bounds(ym)
            row = db.query_all(milkmate.BILL_SQL.format(extra="AND c.id=%(cid)s"),
                               {"vid": vendor_id, "start": start, "next": nxt, "cid": cid})[0]
            return milkmate.finish_bill(row)

    with app.app_context():
        vendor_id = db.query_one("SELECT id FROM vendors WHERE email=%s", (email,))["id"]

    a_now = bill_of(A, ym_now)
    check("A this month: previous balance = 100 opening + 200 - 150 paid = 150", a_now["previous_balance"] == D("150"), a_now["previous_balance"])
    check("A this month: milk amount 100", a_now["milk_amount"] == D("100"), a_now["milk_amount"])
    check("A this month: total 250, paid 40, due 210", (a_now["total"], a_now["paid"], a_now["due"]) == (D("250"), D("40"), D("210")), a_now)
    check("A this month: status partly paid", a_now["state"] == "partial", a_now["state"])
    a_prev = bill_of(A, ym_prev)
    check("A last month: prev 100, milk 200, paid 150, due 150",
          (a_prev["previous_balance"], a_prev["milk_amount"], a_prev["paid"], a_prev["due"]) == (D("100"), D("200"), D("150"), D("150")), a_prev)
    b_now = bill_of(B, ym_now)
    exp_b_milk = D("175") + (D("70") if c2 != c1 else D("0"))
    check("B this month: previous 175 (+ removed 20 payment is gone), milk %s" % exp_b_milk,
          (b_now["previous_balance"], b_now["milk_amount"], b_now["paid"]) == (D("175"), exp_b_milk, D("0")), b_now)
    check("B this month: due = 175 + milk", b_now["due"] == D("175") + exp_b_milk, b_now["due"])

    page = text(c.get(f"/billing?month={ym_now}"))
    check("billing list shows A's due \u20b9210.00", "\u20b9210.00" in page)
    check("billing list has PDF links", "/pdf?month=" in page)
    page = text(c.get(f"/billing/{A}?month={ym_now}"))
    check("bill detail page (A) shows previous balance, total and due",
          "\u20b9150.00" in page and "\u20b9250.00" in page and "\u20b9210.00" in page and "Daily deliveries" in page)
    check("bill detail: bad month falls back", c.get(f"/billing/{A}?month=xx").status_code == 200)
    check("bill detail: unknown customer 404", c.get("/billing/999999").status_code == 404)

    r = c.get(f"/billing/{A}/pdf?month={ym_now}")
    check("PDF download works (application/pdf, %PDF header)",
          r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:5] == b"%PDF-", (r.status_code, r.mimetype))
    check("PDF is sent as an attachment with a safe file name",
          "attachment" in r.headers.get("Content-Disposition", "") and ".pdf" in r.headers.get("Content-Disposition", ""),
          r.headers.get("Content-Disposition"))
    if shutil.which("pdftotext"):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(r.data)
        out = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, text=True).stdout
        os.unlink(f.name)
        check("PDF text contains customer, previous balance 150.00, total 250.00, due 210.00",
              all(s in out for s in ("Anand", "150.00", "250.00", "210.00", "Ravi Dairy")), out[:500])
    else:
        print("SKIP  PDF text check (pdftotext not installed here)")
    check("PDF for unknown customer 404", c.get("/billing/999999/pdf").status_code == 404)

    # rate change must not change old bills
    post(c, f"/customers/{A}/edit", {"name": "Anand", "phone": "9000000001", "address": "12 Main Road",
         "milk_type": "cow", "morning_qty": "2", "evening_qty": "0", "rate_per_litre": "60",
         "opening_balance": "100", "status": "active"})
    check("changing a rate does not change already-recorded deliveries", bill_of(A, ym_now)["milk_amount"] == D("100"))
    save_deliv(c1, "evening", {f"qty_{A}": "1", f"status_{A}": "delivered", "all": "1"})
    check("new delivery uses the new rate (100 + 1 L x 60 = 160)", bill_of(A, ym_now)["milk_amount"] == D("160"), bill_of(A, ym_now)["milk_amount"])

    # ---------- stock levels after deliveries ----------
    print("\n== Stock levels and low-stock alerts ==")
    with app.app_context():
        lv = {s["milk_type"]: s for s in milkmate.stock_levels(vendor_id)}
    # cow delivered: A p1 2 + p2 2 + c1 2 + c1 evening 1 = 7 -> 30-7 = 23 ; buffalo: B p1 2.5 + c1 2.5 (+1 today)
    exp_buff_sold = D("5") + (D("1") if c2 != c1 else D("0"))
    check("cow stock = 30 - 7 delivered = 23", lv["cow"]["in_stock"] == D("23"), lv["cow"]["in_stock"])
    check("buffalo stock = 10 - %s delivered" % exp_buff_sold, lv["buffalo"]["in_stock"] == D("10") - exp_buff_sold, lv["buffalo"]["in_stock"])
    check("buffalo is flagged low (default limit 20), cow (23 L) is not", lv["buffalo"]["low"] and not lv["cow"]["low"])
    page = text(c.get("/dashboard"))
    check("dashboard shows low-stock alert for buffalo only", "Low stock" in page and "Buffalo milk has" in page and "Cow milk has" not in page)
    page = text(c.get("/inventory"))
    check("inventory page shows low stock badge + alert", "Low stock alert" in page and "Low stock" in page)
    r = post(c, "/inventory/limits", {"limit_cow": "25", "limit_buffalo": "5"}, follow_redirects=True)
    check("save low-stock limits", "limits saved" in text(r))
    page = text(c.get("/dashboard"))
    check("after raising cow limit to 25: cow alert appears", "Cow milk has" in page)
    r = post(c, "/inventory/limits", {"limit_cow": "x", "limit_buffalo": "5"}, follow_redirects=True)
    check("bad limit rejected", "must be numbers" in text(r))
    r = post(c, "/inventory/add", {"milk_type": "cow", "action": "remove", "litres": "3", "entry_date": today.isoformat(), "note": "spoiled"}, follow_redirects=True)
    check("remove (spoilage) stock entry", "Removed 3 L" in text(r))
    page = text(c.get("/inventory"))
    check("inventory lists recent entries incl. spoilage", "spoiled" in page and "opening stock" in page)
    eid = first_id("SELECT id FROM stock_entries WHERE note='spoiled' ORDER BY id DESC LIMIT 1")
    r = post(c, f"/inventory/{eid}/delete", follow_redirects=True)
    check("delete stock entry", "Stock entry removed" in text(r))

    # ---------- dashboard totals ----------
    print("\n== Dashboard real totals ==")
    page = text(c.get("/dashboard"))
    with app.app_context():
        tot = db.query_one("SELECT COUNT(*) n, SUM(status='active') a FROM customers WHERE vendor_id=%s", (vendor_id,))
        sales = db.query_one("SELECT COALESCE(SUM(ROUND(quantity*rate,2)),0) s FROM deliveries WHERE vendor_id=%s AND status='delivered' AND delivery_date>=%s", (vendor_id, c1))["s"]
    check("dashboard: 2 active customers of 3", tot["a"] == 2 and tot["n"] == 3 and "3 in total" in page)
    check(f"dashboard: month sales equal DB sum ({sales})", milkmate.money_filter(sales) in page, milkmate.money_filter(sales))
    check("dashboard: collected this month = 40 (UPI; online one was removed)", "Collected: \u20b940.00" in page)
    # pending = A due + B due
    pend = bill_of(A, ym_now)["due"] + bill_of(B, ym_now)["due"]
    check(f"dashboard: pending payments = {pend}", milkmate.money_filter(pend) in page, page[page.find("Pending"):page.find("Pending") + 200])
    check("dashboard: recent payments listed", "Anand" in page and "UPI" in page)

    # ---------- delete rules ----------
    print("\n== Delete rules ==")
    r = post(c, f"/customers/{A}/delete", follow_redirects=True)
    check("customer with records is NOT deleted (set inactive instead)", "were not deleted" in text(r) or "not deleted" in text(r))
    r = post(c, f"/customers/{Cc}/delete", follow_redirects=True)
    check("customer with no records deleted", "deleted" in text(r))
    check("deleted customer gone", "Chitra Old" not in text(c.get("/customers")))

    # ---------- second vendor isolation ----------
    print("\n== Data isolation between vendors ==")
    c2c = app.test_client()
    post(c2c, "/register", {**base, "email": email2, "shop_name": "Other Dairy"}, follow_redirects=True)
    post(c2c, "/login", {"email": email2, "password": pw})
    check("vendor 2 dashboard works", c2c.get("/dashboard").status_code == 200)
    check("vendor 2 sees none of vendor 1's customers", "Anand" not in text(c2c.get("/customers")))
    check("vendor 2 cannot open vendor 1 customer (404)", c2c.get(f"/customers/{A}/edit").status_code == 404)
    check("vendor 2 cannot delete vendor 1 customer (404)", post(c2c, f"/customers/{A}/delete").status_code == 404)
    check("vendor 2 cannot see vendor 1 bill (404)", c2c.get(f"/billing/{A}").status_code == 404)
    check("vendor 2 cannot get vendor 1 PDF (404)", c2c.get(f"/billing/{A}/pdf").status_code == 404)
    pay_A = first_id("SELECT id FROM payments WHERE customer_id=%s ORDER BY id DESC LIMIT 1", (A,))
    check("vendor 2 cannot delete vendor 1 payment (404)", post(c2c, f"/payments/{pay_A}/delete").status_code == 404)
    r = post(c2c, "/payments", {"customer_id": str(A), "amount": "10", "method": "cash", "paid_on": today.isoformat()}, follow_redirects=True)
    check("vendor 2 cannot record payment for vendor 1 customer", "Choose a customer" in text(r))
    r = post(c2c, "/deliveries", {"date": today.isoformat(), "shift": "morning", f"qty_{A}": "5"}, follow_redirects=True)
    with app.app_context():
        n = db.query_one("SELECT COUNT(*) n FROM deliveries WHERE customer_id=%s AND quantity=5", (A,))["n"]
    check("vendor 2 cannot write deliveries for vendor 1 customer", n == 0, n)
    check("vendor 2 stock is separate (no stock)", "No stock entries yet" in text(c2c.get("/inventory")))

    # ---------- logout ----------
    print("\n== Logout ==")
    r = c.get("/logout")
    check("logout via GET not allowed (405)", r.status_code == 405, r.status_code)
    r = post(c, "/logout", follow_redirects=True)
    check("logout via POST works", "logged out" in text(r))
    r = c.get("/dashboard")
    check("after logout dashboard needs login again", r.status_code == 302 and "/login" in r.headers["Location"])

    failed = [r for r in results if not r[0]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed, {len(results)} checks")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
