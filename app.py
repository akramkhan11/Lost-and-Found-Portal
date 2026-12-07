from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
from functools import wraps
from datetime import datetime
import os

app = Flask(__name__)
app.secret_key = "change-this-secret-key"
DB = "lost_found.db"

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'student'
    );

    CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        category TEXT NOT NULL,
        description TEXT NOT NULL,
        location TEXT NOT NULL,
        item_date TEXT NOT NULL,
        item_type TEXT NOT NULL CHECK(item_type IN ('Lost','Found')),
        image_url TEXT,
        status TEXT NOT NULL DEFAULT 'Active',
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS claims (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        message TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'Pending',
        created_at TEXT NOT NULL,
        FOREIGN KEY(item_id) REFERENCES items(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    """)
    # Demo admin account
    admin = conn.execute("SELECT id FROM users WHERE email=?", ("admin@portal.com",)).fetchone()
    if not admin:
        conn.execute(
            "INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",
            ("Administrator", "admin@portal.com", generate_password_hash("admin123"), "admin")
        )
    conn.commit()
    conn.close()

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Admin access required.", "danger")
            return redirect(url_for("home"))
        return f(*args, **kwargs)
    return wrapper

@app.context_processor
def inject_user():
    return {"current_user": session}

@app.route("/")
def home():
    conn = get_db()
    lost = conn.execute("SELECT * FROM items WHERE item_type='Lost' AND status='Active' ORDER BY id DESC LIMIT 6").fetchall()
    found = conn.execute("SELECT * FROM items WHERE item_type='Found' AND status='Active' ORDER BY id DESC LIMIT 6").fetchall()
    conn.close()
    return render_template("home.html", lost=lost, found=found)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not name or not email or not password:
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))
        conn = get_db()
        try:
            conn.execute("INSERT INTO users(name,email,password) VALUES(?,?,?)",
                         (name, email, generate_password_hash(password)))
            conn.commit()
            flash("Registration successful. Please login.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already registered.", "danger")
        finally:
            conn.close()
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            flash("Welcome back!", "success")
            return redirect(url_for("admin_dashboard" if user["role"] == "admin" else "home"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("home"))

@app.route("/items/<item_type>", methods=["GET","POST"])
def items(item_type):
    if item_type not in ("Lost", "Found"):
        return redirect(url_for("home"))
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    location = request.args.get("location", "").strip()

    conn = get_db()
    sql = "SELECT items.*, users.name AS reporter FROM items JOIN users ON items.user_id=users.id WHERE items.item_type=? AND items.status='Active'"
    params = [item_type]
    if q:
        sql += " AND (item_name LIKE ? OR description LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    if category:
        sql += " AND category=?"
        params.append(category)
    if location:
        sql += " AND location LIKE ?"
        params.append(f"%{location}%")
    sql += " ORDER BY id DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return render_template("items.html", rows=rows, item_type=item_type, q=q, category=category, location=location)

@app.route("/report/<item_type>", methods=["GET","POST"])
@login_required
def report(item_type):
    if item_type not in ("Lost", "Found"):
        return redirect(url_for("home"))
    if request.method == "POST":
        data = (
            session["user_id"],
            request.form["item_name"].strip(),
            request.form["category"].strip(),
            request.form["description"].strip(),
            request.form["location"].strip(),
            request.form["item_date"],
            item_type,
            request.form.get("image_url","").strip(),
            datetime.now().isoformat(timespec="seconds")
        )
        conn = get_db()
        conn.execute("""INSERT INTO items
            (user_id,item_name,category,description,location,item_date,item_type,image_url,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", data)
        conn.commit()
        conn.close()
        flash(f"{item_type} item reported successfully.", "success")
        return redirect(url_for("my_reports"))
    return render_template("report.html", item_type=item_type)

@app.route("/item/<int:item_id>")
def item_detail(item_id):
    conn = get_db()
    item = conn.execute("""SELECT items.*, users.name AS reporter
                           FROM items JOIN users ON items.user_id=users.id
                           WHERE items.id=?""", (item_id,)).fetchone()
    conn.close()
    if not item:
        flash("Item not found.", "danger")
        return redirect(url_for("home"))
    return render_template("item_detail.html", item=item)

@app.route("/claim/<int:item_id>", methods=["POST"])
@login_required
def claim(item_id):
    if session.get("role") == "admin":
        flash("Admin cannot submit claims.", "warning")
        return redirect(url_for("item_detail", item_id=item_id))
    message = request.form["message"].strip()
    if not message:
        flash("Please provide verification details.", "danger")
        return redirect(url_for("item_detail", item_id=item_id))
    conn = get_db()
    item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    if not item or item["item_type"] != "Found" or item["status"] != "Active":
        conn.close()
        flash("This item cannot be claimed.", "danger")
        return redirect(url_for("home"))
    conn.execute("""INSERT INTO claims(item_id,user_id,message,created_at)
                    VALUES(?,?,?,?)""",
                 (item_id, session["user_id"], message, datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    conn.close()
    flash("Claim submitted. Admin will review it.", "success")
    return redirect(url_for("my_claims"))

@app.route("/my-reports")
@login_required
def my_reports():
    conn = get_db()
    rows = conn.execute("SELECT * FROM items WHERE user_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()
    conn.close()
    return render_template("my_reports.html", rows=rows)

@app.route("/edit-report/<int:item_id>", methods=["GET", "POST"])
@login_required
def edit_report(item_id):
    conn = get_db()

    item = conn.execute(
        "SELECT * FROM items WHERE id=? AND user_id=?",
        (item_id, session["user_id"])
    ).fetchone()

    if not item:
        conn.close()
        flash("Report not found or unauthorized access.", "error")
        return redirect(url_for("my_reports"))

    if request.method == "POST":
        item_name = request.form.get("item_name", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()
        item_date = request.form.get("item_date", "").strip()
        image_url = request.form.get("image_url", "").strip()

        if not all([item_name, category, description, location, item_date]):
            flash("Please fill all required fields.", "error")
        else:
            conn.execute("""
                UPDATE items
                SET item_name=?, category=?, description=?,
                    location=?, item_date=?, image_url=?
                WHERE id=? AND user_id=?
            """, (
                item_name, category, description,
                location, item_date, image_url,
                item_id, session["user_id"]
            ))

            conn.commit()
            conn.close()

            flash("Your report has been updated successfully!", "success")
            return redirect(url_for("my_reports"))

    conn.close()
    return render_template("edit_report.html", item=item)

@app.route("/my-claims")
@login_required
def my_claims():
    conn = get_db()
    rows = conn.execute("""SELECT claims.*, items.item_name, items.item_type
                          FROM claims JOIN items ON claims.item_id=items.id
                          WHERE claims.user_id=? ORDER BY claims.id DESC""",
                        (session["user_id"],)).fetchall()
    conn.close()
    return render_template("my_claims.html", rows=rows)

@app.route("/admin")
@admin_required
def admin_dashboard():
    conn = get_db()
    stats = {
        "users": conn.execute("SELECT COUNT(*) c FROM users WHERE role='student'").fetchone()["c"],
        "lost": conn.execute("SELECT COUNT(*) c FROM items WHERE item_type='Lost'").fetchone()["c"],
        "found": conn.execute("SELECT COUNT(*) c FROM items WHERE item_type='Found'").fetchone()["c"],
        "claims": conn.execute("SELECT COUNT(*) c FROM claims WHERE status='Pending'").fetchone()["c"],
    }
    items_rows = conn.execute("""SELECT items.*, users.name AS reporter
                                 FROM items JOIN users ON items.user_id=users.id
                                 ORDER BY items.id DESC LIMIT 30""").fetchall()
    claims_rows = conn.execute("""SELECT claims.*, items.item_name,
                                         users.name AS claimant
                                  FROM claims
                                  JOIN items ON claims.item_id=items.id
                                  JOIN users ON claims.user_id=users.id
                                  ORDER BY claims.id DESC LIMIT 30""").fetchall()
    conn.close()
    return render_template("admin.html", stats=stats, items=items_rows, claims=claims_rows)

@app.route("/admin/item/<int:item_id>/<action>", methods=["POST"])
@admin_required
def admin_item_action(item_id, action):
    if action not in ("resolve","remove","activate"):
        return redirect(url_for("admin_dashboard"))
    status = {"resolve":"Resolved", "remove":"Removed", "activate":"Active"}[action]
    conn = get_db()
    conn.execute("UPDATE items SET status=? WHERE id=?", (status, item_id))
    conn.commit()
    conn.close()
    flash(f"Item marked {status}.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/claim/<int:claim_id>/<action>", methods=["POST"])
@admin_required
def admin_claim_action(claim_id, action):
    if action not in ("approve","reject"):
        return redirect(url_for("admin_dashboard"))
    conn = get_db()
    claim = conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
    if claim:
        new_status = "Approved" if action == "approve" else "Rejected"
        conn.execute("UPDATE claims SET status=? WHERE id=?", (new_status, claim_id))
        if action == "approve":
            conn.execute("UPDATE items SET status='Resolved' WHERE id=?", (claim["item_id"],))
        conn.commit()
    conn.close()
    flash(f"Claim {action}d.", "success")
    return redirect(url_for("admin_dashboard"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
