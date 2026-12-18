"""Data-backed geospatial hotspot and circularity calculations."""

from datetime import datetime, timedelta, timezone
import hashlib
import math


HOTSPOT_RADIUS_METERS = 250.0
HOTSPOT_LOOKBACK_DAYS = 30
HOTSPOT_MINIMUM_REPORTS = 3
EARTH_RADIUS_METERS = 6_371_000.0


def _parse_report_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _valid_coordinates(latitude, longitude):
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _haversine_meters(first, second):
    lat1, lon1 = map(math.radians, first)
    lat2, lon2 = map(math.radians, second)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    haversine = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_METERS * math.asin(math.sqrt(min(1.0, haversine)))


def _cluster_indices(points, radius_meters):
    """Return connected components where each edge is within the radius."""
    parents = list(range(len(points)))

    def find(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for right in range(len(points)):
        for left in range(right):
            if _haversine_meters(points[left]["coordinates"], points[right]["coordinates"]) <= radius_meters:
                root_left, root_right = find(left), find(right)
                if root_left != root_right:
                    parents[root_right] = root_left

    groups = {}
    for index in range(len(points)):
        groups.setdefault(find(index), []).append(points[index])
    return list(groups.values())


def _centroid(reports):
    # Average unit vectors so longitude remains correct around the antimeridian.
    vectors = []
    for report in reports:
        lat, lon = map(math.radians, report["coordinates"])
        vectors.append((math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)))
    x = sum(vector[0] for vector in vectors)
    y = sum(vector[1] for vector in vectors)
    z = sum(vector[2] for vector in vectors)
    longitude = math.degrees(math.atan2(y, x))
    latitude = math.degrees(math.atan2(z, math.hypot(x, y)))
    return round(latitude, 6), round(longitude, 6)


def _severity(report_count, newest, now):
    age_hours = max(0.0, (now - newest).total_seconds() / 3600)
    frequency_points = min(50, report_count * 5)
    if age_hours <= 24:
        recency_points, recency_label = 50, "within the last 24 hours"
    elif age_hours <= 72:
        recency_points, recency_label = 35, "within the last 3 days"
    elif age_hours <= 24 * 7:
        recency_points, recency_label = 20, "within the last 7 days"
    else:
        recency_points, recency_label = 5, "more than 7 days ago"
    score = frequency_points + recency_points
    severity = "critical" if score >= 85 else "high" if score >= 65 else "medium" if score >= 45 else "low"
    explanation = (
        f"{report_count} reports contribute {frequency_points}/50 frequency points; "
        f"the newest is {recency_label} ({recency_points}/50 recency points), "
        f"for a rule-based score of {score}/100 ({severity} severity)."
    )
    return severity, score, explanation


