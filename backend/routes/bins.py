import math

from flask import Blueprint, jsonify, request

from backend.auth import roles_required
from backend.database import db_connection

bins_bp = Blueprint("bins", __name__, url_prefix="/api/v1/bins")


@bins_bp.get("")
@roles_required("citizen", "admin", "worker")
def list_bins():
    with db_connection() as connection:
        rows = connection.execute(
            "SELECT id, location, latitude, longitude, fill_level, capacity, status, "
            "reading_source, reading_at FROM smart_bins ORDER BY location"
        ).fetchall()
    return jsonify([dict(row) for row in rows])


@bins_bp.get("/nearby")
@roles_required("citizen", "admin", "worker")
def nearby_bins():
    try:
        latitude = float(request.args["latitude"])
        longitude = float(request.args["longitude"])
        radius_km = float(request.args.get("radius_km", 10))
    except (KeyError, ValueError):
        return jsonify({"error": {"message": "latitude and longitude are required numbers."}}), 400
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and 0 < radius_km <= 100):
        return jsonify({"error": {"message": "Coordinates or radius are out of range."}}), 400
    # Bounding box is used for filtering; frontend can calculate display distance.
    lat_delta = radius_km / 111
    lon_delta = radius_km / max(1, 111 * abs(math.cos(math.radians(latitude))))
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT id, location, latitude, longitude, fill_level, capacity, status,
                      reading_source, reading_at
                 FROM smart_bins
                WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?
                ORDER BY fill_level ASC""",
            (latitude - lat_delta, latitude + lat_delta,
             longitude - lon_delta, longitude + lon_delta),
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        lat1, lon1, lat2, lon2 = map(math.radians, (latitude, longitude, item["latitude"], item["longitude"]))
        dlat, dlon = lat2 - lat1, lon2 - lon1
        arc = 2 * math.asin(math.sqrt(
            math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        ))
        item["distance_km"] = round(6371.0 * arc, 2)
        if item["distance_km"] <= radius_km:
            items.append(item)
    return jsonify({"items": items, "source": "stored_bin_readings"})


@bins_bp.post("/<int:bin_id>/readings")
@roles_required("admin")
def add_bin_reading(bin_id):
    payload = request.get_json(silent=True) or {}
    try:
        fill = float(payload.get("fill_level"))
    except (TypeError, ValueError):
        return jsonify({"error": {"message": "fill_level must be numeric."}}), 400
    source = payload.get("source", "simulated")
    if not math.isfinite(fill) or not 0 <= fill <= 100 or source not in {"simulated", "device", "manual"}:
        return jsonify({"error": {"message": "Fill level or reading source is invalid."}}), 400
    with db_connection() as connection:
        if not connection.execute("SELECT 1 FROM smart_bins WHERE id = ?", (bin_id,)).fetchone():
            return jsonify({"error": {"message": "Bin not found."}}), 404
        connection.execute(
            "INSERT INTO bin_readings (bin_id, fill_level, source) VALUES (?, ?, ?)",
            (bin_id, fill, source),
        )
        status = "critical" if fill >= 90 else "high" if fill >= 75 else "normal"
        connection.execute(
            "UPDATE smart_bins SET fill_level = ?, status = ?, reading_source = ?, "
            "reading_at = CURRENT_TIMESTAMP WHERE id = ?",
            (fill, status, source, bin_id),
        )
        reading = connection.execute(
            "SELECT id, bin_id, fill_level, source, recorded_at FROM bin_readings WHERE id = last_insert_rowid()"
        ).fetchone()
    return jsonify(dict(reading)), 201
