"""Explainable EcoPriority scoring based on stored operational records."""

from datetime import datetime, timezone


def _age_hours(timestamp):
    if not timestamp:
        return 0.0
    try:
        value = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - value).total_seconds() / 3600)
    except (TypeError, ValueError):
        return 0.0


def calculate_ecopriority(fill_level, pending_reports=0, oldest_pending_at=None):
    """Return a 0-100 score with a human-readable score breakdown."""
    fill = max(0.0, min(100.0, float(fill_level or 0)))
    age_hours = _age_hours(oldest_pending_at)
    fill_points = fill * 0.65
    report_points = min(25.0, max(0, int(pending_reports)) * 5.0)
    age_points = min(10.0, age_hours / 6.0)
    score = round(min(100.0, fill_points + report_points + age_points), 1)
    if score >= 75:
        label = "urgent"
    elif score >= 45:
        label = "high"
    elif score >= 20:
        label = "normal"
    else:
        label = "low"
    return {
        "score": score,
        "level": label,
        "factors": {
            "fill_level_points": round(fill_points, 1),
            "pending_report_points": round(report_points, 1),
            "wait_time_points": round(age_points, 1),
        },
        "method": "rule_based_v1",
    }


def get_ecopriority_queue(connection):
    bins = connection.execute(
        """
        SELECT b.id, b.location, b.fill_level, b.capacity, b.status,
               b.latitude, b.longitude, b.reading_source, b.reading_at,
               COUNT(w.id) AS pending_reports,
               MIN(w.created_at) AS oldest_pending_at
          FROM smart_bins b
          LEFT JOIN waste_records w ON w.bin_id = b.id AND w.status = 'pending'
         GROUP BY b.id
        """
    ).fetchall()
    result = []
    for row in bins:
        item = dict(row)
        priority = calculate_ecopriority(
            item.get("fill_level"), item.get("pending_reports"), item.get("oldest_pending_at")
        )
        item.update(priority)
        result.append(item)
    return sorted(result, key=lambda item: item["score"], reverse=True)
