"""Database layer: schema, helpers, seed data and shared business rules."""
import os, random, secrets, sqlite3
from datetime import datetime, date, timedelta
from flask import g
from werkzeug.security import generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "instance", "restaurant.db")
STATUSES = ["New Order", "Preparing", "Ready", "Served", "Completed", "Cancelled"]
ACTIVE = ("New Order", "Preparing", "Ready", "Served")
METHODS = ["Cash", "UPI", "Card"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, icon TEXT DEFAULT '🍽️');
CREATE TABLE IF NOT EXISTS restaurant_tables(id INTEGER PRIMARY KEY, number INTEGER UNIQUE NOT NULL, capacity INTEGER DEFAULT 4, status TEXT DEFAULT 'Available');
CREATE TABLE IF NOT EXISTS menu_items(id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT, price REAL NOT NULL,
  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL, image TEXT, available INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL,
  table_id INTEGER REFERENCES restaurant_tables(id) ON DELETE SET NULL, table_number INTEGER,
  subtotal REAL, discount REAL DEFAULT 0, gst REAL DEFAULT 0, total REAL, offer_code TEXT, notes TEXT,
  status TEXT DEFAULT 'New Order', payment_status TEXT DEFAULT 'Pending', payment_method TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  item_id INTEGER, name TEXT, price REAL, qty INTEGER);
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  method TEXT, amount REAL, status TEXT, txn_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS staff(id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT, phone TEXT, email TEXT, join_date TEXT);
CREATE TABLE IF NOT EXISTS attendance(id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
  date TEXT NOT NULL, status TEXT NOT NULL, UNIQUE(staff_id, date));
CREATE TABLE IF NOT EXISTS offers(id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, title TEXT, discount_percent REAL, expiry_date TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

def close_db(e=None):
    d = g.pop("db", None)
    if d: d.close()

def q(sql, args=(), one=False):
    rows = get_db().execute(sql, args).fetchall()
    return (rows[0] if rows else None) if one else rows

def ex(sql, args=()):
    d = get_db(); cur = d.execute(sql, args); d.commit(); return cur.lastrowid

def now(): return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def settings():
    return {r["key"]: r["value"] for r in q("SELECT key,value FROM settings")}

def calc(subtotal, pct, gst_pct):
    """Returns (discount, gst, total). GST is charged on the discounted amount."""
    disc = round(subtotal * pct / 100, 2)
    gst = round((subtotal - disc) * gst_pct / 100, 2)
    return disc, gst, round(subtotal - disc + gst, 2)

def valid_offer(code):
    return q("SELECT * FROM offers WHERE code=? AND active=1 AND expiry_date>=?",
             ((code or "").strip().upper(), date.today().isoformat()), one=True)

def new_order_code():
    while True:
        c = "ORD-%s-%s" % (datetime.now().strftime("%y%m%d"), secrets.token_hex(2).upper())
        if not q("SELECT 1 FROM orders WHERE code=?", (c,), one=True): return c

def free_table(table_id):
    n = q("SELECT COUNT(*) FROM orders WHERE table_id=? AND status IN (?,?,?,?)", (table_id, *ACTIVE), one=True)[0]
    if n == 0: ex("UPDATE restaurant_tables SET status='Available' WHERE id=?", (table_id,))

def record_payment(order_id, method, status):
    """Create (or finish a pending) payment row and sync the order's payment status."""
    o = q("SELECT total FROM orders WHERE id=?", (order_id,), one=True)
    txn = "TXN" + secrets.token_hex(5).upper()
    p = q("SELECT id FROM payments WHERE order_id=? AND status='Pending'", (order_id,), one=True)
    if p: ex("UPDATE payments SET method=?,status=?,amount=? WHERE id=?", (method, status, o["total"], p["id"]))
    else: ex("INSERT INTO payments(order_id,method,amount,status,txn_id,created_at) VALUES(?,?,?,?,?,?)",
             (order_id, method, o["total"], status, txn, now()))
    ex("UPDATE orders SET payment_status=?,payment_method=? WHERE id=?",
       ({"Success": "Paid", "Failed": "Failed", "Pending": "Pending"}[status], method, order_id))

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH); con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM admins").fetchone(): seed(con)
    con.commit(); con.close()

