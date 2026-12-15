"""Smart QR Restaurant Management System - Flask app (admin side)."""
import io, os, secrets, socket, sqlite3, uuid
from datetime import date, timedelta
from functools import wraps
from flask import (Flask, render_template, request, redirect, url_for, session, flash,
                   jsonify, abort, send_file, make_response)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import HTTPException
from PIL import Image
import qrcode
import db as D
from db import q, ex
from customer import bp as customer_bp

app = Flask(__name__)
UPLOADS = os.path.join(D.BASE, "static", "uploads")
os.makedirs(UPLOADS, exist_ok=True)
D.init_db()
keyfile = os.path.join(D.BASE, "instance", "secret.key")
if not os.path.exists(keyfile):
    open(keyfile, "w").write(secrets.token_hex(32))
app.config.update(SECRET_KEY=open(keyfile).read(), MAX_CONTENT_LENGTH=6 * 1024 * 1024,
                  SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)
app.teardown_appcontext(D.close_db)
app.register_blueprint(customer_bp)

NAV = [("Dashboard", "/admin", "bi-speedometer2"), ("Menu Management", "/admin/menu", "bi-egg-fried"),
       ("Tables", "/admin/tables", "bi-grid-3x3-gap"), ("Orders", "/admin/orders", "bi-receipt"),
       ("Analytics", "/admin/analytics", "bi-bar-chart-line"), ("Categories", "/admin/categories", "bi-tags"),
       ("Staff Management", "/admin/staff", "bi-people"), ("Attendance", "/admin/attendance", "bi-calendar-check"),
       ("Payment Management", "/admin/payments", "bi-credit-card"), ("Offers & Discounts", "/admin/offers", "bi-percent"),
       ("QR Code Management", "/admin/qr", "bi-qr-code"), ("Settings", "/admin/settings", "bi-gear"),
       ("Logout", "/admin/logout", "bi-box-arrow-left")]

# ---------- security / helpers ----------
def csrf():
    if "csrf" not in session: session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

@app.before_request
def check_csrf():
    if request.method == "POST" and request.path.startswith("/admin"):
        tok = request.form.get("csrf_token") or request.headers.get("X-CSRF")
        if not tok or tok != session.get("csrf"): abort(400, "Security token missing or expired. Reload the page.")

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "admin" not in session: return redirect(url_for("login"))
        return f(*a, **k)
    return w

@app.context_processor
def inject():
    S = D.settings()
    return dict(S=S, NAV=NAV, csrf=csrf, STATUSES=D.STATUSES, METHODS=D.METHODS,
                money=lambda v: "%s%.2f" % (S.get("currency", "₹"), float(v or 0)))

@app.errorhandler(HTTPException)
def http_err(e):
    if request.path.startswith("/api"): return jsonify(error=e.description), e.code
    return render_template("error.html", code=e.code, msg=e.description), e.code

@app.errorhandler(Exception)
def any_err(e):
    app.logger.exception(e)
    if request.path.startswith("/api"): return jsonify(error="Server error"), 500
    return render_template("error.html", code=500, msg="Something went wrong."), 500

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(("10.255.255.255", 1)); return s.getsockname()[0]
    except Exception: return "127.0.0.1"
    finally: s.close()

def base_url():
    b = D.settings().get("base_url", "").strip()
    if b: return b.rstrip("/")
    if request.host.startswith(("localhost", "127.0.0.1")):
        return "http://%s:%s" % (lan_ip(), request.host.split(":")[-1] if ":" in request.host else 80)
    return request.host_url.rstrip("/")

def save_image(f):
    if f.filename.rsplit(".", 1)[-1].lower() not in {"png", "jpg", "jpeg", "webp", "gif"}: raise ValueError
    img = Image.open(f.stream).convert("RGB"); img.thumbnail((800, 800))
    name = uuid.uuid4().hex + ".jpg"; img.save(os.path.join(UPLOADS, name), "JPEG", quality=85); return name

