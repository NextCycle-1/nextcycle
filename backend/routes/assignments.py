import math
from datetime import datetime

from flask import Blueprint, g, jsonify, request

from backend.auth import roles_required
from backend.database import db_connection

assignments_bp = Blueprint("assignments", __name__, url_prefix="/api/v1/assignments")


@assignments_bp.get("")
@roles_required("admin", "worker")
def list_assignments():
    with db_connection() as connection:
        if g.user["role"] == "admin":
            rows = connection.execute(
                """SELECT a.*, b.location AS bin_location, b.latitude, b.longitude,
                          u.full_name AS worker_name
                     FROM collection_assignments a
                     JOIN smart_bins b ON b.id = a.bin_id
                     JOIN users u ON u.id = a.worker_id
                    ORDER BY (a.route_order IS NULL), a.route_order, a.scheduled_for, a.id"""
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT a.*, b.location AS bin_location, b.latitude, b.longitude
                     FROM collection_assignments a JOIN smart_bins b ON b.id = a.bin_id
                    WHERE a.worker_id = ?
                    ORDER BY (a.route_order IS NULL), a.route_order, a.scheduled_for, a.id""",
                (g.user["id"],),
            ).fetchall()
    return jsonify([dict(row) for row in rows])


@assignments_bp.post("")
@roles_required("admin")
def create_assignment():
    payload = request.get_json(silent=True) or {}
    try:
        bin_id = int(payload.get("bin_id"))
        worker_id = int(payload.get("worker_id"))
        report_id = int(payload.get("waste_record_id"))
    except (TypeError, ValueError):
        return jsonify({"error": {"message": "bin_id, worker_id, and waste_record_id are required integers."}}), 400
    scheduled_for = str(payload.get("scheduled_for", "")).strip()
    try:
        datetime.fromisoformat(scheduled_for.replace("Z", "+00:00"))
    except ValueError:
        return jsonify({"error": {"message": "scheduled_for must be an ISO date or datetime."}}), 400
    route_order = payload.get("route_order")
    if route_order is not None:
        try:
            route_order = int(route_order)
            if route_order < 1:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({"error": {"message": "route_order must be a positive integer."}}), 400

    with db_connection() as connection:
        if not connection.execute("SELECT 1 FROM smart_bins WHERE id = ?", (bin_id,)).fetchone():
            return jsonify({"error": {"message": "Bin not found."}}), 404
        worker = connection.execute(
            "SELECT id FROM users WHERE id = ? AND role = 'worker' AND active = 1", (worker_id,)
        ).fetchone()
        if not worker:
            return jsonify({"error": {"message": "Active worker not found."}}), 404
        report = connection.execute(
            "SELECT id, bin_id, status FROM waste_records WHERE id = ?", (report_id,)
        ).fetchone()
        if not report:
            return jsonify({"error": {"message": "Waste report not found."}}), 404
        if report["status"] != "verified":
            return jsonify({"error": {"message": "Only verified reports can be assigned."}}), 409
        if report["bin_id"] is not None and report["bin_id"] != bin_id:
            return jsonify({"error": {"message": "Assignment bin must match the report bin."}}), 400
        cursor = connection.execute(
            """INSERT INTO collection_assignments
               (bin_id, worker_id, assigned_by, scheduled_for, route_order, notes, waste_record_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (bin_id, worker_id, g.user["id"], scheduled_for, route_order,
             str(payload.get("notes", ""))[:500] or None, report_id),
        )
        connection.execute("UPDATE waste_records SET status = 'assigned' WHERE id = ?", (report_id,))
        connection.execute(
            "INSERT INTO report_status_history(waste_record_id,changed_by,old_status,new_status,note) "
            "VALUES(?,?,?,'assigned','Worker assigned')",
            (report_id, g.user["id"], report["status"]),
        )
    return jsonify({"id": cursor.lastrowid, "bin_id": bin_id, "worker_id": worker_id,
                    "waste_record_id": report_id, "scheduled_for": scheduled_for,
                    "status": "assigned"}), 201


@assignments_bp.get("/<int:assignment_id>")
@roles_required("admin", "worker")
def get_assignment(assignment_id):
    with db_connection() as connection:
        row = connection.execute(
            """SELECT a.*, b.location AS bin_location, b.latitude, b.longitude,
                      b.fill_level, b.capacity, b.reading_source, w.location AS report_location,
                      w.description AS report_description, w.status AS report_status
                 FROM collection_assignments a
                 JOIN smart_bins b ON b.id = a.bin_id
                 LEFT JOIN waste_records w ON w.id = a.waste_record_id
                WHERE a.id = ?""", (assignment_id,)
        ).fetchone()
    if not row or (g.user["role"] == "worker" and row["worker_id"] != g.user["id"]):
        return jsonify({"error": {"message": "Assignment not found."}}), 404
    return jsonify(dict(row))


def _owned_assignment(connection, assignment_id):
    row = connection.execute("SELECT * FROM collection_assignments WHERE id = ?", (assignment_id,)).fetchone()
    if not row or (g.user["role"] == "worker" and row["worker_id"] != g.user["id"]):
        return None
    return row


@assignments_bp.post("/<int:assignment_id>/accept")
@roles_required("worker")
def accept_assignment(assignment_id):
    with db_connection() as connection:
        assignment = _owned_assignment(connection, assignment_id)
        if not assignment:
            return jsonify({"error": {"message": "Assignment not found."}}), 404
        if assignment["status"] != "assigned" or assignment["accepted_at"]:
            return jsonify({"error": {"message": "Assignment is not awaiting acceptance."}}), 409
        connection.execute(
            "UPDATE collection_assignments SET accepted_at = CURRENT_TIMESTAMP WHERE id = ?",
            (assignment_id,),
        )
    return jsonify({"id": assignment_id, "status": "accepted"})


@assignments_bp.post("/<int:assignment_id>/start")
@roles_required("worker")
def start_assignment(assignment_id):
    with db_connection() as connection:
        assignment = _owned_assignment(connection, assignment_id)
        if not assignment:
            return jsonify({"error": {"message": "Assignment not found."}}), 404
        if assignment["status"] != "assigned" or not assignment["accepted_at"]:
            return jsonify({"error": {"message": "Accept the assignment before starting it."}}), 409
        connection.execute(
            "UPDATE collection_assignments SET status = 'in_progress', started_at = CURRENT_TIMESTAMP WHERE id = ?",
            (assignment_id,),
        )
    return jsonify({"id": assignment_id, "status": "in_progress"})


@assignments_bp.post("/<int:assignment_id>/complete")
@roles_required("worker")
def complete_assignment(assignment_id):
    payload = request.get_json(silent=True) or {}
    try:
        weight = float(payload.get("collected_weight"))
        if not math.isfinite(weight) or weight <= 0 or weight > 100000:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": {"message": "collected_weight must be a positive number in kg."}}), 400

    with db_connection() as connection:
        assignment = _owned_assignment(connection, assignment_id)
        if not assignment:
            return jsonify({"error": {"message": "Assignment not found."}}), 404
        if assignment["status"] == "completed":
            record = connection.execute(
                "SELECT id FROM collection_records WHERE assignment_id = ?", (assignment_id,)
            ).fetchone()
            return jsonify({"id": assignment_id, "status": "completed",
                            "collection_record_id": record["id"] if record else None,
                            "already_completed": True}), 200
        if assignment["status"] != "in_progress" or not assignment["accepted_at"]:
            return jsonify({"error": {"message": "Accept and start the assignment before completing it."}}), 409

        collection = connection.execute(
            """INSERT INTO collection_records
               (bin_id, collected_weight, collected_weight_unit, worker_id, assignment_id, status)
               VALUES (?, ?, 'kg', ?, ?, 'completed')""",
            (assignment["bin_id"], weight, assignment["worker_id"], assignment_id),
        )
        connection.execute(
            "UPDATE collection_assignments SET status='completed', completed_at=CURRENT_TIMESTAMP WHERE id=?",
            (assignment_id,),
        )
        if assignment["waste_record_id"] is not None:
            report = connection.execute(
                "SELECT status FROM waste_records WHERE id = ?", (assignment["waste_record_id"],)
            ).fetchone()
            if report:
                connection.execute(
                    "UPDATE waste_records SET status='collected' WHERE id=?", (assignment["waste_record_id"],)
                )
                connection.execute(
                    """INSERT INTO report_status_history
                       (waste_record_id,changed_by,old_status,new_status,note)
                       VALUES(?,?,?,'collected','Collection completed')""",
                    (assignment["waste_record_id"], g.user["id"], report["status"]),
                )
        connection.execute(
            "UPDATE smart_bins SET fill_level=0,status='normal',reading_source='manual',reading_at=CURRENT_TIMESTAMP WHERE id=?",
            (assignment["bin_id"],),
        )
        connection.execute(
            "INSERT INTO bin_readings(bin_id,fill_level,source) VALUES(?,0,'manual')",
            (assignment["bin_id"],),
        )
        collection_id = collection.lastrowid
    return jsonify({"id": assignment_id, "status": "completed",
                    "collection_record_id": collection_id, "report_status": "collected"}), 200


@assignments_bp.patch("/<int:assignment_id>/status")
@roles_required("admin")
def cancel_assignment(assignment_id):
    payload = request.get_json(silent=True) or {}
    if payload.get("status") != "cancelled":
        return jsonify({"error": {"message": "Only cancellation is supported here; workers use accept, start, and complete."}}), 400
    with db_connection() as connection:
        assignment = connection.execute(
            "SELECT * FROM collection_assignments WHERE id = ?", (assignment_id,)
        ).fetchone()
        if not assignment:
            return jsonify({"error": {"message": "Assignment not found."}}), 404
        if assignment["status"] in {"completed", "cancelled"}:
            return jsonify({"error": {"message": "This assignment is already closed."}}), 409
        connection.execute("UPDATE collection_assignments SET status='cancelled' WHERE id=?", (assignment_id,))
        if assignment["waste_record_id"] is not None:
            report = connection.execute(
                "SELECT status FROM waste_records WHERE id=?", (assignment["waste_record_id"],)
            ).fetchone()
            if report and report["status"] == "assigned":
                connection.execute("UPDATE waste_records SET status='verified' WHERE id=?", (assignment["waste_record_id"],))
                connection.execute(
                    "INSERT INTO report_status_history(waste_record_id,changed_by,old_status,new_status,note) VALUES(?,?,?,'verified','Assignment cancelled')",
                    (assignment["waste_record_id"], g.user["id"], report["status"]),
                )
    return jsonify({"id": assignment_id, "status": "cancelled"})


@assignments_bp.get("/collections")
@roles_required("admin", "worker")
def collection_records():
    with db_connection() as connection:
        query = """SELECT c.*, b.location AS bin_location, a.waste_record_id
                     FROM collection_records c LEFT JOIN smart_bins b ON b.id = c.bin_id
                     LEFT JOIN collection_assignments a ON a.id = c.assignment_id"""
        params = ()
        if g.user["role"] == "worker":
            query += " WHERE c.worker_id = ?"
            params = (g.user["id"],)
        query += " ORDER BY c.collection_time DESC, c.id DESC"
        rows = connection.execute(query, params).fetchall()
    return jsonify([dict(row) for row in rows])
