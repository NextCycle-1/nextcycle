import math
import sqlite3

from flask import Blueprint, jsonify, request
from werkzeug.security import generate_password_hash

from backend.auth import roles_required
from backend.database import db_connection
from backend.services.insights import get_circularity_score
from backend.services.priority import get_ecopriority_queue

admin_bp = Blueprint("admin", __name__, url_prefix="/api/v1/admin")


@admin_bp.post("/bins")
@roles_required("admin")
def create_bin():
    payload = request.get_json(silent=True) or {}
    location = str(payload.get("location", "")).strip()
    try:
        capacity = float(payload.get("capacity"))
        latitude = float(payload["latitude"]) if payload.get("latitude") not in (None, "") else None
        longitude = float(payload["longitude"]) if payload.get("longitude") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": {"message": "capacity and any provided coordinates must be numeric."}}), 400
    if not location or len(location) > 250 or not math.isfinite(capacity) or capacity <= 0:
        return jsonify({"error": {"message": "A location and positive capacity are required."}}), 400
    if (latitude is None) != (longitude is None) or (latitude is not None and not (math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180)):
        return jsonify({"error": {"message": "Provide both latitude and longitude within valid ranges."}}), 400
    with db_connection() as connection:
        cursor = connection.execute(
            """INSERT INTO smart_bins
               (location, fill_level, capacity, status, latitude, longitude, reading_source, reading_at)
               VALUES (?, 0, ?, 'normal', ?, ?, 'simulated', CURRENT_TIMESTAMP)""",
            (location, capacity, latitude, longitude),
        )
        bin_id = cursor.lastrowid
        connection.execute(
            "INSERT INTO bin_readings (bin_id, fill_level, source) VALUES (?, 0, 'simulated')",
            (bin_id,),
        )
    return jsonify({"id": bin_id, "location": location, "capacity": capacity,
                    "latitude": latitude, "longitude": longitude, "fill_level": 0,
                    "reading_source": "simulated"}), 201


@admin_bp.patch("/bins/<int:bin_id>")
@roles_required("admin")
def update_bin(bin_id):
    payload = request.get_json(silent=True) or {}
    with db_connection() as connection:
        row = connection.execute(
            "SELECT location, capacity, latitude, longitude FROM smart_bins WHERE id = ?", (bin_id,)
        ).fetchone()
        if not row:
            return jsonify({"error": {"message": "Bin not found."}}), 404
        location = str(payload.get("location", row["location"])).strip()
        try:
            capacity = float(payload.get("capacity", row["capacity"]))
            lat_input = payload.get("latitude", row["latitude"])
            lon_input = payload.get("longitude", row["longitude"])
            latitude = float(lat_input) if lat_input not in (None, "") else None
            longitude = float(lon_input) if lon_input not in (None, "") else None
        except (TypeError, ValueError):
            return jsonify({"error": {"message": "capacity and any provided coordinates must be numeric."}}), 400
        if not location or len(location) > 250 or not math.isfinite(capacity) or capacity <= 0:
            return jsonify({"error": {"message": "Location and capacity are invalid."}}), 400
        if (latitude is None) != (longitude is None) or (latitude is not None and not (math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180)):
            return jsonify({"error": {"message": "Provide both latitude and longitude within valid ranges."}}), 400
        connection.execute(
            "UPDATE smart_bins SET location = ?, capacity = ?, latitude = ?, longitude = ? WHERE id = ?",
            (location, capacity, latitude, longitude, bin_id),
        )
    return jsonify({"id": bin_id, "location": location, "capacity": capacity,
                    "latitude": latitude, "longitude": longitude})


