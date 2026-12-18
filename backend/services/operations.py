"""Data-gated route planning and short-term report volume estimates."""

from datetime import datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt


def _distance_km(lat1, lon1, lat2, lon2):
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(a))


def plan_collection_route(connection, start_latitude, start_longitude, minimum_fill=70, limit=30):
    rows = connection.execute(
        """SELECT id, location, latitude, longitude, fill_level, status, reading_source, reading_at
             FROM smart_bins WHERE fill_level >= ? ORDER BY fill_level DESC LIMIT 200""",
        (minimum_fill,),
    ).fetchall()
    candidates = [dict(row) for row in rows if row["latitude"] is not None and row["longitude"] is not None]
    without_coordinates = len(rows) - len(candidates)
    route = []
    current = (start_latitude, start_longitude)
    while candidates and len(route) < limit:
        next_stop = min(
            candidates,
            key=lambda item: _distance_km(current[0], current[1], item["latitude"], item["longitude"]),
        )
        leg_km = _distance_km(current[0], current[1], next_stop["latitude"], next_stop["longitude"])
        next_stop["route_order"] = len(route) + 1
        next_stop["distance_from_previous_km"] = round(leg_km, 2)
        route.append(next_stop)
        current = (next_stop["latitude"], next_stop["longitude"])
        candidates.remove(next_stop)
    return {
        "status": "ready" if route else "insufficient_coordinates" if without_coordinates else "no_eligible_bins",
        "items": route,
        "total_straight_line_km": round(sum(item["distance_from_previous_km"] for item in route), 2),
        "excluded_without_coordinates": without_coordinates,
        "minimum_fill": minimum_fill,
        "method": "straight_line_nearest_neighbor_v1",
        "note": "Preview distance is straight-line distance; it does not account for roads or traffic.",
    }


def forecast_report_volume(connection, horizon_weeks=4):
    now = datetime.now(timezone.utc)
    current_monday = (now.date() - timedelta(days=now.weekday()))
    starts = [current_monday - timedelta(weeks=n) for n in reversed(range(12))]
    counts = {week: 0 for week in starts}
    rows = connection.execute(
        "SELECT created_at FROM waste_records WHERE created_at >= datetime('now', '-84 days')"
    ).fetchall()
    for row in rows:
        try:
            created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).date()
        except (AttributeError, TypeError, ValueError):
            continue
        week = created - timedelta(days=created.weekday())
        if week in counts:
            counts[week] += 1
    values = [counts[week] for week in starts]
    active_weeks = sum(1 for value in values if value > 0)
    total_reports = sum(values)
    if active_weeks < 8 or total_reports < 24:
        return {
            "status": "insufficient_data",
            "metric": "report_count_proxy",
            "training_weeks": 12,
            "active_weeks": active_weeks,
            "reports_observed": total_reports,
            "minimum_active_weeks": 8,
            "minimum_reports": 24,
            "method": "linear_trend_v1",
        }

    mean_x = (len(values) - 1) / 2
    mean_y = sum(values) / len(values)
    denominator = sum((x - mean_x) ** 2 for x in range(len(values)))
    slope = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(values)) / denominator
    intercept = mean_y - slope * mean_x
    forecast = []
    for ahead in range(1, horizon_weeks + 1):
        index = len(values) - 1 + ahead
        week = current_monday + timedelta(weeks=ahead)
        forecast.append({"week_start": week.isoformat(), "predicted_reports": round(max(0, intercept + slope * index), 1)})
    return {
        "status": "available",
        "metric": "report_count_proxy",
        "forecast": forecast,
        "historical_weekly_reports": [{"week_start": week.isoformat(), "reports": counts[week]} for week in starts],
        "method": "linear_trend_v1",
        "note": "This forecasts report volume, not waste mass; it is a trend baseline rather than a trained waste-generation model.",
    }