def detect_hotspots(connection, minimum_reports=HOTSPOT_MINIMUM_REPORTS,
                    radius_meters=HOTSPOT_RADIUS_METERS,
                    lookback_days=HOTSPOT_LOOKBACK_DAYS, now=None):
    """Cluster recent, geocoded reports by Haversine distance.

    Components use single-linkage connectivity: reports join when connected by
    one or more pairwise links no longer than ``radius_meters``. Consequently,
    a cluster's full diameter may exceed the configured radius.
    """
    try:
        radius_meters = float(radius_meters)
        lookback_days = int(lookback_days)
        minimum_reports = int(minimum_reports)
    except (TypeError, ValueError):
        raise ValueError("Hotspot radius, lookback, and minimum report count must be numeric.")
    if not math.isfinite(radius_meters) or radius_meters <= 0 or lookback_days <= 0 or minimum_reports <= 0:
        raise ValueError("Hotspot radius, lookback, and minimum report count must be positive.")

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(days=lookback_days)
    sqlite_now = now.strftime("%Y-%m-%d %H:%M:%S")
    sqlite_cutoff = cutoff.strftime("%Y-%m-%d %H:%M:%S")
    rows = connection.execute(
        """
        SELECT w.id, w.location, w.latitude, w.longitude, w.status, w.created_at,
               w.category_id, c.name AS category_name
          FROM waste_records AS w
          LEFT JOIN waste_categories AS c ON c.id = w.category_id
         WHERE datetime(w.created_at) >= datetime(?)
           AND datetime(w.created_at) <= datetime(?)
         ORDER BY w.id
        """,
        (sqlite_cutoff, sqlite_now),
    ).fetchall()

    points = []
    for row in rows:
        coordinates = _valid_coordinates(row["latitude"], row["longitude"])
        timestamp = _parse_report_time(row["created_at"])
        if coordinates is None or timestamp is None:
            continue
        report = dict(row)
        report["coordinates"] = coordinates
        report["parsed_time"] = timestamp
        points.append(report)

    hotspots = []
    for reports in _cluster_indices(points, radius_meters):
        if len(reports) < minimum_reports:
            continue
        latitude, longitude = _centroid(reports)
        timestamps = [report["parsed_time"] for report in reports]
        oldest = min(timestamps)
        newest = max(timestamps)
        severity, severity_score, explanation = _severity(len(reports), newest, now)
        category_counts = {}
        pending_count = 0
        for report in reports:
            if report["status"] == "pending":
                pending_count += 1
            category_id = report["category_id"]
            category_name = report["category_name"]
            if category_id is not None and category_name:
                item = category_counts.setdefault(category_id, {"category_id": category_id,
                                                                  "name": category_name,
                                                                  "report_count": 0})
                item["report_count"] += 1
        report_ids = sorted(report["id"] for report in reports)
        signature = ",".join(str(report_id) for report_id in report_ids).encode("ascii")
        hotspot_id = "hotspot-" + hashlib.sha256(signature).hexdigest()[:16]
        hotspots.append({
            "hotspot_id": hotspot_id,
            "location": f"Geographic cluster near {latitude:.5f}, {longitude:.5f}",
            "latitude": latitude,
            "longitude": longitude,
            "report_count": len(reports),
            "pending_count": pending_count,
            "report_ids": report_ids,
            "waste_categories": sorted(category_counts.values(),
                                        key=lambda category: (-category["report_count"], category["name"].casefold())),
            "most_recent_report_at": max(reports, key=lambda report: report["parsed_time"])["created_at"],
            "oldest_report_at": min(reports, key=lambda report: report["parsed_time"])["created_at"],
            "severity": severity,
            "severity_score": severity_score,
            "explanation": explanation,
            "intensity": round(severity_score / 100, 2),
        })
    return sorted(hotspots, key=lambda hotspot: (
        {"critical": 0, "high": 1, "medium": 2, "low": 3}[hotspot["severity"]],
        -hotspot["report_count"], hotspot["hotspot_id"],
    ))


def get_circularity_score(connection):
    """Calculate processed recycled quantity as a share of recorded collected mass."""
    collection = connection.execute(
        """SELECT COALESCE(SUM(CASE WHEN collected_weight_unit = 'kg' THEN collected_weight ELSE 0 END), 0) AS total,
                  SUM(CASE WHEN collected_weight IS NOT NULL AND collected_weight > 0
                                AND collected_weight_unit IS NOT 'kg' THEN 1 ELSE 0 END) AS unknown_units
             FROM collection_records"""
    ).fetchone()
    recycled = connection.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN r.quantity_unit = 'kg' THEN r.quantity ELSE 0 END), 0) AS total,
               SUM(CASE WHEN r.quantity > 0 AND r.quantity_unit IS NOT 'kg' THEN 1 ELSE 0 END) AS unknown_units
          FROM recycling_records r
         WHERE lower(r.recycling_status) IN ('processed', 'recycled', 'completed')
        """
    ).fetchone()
    collected_kg = float(collection["total"] or 0)
    recycled_kg = float(recycled["total"] or 0)
    unknown_units = int(collection["unknown_units"] or 0) + int(recycled["unknown_units"] or 0)
    exceeds_collected = recycled_kg > collected_kg if collected_kg else False
    score = round(recycled_kg / collected_kg * 100, 1) if collected_kg and not unknown_units and not exceeds_collected else None
    return {
        "score": score,
        "unit": "percent",
        "basis": "recycled quantity / collected weight; quantities must be in kg",
        "collected_weight_kg": round(collected_kg, 2),
        "recycled_quantity_kg": round(recycled_kg, 2),
        "status": "available" if collected_kg and not unknown_units and not exceeds_collected else (
            "unit_metadata_missing" if unknown_units else (
                "recycled_exceeds_collected" if exceeds_collected else "insufficient_data"
            )
        ),
        "data_quality_warning": "Recorded recycled kg exceeds recorded collected kg." if exceeds_collected else None,
        "records_missing_unit": unknown_units,
    }
