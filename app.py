
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import sqlite3
from pathlib import Path

app = Flask(__name__)
app.secret_key = "nextcycle_demo_secret_key_2026"

DATABASE = "nextcycle.db"


# DATABASE SETUP
def init_db():
    conn = sqlite3.connect(DATABASE)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            location TEXT NOT NULL,
            description TEXT NOT NULL,
            image_name TEXT,
            status TEXT DEFAULT 'Pending',
            date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS collection_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            location TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            driver_id TEXT DEFAULT 'NC-DRV-024',
            status TEXT DEFAULT 'Assigned',
            priority TEXT DEFAULT 'Normal',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS collection_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            driver_id TEXT NOT NULL,
            waste_category TEXT NOT NULL,
            collected_weight REAL NOT NULL,
            notes TEXT,
            collected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    task_count = conn.execute(
        "SELECT COUNT(*) FROM collection_tasks"
    ).fetchone()[0]

    if task_count == 0:
        conn.executemany("""
            INSERT INTO collection_tasks
            (title, location, category, description, priority)
            VALUES (?, ?, ?, ?, ?)
        """, [
            ("Green Park Community Bin", "Green Park, Central Ward",
             "Mixed Waste", "Community bin pickup", "High"),
            ("Market Street Collection", "Main Market, Central Ward",
             "Plastic Waste", "Collect plastic waste bags", "Normal"),
            ("Lake View Smart Bin", "Lake Road, Central Ward",
             "Mixed Waste", "Smart bin collection", "High"),
            ("Sunrise Apartments", "East Block",
             "Dry Waste", "Apartment waste pickup", "Normal")
        ])


    conn.commit()
    conn.close()
    
    # LOGOUT
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# HOME
@app.route("/")
def home():
    return render_template("index.html")


# LOGIN
@app.route("/login/<role>")
def login(role):
    allowed_roles = ["citizen", "driver", "admin"]

    if role.lower() not in allowed_roles:
        return "Invalid portal", 404

    return render_template("login.html", role=role.capitalize())


# CITIZEN DASHBOARD
@app.route("/citizen")
def citizen_dashboard():
    return render_template("citizen.html")


# SUBMIT WASTE REPORT
@app.route("/api/reports", methods=["POST"])
def submit_report():

    data = request.get_json(silent=True) or {}

    category = data.get("category")
    location = data.get("location")
    description = data.get("description")
    image_name = data.get("imageName", "")

    if not category or not location or not description:
        return jsonify({
            "success": False,
            "message": "Please fill all required fields"
        }), 400

    conn = sqlite3.connect(DATABASE)

    cursor = conn.execute("""
        INSERT INTO reports
        (category, location, description, image_name)
        VALUES (?, ?, ?, ?)
    """, (category, location, description, image_name))

    report_id = cursor.lastrowid

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": "Waste report submitted successfully!",
        "report_id": report_id
    })


# GET ALL WASTE REPORTS
@app.route("/api/reports", methods=["GET"])
def get_reports():

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    rows = conn.execute("""
        SELECT * FROM reports
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    return jsonify([
        dict(row) for row in rows
    ])




# ADMIN DASHBOARD
@app.route("/admin")
def admin_dashboard():
    return render_template("admin.html")


# DRIVER API - GET ASSIGNMENTS
@app.route("/api/driver/tasks", methods=["GET"])
def get_driver_tasks():
    driver_id = request.args.get("driver_id", "NC-DRV-024")

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    rows = conn.execute("""
        SELECT * FROM collection_tasks
        WHERE driver_id = ?
        ORDER BY id ASC
    """, (driver_id,)).fetchall()

    conn.close()

    return jsonify([dict(row) for row in rows])


# DRIVER API - UPDATE TASK STATUS
@app.route("/api/driver/tasks/<int:task_id>", methods=["PATCH"])
def update_driver_task(task_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    driver_id = data.get("driver_id", "NC-DRV-024")

    allowed_statuses = ["Accepted", "In Progress", "Completed"]

    if status not in allowed_statuses:
        return jsonify({
            "success": False,
            "message": "Invalid status"
        }), 400

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    task = conn.execute("""
        SELECT * FROM collection_tasks
        WHERE id = ? AND driver_id = ?
    """, (task_id, driver_id)).fetchone()

    if not task:
        conn.close()
        return jsonify({
            "success": False,
            "message": "Task not found"
        }), 404

    conn.execute("""
        UPDATE collection_tasks
        SET status = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (status, task_id))

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": "Task status updated",
        "status": status
    })


# DRIVER API - SAVE COLLECTION RECORD
@app.route("/api/driver/tasks/<int:task_id>/record", methods=["POST"])
def save_driver_record(task_id):
    data = request.get_json(silent=True) or {}

    driver_id = data.get("driver_id", "NC-DRV-024")
    category = data.get("waste_category")
    notes = data.get("notes", "")
    weight = data.get("collected_weight")

    try:
        weight = float(weight)
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Invalid weight"
        }), 400

    if weight <= 0 or not category:
        return jsonify({
            "success": False,
            "message": "Enter valid weight and category"
        }), 400

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    task = conn.execute("""
        SELECT * FROM collection_tasks
        WHERE id = ? AND driver_id = ?
    """, (task_id, driver_id)).fetchone()

    if not task:
        conn.close()
        return jsonify({
            "success": False,
            "message": "Task not found"
        }), 404

    if task["status"] != "In Progress":
        conn.close()
        return jsonify({
            "success": False,
            "message": "Start the task before recording collection"
        }), 400

    conn.execute("""
        INSERT INTO collection_records
        (task_id, driver_id, waste_category, collected_weight, notes)
        VALUES (?, ?, ?, ?, ?)
    """, (task_id, driver_id, category, weight, notes))

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": "Collection record saved"
    })


# DRIVER API - GET COLLECTION RECORDS
@app.route("/api/driver/records", methods=["GET"])
def get_driver_records():
    driver_id = request.args.get("driver_id", "NC-DRV-024")

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    rows = conn.execute("""
        SELECT
            collection_records.*,
            collection_tasks.title AS task_title,
            collection_tasks.location AS task_location
        FROM collection_records
        JOIN collection_tasks
        ON collection_records.task_id = collection_tasks.id
        WHERE collection_records.driver_id = ?
        ORDER BY collection_records.id DESC
    """, (driver_id,)).fetchall()

    conn.close()

    return jsonify([dict(row) for row in rows])

# DRIVER DASHBOARD
@app.route("/driver")
def driver_dashboard():
    return render_template("driver.html")


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
