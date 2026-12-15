venv# Smart QR-Based Restaurant Management System

Flask + SQLite + Bootstrap 5 + Chart.js. Admin dashboard for staff, mobile ordering website for customers (via table QR codes).

## Run (VS Code terminal)

```bash
# 1. open the extracted folder in VS Code, then open a terminal in it
python -m venv venv

# 2. activate it
#    Windows (PowerShell):  venv\Scripts\Activate.ps1      (or cmd: venv\Scripts\activate)
#    macOS / Linux:         source venv/bin/activate

# 3. install and start
pip install -r requirements.txt
python app.py
```

* Admin panel: http://127.0.0.1:5000/admin  — login **admin / admin123** (change it in Settings)
* The database (`instance/restaurant.db`) is created and seeded automatically on first run.
* Optional demo data for charts: `python seed_demo.py`
* Internet is needed in the browser for Bootstrap / Chart.js CDNs.

## Test QR ordering with a real phone
1. Connect the phone and the laptop to the **same Wi-Fi**.
2. Open **QR Code Management** — QR codes use your laptop's LAN IP automatically (shown on that page and in the terminal).
3. Scan a QR code → menu opens with that table selected. If Windows Firewall asks, allow Python on private networks.
4. For a deployed server, set **Settings → Public Base URL** (e.g. `https://myrestaurant.com`) and regenerate/print QR codes.

## Modules
Dashboard · Menu (image upload) · Tables + QR · Orders (6 statuses, customer sees live updates) · POS billing (GST, discount/offers, Cash/UPI/Card, print, downloadable invoice) · Payments (filter by date/status) · Analytics (daily/weekly/monthly, top items, categories, payment methods, table utilization, date filter) · Categories · Staff · Attendance · Offers · Settings · Login with hashed passwords, sessions and CSRF protection.

## Structure
```
app.py        admin routes, auth, CRUD, billing, analytics, QR
customer.py   customer pages + JSON API (menu, order, demo payment)
db.py         schema, helpers, seed data, GST/discount rules
templates/    admin pages (+ customer/)      static/  css + uploaded food images
seed_demo.py  optional demo orders           instance/  SQLite db + secret key (auto-created)
```

## Payments: demo vs production
Payments are a **demo workflow** — no real money moves. Customers can "pay" by UPI/Card (success or simulated failure) or choose Cash (pending until staff press *Received* in Payment Management). For real payments integrate a gateway (e.g. Razorpay or Stripe): create a gateway order on the server in `customer.py → pay_order`, open the gateway checkout on the customer page, and mark the payment `Success` only from the gateway's **verified webhook/signature** using your API keys.

## Production notes
Run with a WSGI server (`pip install waitress` → `waitress-serve --port 5000 app:app`), turn off `debug=True`, serve over HTTPS, change the admin password, and consider moving to PostgreSQL/MySQL for heavy traffic. Customer pages are public by design; order codes are random but add rate limiting if exposed to the internet.

#Commands To Run In VS Code
#cd "CafeTheGate#400"
#..\venv\Scripts\Activate.ps1
#python app.py