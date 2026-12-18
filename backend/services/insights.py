"""Data-backed hotspot and circularity calculations."""


def detect_hotspots(connection, minimum_reports=3):
    """Group submitted reports into coarse map cells or normalized locations."""
    rows = connection.execute(
        """
        SELECT id, location, latitude, longitude, status, created_at
          FROM waste_records
         WHERE created_at >= datetime('now', '-30 days')
        """
    ).fetchall()
    groups = {}
    for row in rows:
        item = dict(row)
        lat, lon = item.get("latitude"), item.get("longitude")
        if lat is not None and lon is not None:
            key = ("geo", round(float(lat), 3), round(float(lon), 3))
        else:
            location = " ".join((item.get("location") or "").casefold().split())
            if not location:
                continue
            key = ("location", location)
        group = groups.setdefault(key, {
            "location": item.get("location"), "latitude": lat, "longitude": lon,
            "report_count": 0, "pending_count": 0, "report_ids": [],
        })
        group["report_count"] += 1
        group["pending_count"] += int(item.get("status") == "pending")
        group["report_ids"].append(item["id"])
    hotspots = [
        {**group, "intensity": round(min(1.0, group["report_count"] / (minimum_reports * 2)), 2)}
        for group in groups.values() if group["report_count"] >= minimum_reports
    ]
    return sorted(hotspots, key=lambda h: (h["pending_count"], h["report_count"]), reverse=True)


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
