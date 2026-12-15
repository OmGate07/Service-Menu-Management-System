"""Customer-facing routes (QR ordering). No login required."""
import secrets
from flask import Blueprint, render_template, request, jsonify, abort, redirect, url_for
import db as D
from db import q, ex

bp = Blueprint("customer", __name__)

@bp.route("/menu/<int:number>")
def menu(number):
    t = q("SELECT * FROM restaurant_tables WHERE number=?", (number,), one=True)
    if not t: abort(404)
    return render_template("customer/menu.html", table=t)

@bp.route("/go")
def go():
    n = request.args.get("table", "").strip()
    if n.isdigit() and q("SELECT 1 FROM restaurant_tables WHERE number=?", (int(n),), one=True):
        return redirect(url_for("customer.menu", number=int(n)))
    return render_template("home.html", error="Table %s was not found. Please check the number on your table." % (n or "number"), val=n)

@bp.route("/order/<code>")
def order_page(code):
    if not q("SELECT 1 FROM orders WHERE code=?", (code,), one=True): abort(404)
    return render_template("customer/order.html", code=code)

@bp.route("/api/menu")
def api_menu():
    S = D.settings()
    return jsonify(categories=[dict(r) for r in q("SELECT * FROM categories ORDER BY id")],
                   items=[dict(r) for r in q("SELECT id,name,description,price,category_id,image FROM menu_items WHERE available=1 ORDER BY name")],
                   gst=float(S.get("gst_percent", 0)), currency=S.get("currency", "₹"))

@bp.route("/api/offer")
def api_offer():
    o = D.valid_offer(request.args.get("code", ""))
    if not o: return jsonify(ok=False, error="Invalid or expired offer code"), 404
    return jsonify(ok=True, pct=o["discount_percent"], title=o["title"], code=o["code"])

def order_json(code):
    o = q("SELECT * FROM orders WHERE code=?", (code,), one=True)
    if not o: return None
    d = dict(o)
    d["items"] = [dict(r) for r in q("SELECT name,price,qty FROM order_items WHERE order_id=?", (o["id"],))]
    return d

@bp.route("/api/order", methods=["POST"])
def create_order():
    data = request.get_json(silent=True) or {}
    t = q("SELECT * FROM restaurant_tables WHERE number=?", (data.get("table"),), one=True)
    if not t: return jsonify(error="Invalid table"), 400
    lines, sub = [], 0.0
    for it in data.get("items") or []:
        try: iid, qty = int(it["id"]), int(it["qty"])
        except (KeyError, ValueError, TypeError): return jsonify(error="Bad item"), 400
        m = q("SELECT * FROM menu_items WHERE id=? AND available=1", (iid,), one=True)
        if not m or not 1 <= qty <= 50: return jsonify(error="An item is unavailable. Please refresh the menu."), 400
        lines.append((m, qty)); sub += m["price"] * qty
    if not lines: return jsonify(error="Cart is empty"), 400
    pct, code = 0, None
    if data.get("offer"):
        off = D.valid_offer(data["offer"])
        if not off: return jsonify(error="Invalid or expired offer code"), 400
        pct, code = off["discount_percent"], off["code"]
    sub = round(sub, 2); disc, gst, total = D.calc(sub, pct, float(D.settings().get("gst_percent", 0)))
    ocode = D.new_order_code()
    oid = ex("INSERT INTO orders(code,table_id,table_number,subtotal,discount,gst,total,offer_code,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
             (ocode, t["id"], t["number"], sub, disc, gst, total, code, (data.get("notes") or "")[:300], D.now()))
    for m, qty in lines: ex("INSERT INTO order_items(order_id,item_id,name,price,qty) VALUES(?,?,?,?,?)", (oid, m["id"], m["name"], m["price"], qty))
    ex("UPDATE restaurant_tables SET status='Occupied' WHERE id=?", (t["id"],))
    return jsonify(code=ocode)

@bp.route("/api/order/<code>")
def get_order(code):
    o = order_json(code)
    return (jsonify(o) if o else (jsonify(error="Not found"), 404))

@bp.route("/api/order/<code>/pay", methods=["POST"])
def pay_order(code):
    """DEMO payment: no real money moves. Integrate a gateway (Razorpay/Stripe) for production."""
    o = q("SELECT * FROM orders WHERE code=?", (code,), one=True)
    if not o: return jsonify(error="Not found"), 404
    data = request.get_json(silent=True) or {}
    method, outcome = data.get("method"), data.get("outcome", "success")
    if method not in D.METHODS or o["payment_status"] == "Paid" or o["status"] == "Cancelled":
        return jsonify(error="Payment not allowed for this order"), 400
    if method == "Cash": D.record_payment(o["id"], "Cash", "Pending")
    else: D.record_payment(o["id"], method, "Success" if outcome == "success" else "Failed")
    return jsonify(order_json(code))
