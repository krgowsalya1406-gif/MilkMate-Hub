# 🥛 MilkMate – Milk Vendor Management

A simple website for milk vendors to manage customers, daily deliveries, monthly bills, payments and milk stock.

**Built with:** Python Flask · MySQL · HTML · CSS (plus a little JavaScript)

---

## Features (all working)

| # | Feature | What it does |
|---|---|---|
| 1 | **Vendor register / login / logout** | Each vendor has their own account. Passwords are stored hashed. Vendors only ever see their own data. |
| 2 | **Customers** | Add, edit, delete and search (name, phone or address). Set milk type (cow/buffalo), daily morning/evening litres, rate per litre and an opening balance. |
| 3 | **Morning & evening deliveries** | One sheet per date and shift. Quantities start from each customer's default; mark a delivery as *Missed* or change the litres for extra milk. |
| 4 | **Monthly bills** | Pick any month: milk amount, **previous balance carried forward**, payments received, balance due. View online, **download as PDF** or print. |
| 5 | **Payments** | Record **Cash, UPI or Online** payments, see monthly totals per method, remove mistakes. |
| 6 | **Milk stock + low-stock alerts** | Add purchases (or remove spoiled milk) for cow and buffalo milk. Stock goes down automatically when deliveries are saved. Alerts appear on the dashboard and stock page when stock is at or below your limit. |
| 7 | **Dashboard** | Real totals: active customers, today's deliveries and litres, this month's sales and collections, pending payments, recent payments, low-stock alerts. |
| 8 | **Green, mobile-friendly design** | Sidebar on desktop, menu button on phones, tables become cards on small screens. |

Notes on how it behaves:
- A customer who already has deliveries or payments **cannot be deleted** (that would erase bills). Set them to *Inactive* instead.
- Changing a customer's rate only affects **future** deliveries; old bills stay unchanged.
- You cannot record deliveries or payments for a future date.

---

## Run it (simple steps)

**You need:** Python 3.9+ and MySQL 8 (or newer) running on your computer.

1. **Open a terminal in the project folder** and create a virtual environment:
   ```
   python -m venv venv
   ```
   Activate it — Windows: `venv\Scripts\activate` · Mac/Linux: `source venv/bin/activate`

2. **Install the packages:**
   ```
   pip install -r requirements.txt
   ```

3. **Create your settings file.** Copy `.env.example` to a new file named `.env` and fill it in:
   ```
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=<your MySQL password>
   DB_NAME=milkmate
   SECRET_KEY=<any long random text>
   ```
   Make a secret key with: `python -c "import secrets; print(secrets.token_hex(32))"`
   The `.env` file is ignored by git, so your password is never uploaded.

4. **Start the app:**
   ```
   python app.py
   ```
   The database `milkmate` and all tables are created automatically the first time.

5. **Open** http://127.0.0.1:5000 → click **Create vendor account** → log in.

Suggested first use: add customers → record today's deliveries → add milk stock → record a payment → open **Billing**.

### Run the automated test (optional)
Use a **separate test database** so your real data is untouched:
```
set DB_NAME=milkmate_test        (Windows)   |   export DB_NAME=milkmate_test   (Mac/Linux)
python tests/test_app.py
```

---

## Project structure

```text
MilkMate-Hub/
├── app.py            # all pages / routes
├── database.py       # MySQL connection + creates tables on first run
├── pdf_bill.py       # builds the bill PDF
├── schema.sql        # MySQL tables
├── requirements.txt
├── .env.example      # copy to .env (never commit .env)
├── templates/        # HTML pages
├── static/
│   ├── css/style.css
│   └── js/main.js
└── tests/test_app.py # end-to-end test
```

## Database tables

`vendors`, `customers`, `deliveries`, `payments`, `stock_entries`, `stock_settings`

Bills are not stored; they are calculated live from deliveries and payments, so they can never go out of date.

## Not built yet (ideas for later)

Customer portal, SMS/WhatsApp reminders, online payment gateway, charts, supplier/product management, dark mode, password reset, multiple staff roles.

---

Developed by **K.R. Gowsalya**
