import math

from flask import Blueprint, current_app, jsonify, request

from backend.auth import roles_required
from backend.database import db_connection
from backend.services.insights import detect_hotspots, get_circularity_score
from backend.services.bin_prediction import get_bin_fill_predictions
from backend.services.priority import get_ecopriority_queue
from backend.services.operations import forecast_report_volume, plan_collection_route
from backend.services.recycling_analytics import get_recycling_performance

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/v1/admin")


@analytics_bp.get("/bin-predictions")
@roles_required("admin")
def bin_predictions():
    with db_connection() as connection:
        items = get_bin_fill_predictions(connection)
    return jsonify({"items": items, "method": "linear_fill_trend_v1", "source": "bin_readings"})


@analytics_bp.get("/ecopriority")
@roles_required("admin")
def ecopriority():
    with db_connection() as connection:
        items = get_ecopriority_queue(connection)
    return jsonify({"items": items, "method": "rule_based_v1"})


@analytics_bp.get("/hotspots")
@roles_required("admin")
def hotspots():
    radius_meters = current_app.config.get("HOTSPOT_CLUSTER_RADIUS_METERS", 250.0)
    with db_connection() as connection:
        items = detect_hotspots(connection, radius_meters=radius_meters)
    return jsonify({
        "items": items,
        "status": "available" if items else "insufficient_data",
        "clustering_radius_meters": radius_meters,
        "lookback_days": 30,
        "minimum_reports": 3,
        "method": "haversine_connected_components_v1",
        "source": "geocoded_waste_reports",
    })


@analytics_bp.get("/circularity")
@roles_required("admin")
def circularity():
    with db_connection() as connection:
        score = get_circularity_score(connection)
    return jsonify(score)


@analytics_bp.get("/recycling-performance")
@roles_required("admin")
def recycling_performance():
    with db_connection() as connection:
        result = get_recycling_performance(connection)
    return jsonify(result)


@analytics_bp.get("/route-plan")
@roles_required("admin")
def route_plan():
    try:
        latitude = float(request.args["latitude"])
        longitude = float(request.args["longitude"])
        minimum_fill = float(request.args.get("minimum_fill", 70))
        limit = int(request.args.get("limit", 30))
    except (KeyError, ValueError):
        return jsonify({"error": {"message": "latitude and longitude are required numbers."}}), 400
    if not (math.isfinite(latitude) and math.isfinite(longitude) and math.isfinite(minimum_fill)
            and -90 <= latitude <= 90 and -180 <= longitude <= 180
            and 0 <= minimum_fill <= 100 and 1 <= limit <= 100):
        return jsonify({"error": {"message": "Route parameters are out of range."}}), 400
    with db_connection() as connection:
        plan = plan_collection_route(connection, latitude, longitude, minimum_fill, limit)
    return jsonify(plan)


@analytics_bp.get("/waste-forecast")
@roles_required("admin")
def waste_forecast():
    with db_connection() as connection:
        result = forecast_report_volume(connection)
    return jsonify(result)


@analytics_bp.get("/analytics")
@roles_required("admin")
def analytics_summary():
    with db_connection() as connection:
        report_counts = connection.execute(
            "SELECT status, COUNT(*) AS count FROM waste_records GROUP BY status ORDER BY status"
        ).fetchall()
        category_counts = connection.execute(
            """SELECT c.name, COUNT(w.id) AS count
                 FROM waste_categories c LEFT JOIN waste_records w ON w.category_id = c.id
                GROUP BY c.id ORDER BY count DESC, c.name"""
        ).fetchall()
        collection_totals = connection.execute(
            """SELECT substr(collection_time, 1, 10) AS date,
                      COUNT(*) AS collections,
                      COALESCE(SUM(CASE WHEN collected_weight_unit = 'kg'
                                        THEN collected_weight ELSE 0 END), 0) AS collected_weight_kg,
                      SUM(CASE WHEN collected_weight IS NOT NULL
                                    AND collected_weight_unit IS NOT 'kg' THEN 1 ELSE 0 END) AS unknown_unit_records
                 FROM collection_records
                WHERE collection_time >= datetime('now', '-30 days')
                GROUP BY date ORDER BY date"""
        ).fetchall()
        recycling_counts = connection.execute(
            """SELECT c.name,
                      COALESCE(SUM(CASE WHEN r.quantity_unit = 'kg' THEN r.quantity ELSE 0 END), 0) AS quantity_kg,
                      SUM(CASE WHEN r.quantity_unit = 'kg'
                                    AND lower(r.recycling_status) IN ('processed', 'recycled', 'completed')
                               THEN r.quantity ELSE 0 END) AS processed_quantity_kg,
                      SUM(CASE WHEN r.quantity > 0 AND r.quantity_unit IS NOT 'kg' THEN 1 ELSE 0 END) AS unknown_unit_records
                 FROM waste_categories c LEFT JOIN recycling_records r ON r.category_id = c.id
                GROUP BY c.id ORDER BY quantity_kg DESC, c.name"""
        ).fetchall()
        bins = connection.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN fill_level >= 90 THEN 1 ELSE 0 END) AS critical "
            "FROM smart_bins"
        ).fetchone()
    with db_connection() as connection:
        circularity = get_circularity_score(connection)
    return jsonify({
        "reports_by_status": [dict(row) for row in report_counts],
        "reports_by_category": [dict(row) for row in category_counts],
        "collections_daily": [dict(row) for row in collection_totals],
        "recycling_by_category": [dict(row) for row in recycling_counts],
        "bins": dict(bins),
        "circularity": circularity,
        "source": "database",
    })
