"""Optional: fill the database with ~40 demo paid orders so charts have data.
Run:  python seed_demo.py"""
import db
db.init_db()
db.seed_demo_orders(40)
print("Demo orders added.")
