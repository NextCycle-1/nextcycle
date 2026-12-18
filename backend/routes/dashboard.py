from flask import Blueprint, g, jsonify

from backend.auth import roles_required
from backend.database import db_connection
from backend.services.recommendations import citizen_waste_guidance

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/v1")


@dashboard_bp.get("/citizen/dashboard")
@roles_required("citizen")
def citizen_dashboard():
    with db_connection() as connection:
        counts = connection.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending "
            "FROM waste_records WHERE reporter_id = ?", (g.user["id"],)
        ).fetchone()
        recent = connection.execute(
            "SELECT id, location, status, created_at FROM waste_records "
            "WHERE reporter_id = ? ORDER BY created_at DESC LIMIT 5", (g.user["id"],)
        ).fetchall()
    return jsonify({"reports": dict(counts), "recent_reports": [dict(row) for row in recent]})


@dashboard_bp.get("/citizen/collection-updates")
@roles_required("citizen")
def citizen_collection_updates():
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT c.id AS collection_id, a.id AS assignment_id, w.id AS report_id,
                      w.status AS report_status, c.collection_time, c.collected_weight,
                      c.collected_weight_unit, c.status AS collection_status, b.location AS bin_location
                 FROM waste_records w
                 JOIN collection_assignments a ON a.waste_record_id = w.id
                 JOIN collection_records c ON c.assignment_id = a.id
                 LEFT JOIN smart_bins b ON b.id = c.bin_id
                WHERE w.reporter_id = ?
                ORDER BY c.collection_time DESC LIMIT 100""",
            (g.user["id"],),
        ).fetchall()
    return jsonify([dict(row) for row in rows])


@dashboard_bp.get("/citizen/recommendations")
@roles_required("citizen")
def citizen_recommendations():
    with db_connection() as connection:
        result = citizen_waste_guidance(connection, g.user["id"])
    return jsonify(result)


@dashboard_bp.get("/worker/dashboard")
@roles_required("worker")
def worker_dashboard():
    with db_connection() as connection:
        counts = connection.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN status = 'assigned' THEN 1 ELSE 0 END) AS assigned, "
            "SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) AS in_progress "
            "FROM collection_assignments WHERE worker_id = ? AND status != 'cancelled'",
            (g.user["id"],),
        ).fetchone()
        upcoming = connection.execute(
            """SELECT a.id, a.scheduled_for, a.status, a.route_order, b.location AS bin_location,
                      b.latitude, b.longitude
                 FROM collection_assignments a JOIN smart_bins b ON b.id = a.bin_id
                WHERE a.worker_id = ? AND a.status IN ('assigned', 'in_progress')
                ORDER BY (a.route_order IS NULL), a.route_order, a.scheduled_for, a.id LIMIT 10""",
            (g.user["id"],),
        ).fetchall()
    return jsonify({"assignments": dict(counts), "upcoming": [dict(row) for row in upcoming]})


@dashboard_bp.get("/categories")
@roles_required("citizen", "admin", "worker")
def categories():
    with db_connection() as connection:
        rows = connection.execute(
            "SELECT id, name, recyclable, disposal_method FROM waste_categories ORDER BY name"
        ).fetchall()
    return jsonify([dict(row) for row in rows])