@admin_bp.get("/dashboard")
@roles_required("admin")
def admin_dashboard():
    with db_connection() as connection:
        reports = connection.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending FROM waste_records"
        ).fetchone()
        bins = connection.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN fill_level >= 90 THEN 1 ELSE 0 END) AS critical FROM smart_bins"
        ).fetchone()
        workers = connection.execute(
            "SELECT COUNT(*) AS total FROM users WHERE role = 'worker' AND active = 1"
        ).fetchone()
        assignments = connection.execute(
            "SELECT COUNT(*) AS active FROM collection_assignments WHERE status IN ('assigned', 'in_progress')"
        ).fetchone()
        priority = get_ecopriority_queue(connection)[:5]
        circularity = get_circularity_score(connection)
    return jsonify({"reports": dict(reports), "bins": dict(bins),
                    "active_workers": workers["total"], "active_assignments": assignments["active"],
                    "top_priority_bins": priority, "circularity": circularity,
                    "source": "database"})


@admin_bp.get("/workers")
@roles_required("admin")
def workers():
    with db_connection() as connection:
        rows = connection.execute(
            "SELECT id, full_name, email, active, created_at FROM users WHERE role = 'worker' ORDER BY full_name"
        ).fetchall()
    return jsonify([dict(row) for row in rows])


@admin_bp.post("/workers")
@roles_required("admin")
def create_worker():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("full_name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = payload.get("password", "")
    if not name or len(name) > 100 or "@" not in email or len(email) > 254:
        return jsonify({"error": {"message": "A valid name and email are required."}}), 400
    if not isinstance(password, str) or len(password) < 10 or len(password) > 256:
        return jsonify({"error": {"message": "Password must be between 10 and 256 characters."}}), 400
    with db_connection() as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, 'worker')",
                (name, email, generate_password_hash(password)),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" in str(exc).upper():
                return jsonify({"error": {"message": "An account with this email already exists."}}), 409
            raise
    return jsonify({"id": cursor.lastrowid, "full_name": name, "email": email, "role": "worker"}), 201


@admin_bp.patch("/workers/<int:worker_id>/active")
@roles_required("admin")
def set_worker_active(worker_id):
    payload = request.get_json(silent=True) or {}
    active = payload.get("active")
    if not isinstance(active, bool):
        return jsonify({"error": {"message": "active must be a boolean."}}), 400
    with db_connection() as connection:
        cursor = connection.execute(
            "UPDATE users SET active = ? WHERE id = ? AND role = 'worker'",
            (int(active), worker_id),
        )
        if cursor.rowcount != 1:
            return jsonify({"error": {"message": "Worker not found."}}), 404
    return jsonify({"id": worker_id, "active": active})


@admin_bp.post("/recycling-records")
@roles_required("admin")
def create_recycling_record():
    payload = request.get_json(silent=True) or {}
    try:
        collection_id = int(payload.get("collection_id"))
        category_id = int(payload.get("category_id"))
        quantity = float(payload.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"error": {"message": "collection_id, category_id, and quantity are required."}}), 400
    unit = payload.get("unit", "kg")
    status = payload.get("status", "pending")
    if not math.isfinite(quantity) or quantity <= 0 or unit != "kg" or status not in {"pending", "processed", "rejected"}:
        return jsonify({"error": {"message": "Quantity must be positive, unit must be kg, and status must be pending, processed, or rejected."}}), 400
    with db_connection() as connection:
        if not connection.execute("SELECT 1 FROM collection_records WHERE id = ?", (collection_id,)).fetchone():
            return jsonify({"error": {"message": "Collection record not found."}}), 404
        if not connection.execute("SELECT 1 FROM waste_categories WHERE id = ?", (category_id,)).fetchone():
            return jsonify({"error": {"message": "Waste category not found."}}), 404
        cursor = connection.execute(
            """INSERT INTO recycling_records
               (collection_id, category_id, quantity, quantity_unit, recycling_status)
               VALUES (?, ?, ?, ?, ?)""",
            (collection_id, category_id, quantity, unit, status),
        )
    return jsonify({"id": cursor.lastrowid, "collection_id": collection_id,
                    "category_id": category_id, "quantity": quantity,
                    "unit": unit, "status": status}), 201