def date_range(default_days):
    try:
        d2 = date.fromisoformat(request.args.get("to", "")); 
    except ValueError: d2 = date.today()
    try: d1 = date.fromisoformat(request.args.get("from", ""))
    except ValueError: d1 = d2 - timedelta(days=default_days)
    if d1 > d2: d1, d2 = d2, d1
    if (d2 - d1).days > 365: d1 = d2 - timedelta(days=365)
    return d1.isoformat(), d2.isoformat()

@app.route("/")
def home(): return render_template("home.html")

# ---------- auth ----------
@app.route("/admin/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM admins WHERE username=?", (request.form.get("username", "").strip(),), one=True)
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            session.clear(); session["admin"] = u["id"]; session["csrf"] = secrets.token_hex(16)
            return redirect(url_for("dashboard"))
        flash("Invalid username or password", "danger")
    return render_template("login.html")

@app.route("/admin/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

# ---------- dashboard & analytics ----------
def analytics(d1, d2):
    r = (d1, d2); rev = "FROM orders WHERE payment_status='Paid' AND date(created_at) BETWEEN ? AND ?"
    have = {x["d"]: x for x in q("SELECT date(created_at) d,SUM(total) rev,COUNT(*) n " + rev + " GROUP BY d", r)}
    days, cur = [], date.fromisoformat(d1)
    while cur <= date.fromisoformat(d2):
        k = cur.isoformat(); days.append(dict(d=k, rev=round(have[k]["rev"], 2) if k in have else 0, n=have[k]["n"] if k in have else 0)); cur += timedelta(1)
    grp = lambda fmt: [dict(k=x["k"], rev=round(x["rev"], 2)) for x in q("SELECT strftime('%s',created_at) k,SUM(total) rev " % fmt + rev + " GROUP BY k ORDER BY k", r)]
    j = "FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.status!='Cancelled' AND date(o.created_at) BETWEEN ? AND ?"
    tot = q("SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN payment_status='Paid' THEN total END),0) rev FROM orders WHERE status!='Cancelled' AND date(created_at) BETWEEN ? AND ?", r, one=True)
    return dict(days=days, weekly=grp("%Y-W%W"), monthly=grp("%Y-%m"), orders=tot["n"], revenue=round(tot["rev"], 2),
        top_items=[dict(k=x["name"], v=x["s"]) for x in q("SELECT oi.name,SUM(oi.qty) s " + j + " GROUP BY oi.name ORDER BY s DESC LIMIT 8", r)],
        categories=[dict(k=x["c"], v=x["s"]) for x in q("SELECT COALESCE(c.name,'Other') c,SUM(oi.qty) s " + j.replace("WHERE", "LEFT JOIN menu_items m ON m.id=oi.item_id LEFT JOIN categories c ON c.id=m.category_id WHERE") + " GROUP BY c ORDER BY s DESC", r)],
        methods=[dict(k=x["method"], v=x["n"], amt=round(x["a"], 2)) for x in q("SELECT method,COUNT(*) n,SUM(amount) a FROM payments WHERE status='Success' AND date(created_at) BETWEEN ? AND ? GROUP BY method", r)],
        tables=[dict(k="Table %s" % x["table_number"], v=x["n"]) for x in q("SELECT table_number,COUNT(*) n FROM orders WHERE status!='Cancelled' AND date(created_at) BETWEEN ? AND ? GROUP BY table_number ORDER BY table_number", r)])

@app.route("/admin")
@login_required
def dashboard():
    one = lambda s, a=(): q(s, a, one=True)[0]
    t = date.today().isoformat()
    st = dict(total_orders=one("SELECT COUNT(*) FROM orders"),
              revenue=one("SELECT COALESCE(SUM(total),0) FROM orders WHERE payment_status='Paid' AND date(created_at)=?", (t,)),
              pending=one("SELECT COUNT(*) FROM orders WHERE status IN ('New Order','Preparing')"),
              completed=one("SELECT COUNT(*) FROM orders WHERE status='Completed'"),
              tables=one("SELECT COUNT(*) FROM restaurant_tables"),
              avail=one("SELECT COUNT(*) FROM restaurant_tables WHERE status='Available'"),
              occ=one("SELECT COUNT(*) FROM restaurant_tables WHERE status='Occupied'"))
    d2 = date.today(); a = analytics((d2 - timedelta(days=6)).isoformat(), d2.isoformat())
    recent_orders = q("SELECT * FROM orders ORDER BY id DESC LIMIT 6")
    recent_pay = q("SELECT p.*,o.code,o.table_number FROM payments p JOIN orders o ON o.id=p.order_id ORDER BY p.id DESC LIMIT 6")
    pop = q("SELECT oi.name,SUM(oi.qty) s FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.status!='Cancelled' GROUP BY oi.name ORDER BY s DESC LIMIT 5")
    return render_template("dashboard.html", st=st, days=a["days"], recent_orders=recent_orders, recent_pay=recent_pay, pop=pop)

@app.route("/admin/analytics")
@login_required
def analytics_page():
    d1, d2 = date_range(29); return render_template("analytics.html", d1=d1, d2=d2)

@app.route("/admin/api/analytics")
@login_required
def analytics_api():
    return jsonify(analytics(*date_range(29)))

# ---------- generic CRUD (menu, tables, categories, staff, offers) ----------
def F(name, label, typ="text", req=True): return (name, label, typ, req)
ENT = {
 "menu": dict(title="Menu Management", table="menu_items", cards=True, order="name", fields=[
    F("name", "Food Name"), F("description", "Description", "textarea", False), F("price", "Price", "float"),
    F("category_id", "Category", "select:@categories"), F("available", "Availability", "select:1=Available,0=Unavailable"),
    F("image", "Food Image", "file", False)], cols=["name", "category_id", "price", "available"]),
 "categories": dict(title="Categories", table="categories", order="name", fields=[F("name", "Category Name"), F("icon", "Icon (emoji)", "text", False)], cols=["icon", "name"]),
 "tables": dict(title="Tables", table="restaurant_tables", order="number", fields=[
    F("number", "Table Number", "int"), F("capacity", "Seats", "int"), F("status", "Status", "select:Available,Occupied")], cols=["number", "capacity", "status"]),
 "staff": dict(title="Staff Management", table="staff", order="name", fields=[
    F("name", "Full Name"), F("role", "Job Role", "select:Manager,Chef,Waiter,Cashier,Cleaner,Delivery"), F("phone", "Phone", "text", False),
    F("email", "Email", "email", False), F("join_date", "Joining Date", "date", False)], cols=["name", "role", "phone", "email", "join_date"]),
 "offers": dict(title="Offers & Discounts", table="offers", order="id DESC", fields=[
    F("code", "Offer Code"), F("title", "Title"), F("discount_percent", "Discount %", "float"), F("expiry_date", "Expiry Date", "date"),
    F("active", "Status", "select:1=Active,0=Inactive")], cols=["code", "title", "discount_percent", "expiry_date", "active"]),
}
ENTS = ",".join(ENT)

def parse_opts(t):
    spec = t.split(":", 1)[1]
    if spec == "@categories": return [(str(r["id"]), r["name"]) for r in q("SELECT id,name FROM categories ORDER BY name")]
    return [tuple(o.split("=", 1)) if "=" in o else (o, o) for o in spec.split(",")]

@app.route("/admin/<any(%s):ent>" % ENTS)
@login_required
def crud(ent):
    cfg = ENT[ent]
    fields = [dict(name=n, label=l, type=t.split(":")[0], req=r, opts=parse_opts(t) if t.startswith("select") else None) for n, l, t, r in cfg["fields"]]
    rows = [dict(r) for r in q("SELECT * FROM %s ORDER BY %s" % (cfg["table"], cfg["order"]))]
    for r in rows:
        r["disp"] = {f["name"]: (dict(f["opts"]).get(str(r[f["name"]]), r[f["name"]]) if f["opts"] else r[f["name"]]) for f in fields}
        if ent == "menu":
            c = q("SELECT icon FROM categories WHERE id=?", (r["category_id"],), one=True); r["icon"] = c["icon"] if c else "🍽️"
    return render_template("crud.html", ent=ent, cfg=cfg, fields=fields, rows=rows)

@app.post("/admin/<any(%s):ent>/save" % ENTS)
@login_required
def crud_save(ent):
    cfg, vals, back = ENT[ent], {}, redirect(url_for("crud", ent=ent))
    for n, l, t, req in cfg["fields"]:
        if t == "file":
            f = request.files.get(n)
            if f and f.filename:
                try: vals[n] = save_image(f)
                except Exception: flash("Invalid image file (use PNG/JPG/WEBP)", "danger"); return back
            continue
        v = request.form.get(n, "").strip()
        if not v:
            if req: flash("%s is required" % l, "danger"); return back
            vals[n] = None if t in ("int", "float", "date") else ""; continue
        try:
            if t == "int": v = int(v); assert v >= 0
            elif t == "float": v = float(v); assert v >= 0
            elif t == "date": date.fromisoformat(v)
            elif t == "email": assert "@" in v and "." in v.split("@")[-1]
            elif t.startswith("select"): assert v in dict(parse_opts(t))
            if n == "discount_percent": assert 0 < v <= 100
            if n == "code": v = v.upper().replace(" ", "")
        except Exception: flash("Invalid value for %s" % l, "danger"); return back
        vals[n] = v
    rid = request.form.get("id")
    try:
        if rid: ex("UPDATE %s SET %s WHERE id=?" % (cfg["table"], ",".join(k + "=?" for k in vals)), (*vals.values(), rid))
        else: ex("INSERT INTO %s(%s) VALUES(%s)" % (cfg["table"], ",".join(vals), ",".join("?" * len(vals))), tuple(vals.values()))
        flash("Saved successfully", "success")
    except sqlite3.IntegrityError: flash("That value already exists - it must be unique", "danger")
    return back

@app.post("/admin/<any(%s):ent>/<int:rid>/delete" % ENTS)
@login_required
def crud_delete(ent, rid):
    try: ex("DELETE FROM %s WHERE id=?" % ENT[ent]["table"], (rid,)); flash("Deleted", "success")
    except sqlite3.IntegrityError: flash("Cannot delete: record is in use", "danger")
    return redirect(url_for("crud", ent=ent))

# ---------- orders & billing ----------
@app.route("/admin/orders")
@login_required
def orders():
    st = request.args.get("status", "")
    rows = q("SELECT * FROM orders WHERE status=? ORDER BY id DESC LIMIT 200", (st,)) if st in D.STATUSES else q("SELECT * FROM orders ORDER BY id DESC LIMIT 200")
    items = {}
    for i in q("SELECT * FROM order_items WHERE order_id IN (SELECT id FROM orders ORDER BY id DESC LIMIT 200)"): items.setdefault(i["order_id"], []).append(i)
    return render_template("orders.html", rows=rows, items=items, st=st)

@app.post("/admin/orders/<int:oid>/status")
@login_required
def order_status(oid):
    s = (request.get_json(silent=True) or {}).get("status")
    o = q("SELECT * FROM orders WHERE id=?", (oid,), one=True) or abort(404)
    if s not in D.STATUSES: return jsonify(error="Invalid status"), 400
    ex("UPDATE orders SET status=? WHERE id=?", (s, oid))
    if o["table_id"]:
        if s in ("Completed", "Cancelled"): D.free_table(o["table_id"])
        else: ex("UPDATE restaurant_tables SET status='Occupied' WHERE id=?", (o["table_id"],))
    return jsonify(ok=True)

@app.route("/admin/bill/<int:oid>", methods=["GET", "POST"])
@login_required
def bill(oid):
    o = q("SELECT * FROM orders WHERE id=?", (oid,), one=True) or abort(404)
    if request.method == "POST":
        if o["payment_status"] == "Paid": flash("This bill is already paid and locked.", "warning"); return redirect(request.url)
        code = request.form.get("offer", "").strip().upper(); pct = 0
        try: pct = float(request.form.get("pct") or 0)
        except ValueError: pct = -1
        if code:
            off = D.valid_offer(code)
            if not off: flash("Invalid or expired offer code", "danger"); return redirect(request.url)
            pct = off["discount_percent"]
        if not 0 <= pct <= 100: flash("Discount must be between 0 and 100", "danger"); return redirect(request.url)
        d, g, t = D.calc(o["subtotal"], pct, float(D.settings().get("gst_percent", 0)))
        ex("UPDATE orders SET discount=?,gst=?,total=?,offer_code=? WHERE id=?", (d, g, t, code or None, oid))
        if request.form.get("action") == "pay":
            m = request.form.get("method")
            if m not in D.METHODS: flash("Select a payment method", "danger"); return redirect(request.url)
            D.record_payment(oid, m, "Success"); flash("Payment recorded - bill paid", "success")
        else: flash("Bill updated", "success")
        return redirect(request.url)
    items = q("SELECT * FROM order_items WHERE order_id=?", (oid,))
    pct = round(o["discount"] * 100 / o["subtotal"], 2) if o["subtotal"] else 0
    offers = q("SELECT * FROM offers WHERE active=1 AND expiry_date>=?", (date.today().isoformat(),))
    return render_template("bill.html", o=o, items=items, pct=pct, offers=offers)

@app.route("/admin/invoice/<int:oid>")
@login_required
def invoice(oid):
    o = q("SELECT * FROM orders WHERE id=?", (oid,), one=True) or abort(404)
    html = render_template("invoice.html", o=o, items=q("SELECT * FROM order_items WHERE order_id=?", (oid,)))
    r = make_response(html)
    if request.args.get("download"): r.headers["Content-Disposition"] = "attachment; filename=invoice-%s.html" % o["code"]
    return r

# ---------- payments ----------
@app.route("/admin/payments")
@login_required
def payments():
    st = request.args.get("status", ""); d1, d2 = request.args.get("from", ""), request.args.get("to", "")
    sql, a = "SELECT p.*,o.code,o.table_number FROM payments p JOIN orders o ON o.id=p.order_id WHERE 1=1", []
    if st in ("Pending", "Success", "Failed"): sql += " AND p.status=?"; a.append(st)
    if d1: sql += " AND date(p.created_at)>=?"; a.append(d1)
    if d2: sql += " AND date(p.created_at)<=?"; a.append(d2)
    summary = {r["status"]: (r["n"], r["a"]) for r in q("SELECT status,COUNT(*) n,SUM(amount) a FROM payments GROUP BY status")}
    return render_template("payments.html", rows=q(sql + " ORDER BY p.id DESC LIMIT 300", a), st=st, d1=d1, d2=d2, summary=summary)

@app.post("/admin/payments/<int:pid>/set")
@login_required
def payment_set(pid):
    s = request.form.get("status"); p = q("SELECT * FROM payments WHERE id=?", (pid,), one=True) or abort(404)
    if s not in ("Success", "Failed"): abort(400)
    ex("UPDATE payments SET status=? WHERE id=?", (s, pid))
    ex("UPDATE orders SET payment_status=?,payment_method=? WHERE id=?", ("Paid" if s == "Success" else "Failed", p["method"], p["order_id"]))
    flash("Payment marked %s" % s, "success"); return redirect(request.referrer or url_for("payments"))

# ---------- attendance ----------
@app.route("/admin/attendance", methods=["GET", "POST"])
@login_required
def attendance():
    d = request.values.get("date") or date.today().isoformat()
    try: date.fromisoformat(d)
    except ValueError: d = date.today().isoformat()
    if request.method == "POST":
        for s in q("SELECT id FROM staff"):
            v = request.form.get("s_%d" % s["id"])
            if v in ("Present", "Absent", "Leave", "Half Day"):
                ex("INSERT INTO attendance(staff_id,date,status) VALUES(?,?,?) ON CONFLICT(staff_id,date) DO UPDATE SET status=excluded.status", (s["id"], d, v))
        flash("Attendance saved for %s" % d, "success"); return redirect(url_for("attendance", date=d))
    rows = q("SELECT s.*,a.status att FROM staff s LEFT JOIN attendance a ON a.staff_id=s.id AND a.date=? ORDER BY s.name", (d,))
    month = q("SELECT s.name,SUM(a.status='Present') p,SUM(a.status='Absent') ab,SUM(a.status='Leave') l,SUM(a.status='Half Day') h FROM staff s LEFT JOIN attendance a ON a.staff_id=s.id AND strftime('%Y-%m',a.date)=? GROUP BY s.id ORDER BY s.name", (d[:7],))
    return render_template("attendance.html", rows=rows, d=d, month=month)

# ---------- QR codes ----------
@app.route("/admin/qr")
@login_required
def qr_page():
    tabs = q("SELECT * FROM restaurant_tables ORDER BY number")
    return render_template("qr.html", tabs=tabs, base=base_url())

@app.route("/admin/qr/<int:tid>.png")
@login_required
def qr_png(tid):
    t = q("SELECT * FROM restaurant_tables WHERE id=?", (tid,), one=True) or abort(404)
    buf = io.BytesIO(); qrcode.make("%s/menu/%d" % (base_url(), t["number"]), box_size=10, border=2).save(buf, "PNG"); buf.seek(0)
    return send_file(buf, mimetype="image/png", as_attachment=bool(request.args.get("download")), download_name="table-%d-qr.png" % t["number"])

@app.route("/admin/qr/print")
@login_required
def qr_print():
    tid = request.args.get("id")
    tabs = q("SELECT * FROM restaurant_tables WHERE id=?", (tid,)) if tid else q("SELECT * FROM restaurant_tables ORDER BY number")
    return render_template("qr_print.html", tabs=tabs, base=base_url())

# ---------- settings ----------
SETTING_FIELDS = [("restaurant_name", "Restaurant Name"), ("tagline", "Tagline"), ("address", "Address"), ("phone", "Phone"),
                  ("gstin", "GSTIN"), ("gst_percent", "GST %"), ("currency", "Currency Symbol"), ("base_url", "Public Base URL for QR codes (optional)")]

@app.route("/admin/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        if request.form.get("form") == "password":
            u = q("SELECT * FROM admins WHERE id=?", (session["admin"],), one=True); new = request.form.get("new", "")
            if not check_password_hash(u["password_hash"], request.form.get("current", "")): flash("Current password is wrong", "danger")
            elif len(new) < 6 or new != request.form.get("confirm"): flash("New password must be 6+ characters and match the confirmation", "danger")
            else: ex("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), u["id"])); flash("Password changed", "success")
        else:
            try: assert 0 <= float(request.form.get("gst_percent", "")) <= 100
            except Exception: flash("GST % must be between 0 and 100", "danger"); return redirect(url_for("settings"))
            if not request.form.get("restaurant_name", "").strip(): flash("Restaurant name is required", "danger"); return redirect(url_for("settings"))
            for k, _ in SETTING_FIELDS: ex("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, request.form.get(k, "").strip()))
            flash("Settings saved", "success")
        return redirect(url_for("settings"))
    return render_template("settings.html", fields=SETTING_FIELDS)

if __name__ == "__main__":
    print("\n Admin:     http://127.0.0.1:5000/admin   (admin / admin123)\n Customers: http://%s:5000/menu/1\n" % lan_ip())
    app.run(host="0.0.0.0", port=5000, debug=True)