def seed(con):
    con.execute("INSERT INTO admins(username,password_hash) VALUES(?,?)", ("admin", generate_password_hash("admin123")))
    for k, v in dict(restaurant_name="Spice Garden", tagline="Fresh • Fast • Delicious", address="12 MG Road, Satara",
                     phone="+91 90000 00000", gstin="27ABCDE1234F1Z5", gst_percent="5", currency="₹", base_url="").items():
        con.execute("INSERT INTO settings VALUES(?,?)", (k, v))
    cats = [("Starters", "🥗"), ("Main Course", "🍛"), ("Indian Food", "🍲"), ("Chinese", "🍜"),
            ("Pizza", "🍕"), ("Burgers", "🍔"), ("Beverages", "🥤"), ("Desserts", "🍰")]
    for c in cats: con.execute("INSERT INTO categories(name,icon) VALUES(?,?)", c)
    items = [("Paneer Tikka", "Char-grilled cottage cheese with spices", 220, 1), ("Veg Spring Rolls", "Crispy rolls with veggies", 160, 1),
             ("Dal Makhani", "Slow-cooked black lentils in butter", 240, 2), ("Paneer Butter Masala", "Creamy tomato gravy", 280, 2),
             ("Veg Biryani", "Fragrant basmati rice with vegetables", 250, 3), ("Masala Dosa", "Crispy dosa, potato filling", 140, 3),
             ("Veg Hakka Noodles", "Wok-tossed noodles", 190, 4), ("Veg Manchurian", "Fried veg balls in tangy sauce", 200, 4),
             ("Margherita Pizza", "Classic cheese and basil", 249, 5), ("Farmhouse Pizza", "Loaded with fresh veggies", 329, 5),
             ("Aloo Tikki Burger", "Crispy potato patty burger", 129, 6), ("Cheese Burger", "Double cheese, lettuce, tomato", 169, 6),
             ("Masala Chai", "Hot spiced tea", 40, 7), ("Cold Coffee", "Chilled creamy coffee", 120, 7), ("Fresh Lime Soda", "Sweet or salted", 80, 7),
             ("Gulab Jamun", "Warm milk dumplings in syrup", 90, 8), ("Chocolate Brownie", "Fudgy brownie", 150, 8)]
    for n, d, p, c in items: con.execute("INSERT INTO menu_items(name,description,price,category_id) VALUES(?,?,?,?)", (n, d, p, c))
    for i in range(1, 7): con.execute("INSERT INTO restaurant_tables(number,capacity) VALUES(?,?)", (i, 4 if i < 5 else 6))
    exp = (date.today() + timedelta(days=180)).isoformat()
    con.execute("INSERT INTO offers(code,title,discount_percent,expiry_date) VALUES('WELCOME10','Welcome offer',10,?)", (exp,))
    con.execute("INSERT INTO offers(code,title,discount_percent,expiry_date) VALUES('FEAST20','Feast offer',20,?)", (exp,))
    for s in [("Rohan Patil", "Manager"), ("Sneha Kulkarni", "Chef"), ("Amit Jadhav", "Waiter")]:
        con.execute("INSERT INTO staff(name,role,join_date) VALUES(?,?,?)", (*s, date.today().isoformat()))

def seed_demo_orders(n=40):
    con = sqlite3.connect(DB_PATH); con.row_factory = sqlite3.Row
    items = con.execute("SELECT * FROM menu_items").fetchall()
    tabs = con.execute("SELECT * FROM restaurant_tables").fetchall()
    gst = float(con.execute("SELECT value FROM settings WHERE key='gst_percent'").fetchone()[0])
    for _ in range(n):
        when = (datetime.now() - timedelta(days=random.randint(0, 13), hours=random.randint(0, 9), minutes=random.randint(0, 59))).strftime("%Y-%m-%d %H:%M:%S")
        pick = random.sample(items, random.randint(1, 4)); t = random.choice(tabs)
        lines = [(i, random.randint(1, 3)) for i in pick]
        sub = sum(i["price"] * qn for i, qn in lines); d, g_, tot = calc(sub, 0, gst)
        m = random.choice(METHODS); code = "DEMO-" + secrets.token_hex(3).upper()
        oid = con.execute("INSERT INTO orders(code,table_id,table_number,subtotal,discount,gst,total,status,payment_status,payment_method,created_at) VALUES(?,?,?,?,?,?,?,'Completed','Paid',?,?)",
                          (code, t["id"], t["number"], sub, d, g_, tot, m, when)).lastrowid
        for i, qn in lines: con.execute("INSERT INTO order_items(order_id,item_id,name,price,qty) VALUES(?,?,?,?,?)", (oid, i["id"], i["name"], i["price"], qn))
        con.execute("INSERT INTO payments(order_id,method,amount,status,txn_id,created_at) VALUES(?,?,?,'Success',?,?)", (oid, m, tot, "TXN" + secrets.token_hex(5).upper(), when))
    con.commit(); con.close()
