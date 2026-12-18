"""Data-gated route planning and short-term report volume estimates."""

from datetime import datetime, timedelta, timezone
import math
from math import asin, cos, radians, sin, sqrt

from backend.services.priority import get_ecopriority_queue


UNAVAILABLE_BIN_STATUSES = frozenset({"cancelled", "unavailable", "inactive", "offline", "maintenance"})


def _distance_km(lat1, lon1, lat2, lon2):
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(min(1.0, max(0.0, a))))


def _finite_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _validate_bin_coordinates(latitude, longitude):
    lat_empty = latitude is None or (isinstance(latitude, str) and not latitude.strip())
    lon_empty = longitude is None or (isinstance(longitude, str) and not longitude.strip())
    if lat_empty and lon_empty:
        return None, "missing_coordinates"
    lat = _finite_number(latitude)
    lon = _finite_number(longitude)
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, "invalid_coordinates"
    return (lat, lon), None


def plan_collection_route(connection, start_latitude, start_longitude, minimum_fill=70, limit=30):
    start_lat = _finite_number(start_latitude)
    start_lon = _finite_number(start_longitude)
    min_fill = _finite_number(minimum_fill)
    if start_lat is None or start_lon is None or not (-90 <= start_lat <= 90 and -180 <= start_lon <= 180):
        raise ValueError("start_latitude and start_longitude must be finite coordinates in valid ranges.")
    if min_fill is None or not (0 <= min_fill <= 100):
        raise ValueError("minimum_fill must be between 0 and 100.")
    if isinstance(limit, bool):
        raise ValueError("limit must be an integer between 1 and 100.")
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit must be an integer between 1 and 100.")
    if not (1 <= limit <= 100):
        raise ValueError("limit must be between 1 and 100.")

    priority_bins = get_ecopriority_queue(connection)
    excluded_counts = {
        "missing_coordinates": 0,
        "invalid_coordinates": 0,
        "below_minimum_fill": 0,
        "unavailable_status": 0,
        "over_limit": 0,
    }
    excluded_bins = []
    eligible = []

    for item in priority_bins:
        status = str(item.get("status") or "").strip().lower()
        fill = _finite_number(item.get("fill_level"))
        score = float(item.get("score") or 0.0)

        if status in UNAVAILABLE_BIN_STATUSES:
            excluded_counts["unavailable_status"] += 1
            excluded_bins.append({
                "id": item["id"],
                "location": item.get("location"),
                "reason": "unavailable_status",
                "fill_level": item.get("fill_level"),
                "priority_score": score,
            })
            continue

        if fill is None or fill < min_fill:
            excluded_counts["below_minimum_fill"] += 1
            excluded_bins.append({
                "id": item["id"],
                "location": item.get("location"),
                "reason": "below_minimum_fill",
                "fill_level": item.get("fill_level"),
                "priority_score": score,
            })
            continue

        coords, coord_error = _validate_bin_coordinates(item.get("latitude"), item.get("longitude"))
        if coord_error is not None:
            excluded_counts[coord_error] += 1
            excluded_bins.append({
                "id": item["id"],
                "location": item.get("location"),
                "reason": coord_error,
                "fill_level": fill,
                "priority_score": score,
            })
            continue

        candidate = dict(item)
        candidate["latitude"] = coords[0]
        candidate["longitude"] = coords[1]
        candidate["fill_level"] = fill
        candidate["priority_score"] = score
        candidate["priority_level"] = item.get("level")
        eligible.append(candidate)

    eligible.sort(key=lambda item: (-item["priority_score"], -item["fill_level"], item["id"]))
    candidates = eligible[:limit]
    for overflow in eligible[limit:]:
        excluded_counts["over_limit"] += 1
        excluded_bins.append({
            "id": overflow["id"],
            "location": overflow.get("location"),
            "reason": "over_limit",
            "fill_level": overflow["fill_level"],
            "priority_score": overflow["priority_score"],
        })

    route = []
    current = (start_lat, start_lon)
    cumulative_km = 0.0
    while candidates:
        next_stop = min(
            candidates,
            key=lambda item: (
                _distance_km(current[0], current[1], item["latitude"], item["longitude"]),
                -item["priority_score"],
                -item["fill_level"],
                item["id"],
            ),
        )
        leg_km = round(_distance_km(current[0], current[1], next_stop["latitude"], next_stop["longitude"]), 2)
        cumulative_km = round(cumulative_km + leg_km, 2)
        stop = {
            "id": next_stop["id"],
            "bin_id": next_stop["id"],
            "location": next_stop["location"],
            "latitude": next_stop["latitude"],
            "longitude": next_stop["longitude"],
            "fill_level": next_stop["fill_level"],
            "status": next_stop.get("status"),
            "reading_source": next_stop.get("reading_source"),
            "reading_at": next_stop.get("reading_at"),
            "pending_reports": int(next_stop.get("pending_reports") or 0),
            "priority_score": next_stop["priority_score"],
            "score": next_stop["priority_score"],
            "priority_level": next_stop["priority_level"],
            "priority_factors": next_stop.get("factors"),
            "route_order": len(route) + 1,
            "distance_from_previous_km": leg_km,
            "cumulative_distance_km": cumulative_km,
        }
        route.append(stop)
        current = (stop["latitude"], stop["longitude"])
        candidates.remove(next_stop)

    without_coordinates = excluded_counts["missing_coordinates"] + excluded_counts["invalid_coordinates"]
    return {
        "status": "ready" if route else "insufficient_coordinates" if without_coordinates else "no_eligible_bins",
        "start": {"latitude": start_lat, "longitude": start_lon},
        "items": route,
        "total_straight_line_km": round(sum(item["distance_from_previous_km"] for item in route), 2),
        "excluded_without_coordinates": without_coordinates,
        "excluded_counts": excluded_counts,
        "excluded_bins": excluded_bins,
        "minimum_fill": min_fill,
        "limit": limit,
        "method": "ecopriority_nearest_neighbor_v1",
        "note": "Estimated straight-line route — not road navigation.",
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
