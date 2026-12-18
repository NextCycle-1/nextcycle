"""Data-backed recycling performance analytics using stored kg records."""

from datetime import datetime, timedelta, timezone
import math


PROCESSED_STATUSES = frozenset({"processed", "recycled", "completed"})
KG_UNIT = "kg"


def _normalize_unit(value):
    if value is None or not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized or None


def _finite_number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _parse_collection_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_processed(status):
    return isinstance(status, str) and status.strip().lower() in PROCESSED_STATUSES


def _week_bounds(dt):
    week_start = dt.date() - timedelta(days=dt.weekday())
    iso_year, iso_week, _ = dt.isocalendar()
    return week_start.isoformat(), f"{iso_year}-W{iso_week:02d}"


def _rate_result(processed_kg, collected_kg, unknown_units):
    if unknown_units > 0:
        return None, "unit_metadata_missing"
    if collected_kg <= 0:
        return None, "insufficient_data"
    if processed_kg > collected_kg:
        return None, "recycled_exceeds_collected"
    return round(processed_kg / collected_kg * 100.0, 2), "available"


def _new_bucket():
    return {
        "collected_weight_kg": 0.0,
        "processed_recycled_mass_kg": 0.0,
        "unprocessed_quantity_kg": 0.0,
        "collection_count": 0,
        "processed_records": 0,
        "unprocessed_records": 0,
        "unknown_unit_records": 0,
    }


def _finalize_bucket(bucket, extra):
    collected_kg = round(bucket["collected_weight_kg"], 2)
    processed_kg = round(bucket["processed_recycled_mass_kg"], 2)
    unprocessed_kg = round(bucket["unprocessed_quantity_kg"], 2)
    rate, rate_status = _rate_result(
        bucket["processed_recycled_mass_kg"],
        bucket["collected_weight_kg"],
        bucket["unknown_unit_records"],
    )
    return {
        **extra,
        "collected_weight_kg": collected_kg,
        "processed_recycled_mass_kg": processed_kg,
        "unprocessed_quantity_kg": unprocessed_kg,
        "collection_count": bucket["collection_count"],
        "processed_records": bucket["processed_records"],
        "unprocessed_records": bucket["unprocessed_records"],
        "unknown_unit_records": bucket["unknown_unit_records"],
        "recycling_rate": rate,
        "recycling_rate_status": rate_status,
    }


def get_recycling_performance(connection):
    """Compute recycling performance metrics strictly from kg records.

    - Only records with recycling_status in PROCESSED_STATUSES count toward
      processed recycled mass.
    - Non-kg or missing units are never silently converted; they are counted
      under unknown_unit_* fields and withhold percentage rates.
    - Date-based aggregation uses collection_records.collection_time only.
    - Composting is not combined with recycling.
    - Recycling rate is calculated separately from the Circularity Score.
    """
    categories = connection.execute(
        "SELECT id, name, recyclable, disposal_method FROM waste_categories ORDER BY name, id"
    ).fetchall()
    category_map = {}
    for row in categories:
        category_map[row["id"]] = {
            "category_id": row["id"],
            "name": row["name"],
            "recyclable": bool(row["recyclable"]),
            "disposal_method": row["disposal_method"],
            "processed_quantity_kg": 0.0,
            "unprocessed_quantity_kg": 0.0,
            "total_quantity_kg": 0.0,
            "processed_records": 0,
            "unprocessed_records": 0,
            "unknown_unit_records": 0,
        }

    collections = connection.execute(
        """SELECT id, collected_weight, collected_weight_unit, collection_time
             FROM collection_records
            ORDER BY id"""
    ).fetchall()

    total_collected_kg = 0.0
    collection_count = len(collections)
    unknown_unit_collections = 0
    invalid_timestamp_collections = 0
    daily = {}
    weekly = {}

    for row in collections:
        weight = _finite_number(row["collected_weight"])
        unit = _normalize_unit(row["collected_weight_unit"])
        parsed_time = _parse_collection_time(row["collection_time"])
        is_unknown_unit = weight is not None and weight > 0 and unit != KG_UNIT
        is_valid_kg = weight is not None and weight > 0 and unit == KG_UNIT

        if is_valid_kg:
            total_collected_kg += weight
        elif is_unknown_unit:
            unknown_unit_collections += 1

        if parsed_time is None:
            invalid_timestamp_collections += 1
            continue

        day_key = parsed_time.date().isoformat()
        week_start, iso_week = _week_bounds(parsed_time)
        day_bucket = daily.setdefault(day_key, _new_bucket())
        week_bucket = weekly.setdefault((week_start, iso_week), _new_bucket())
        day_bucket["collection_count"] += 1
        week_bucket["collection_count"] += 1
        if is_valid_kg:
            day_bucket["collected_weight_kg"] += weight
            week_bucket["collected_weight_kg"] += weight
        elif is_unknown_unit:
            day_bucket["unknown_unit_records"] += 1
            week_bucket["unknown_unit_records"] += 1

    recycling_rows = connection.execute(
        """SELECT r.id, r.collection_id, r.category_id, r.quantity,
                  r.quantity_unit, r.recycling_status,
                  c.collection_time,
                  wc.name AS category_name, wc.recyclable AS category_recyclable,
                  wc.disposal_method AS category_disposal_method
             FROM recycling_records r
             LEFT JOIN collection_records c ON c.id = r.collection_id
             LEFT JOIN waste_categories wc ON wc.id = r.category_id
            ORDER BY r.id"""
    ).fetchall()

    total_processed_kg = 0.0
    total_unprocessed_kg = 0.0
    processed_records = 0
    unprocessed_records = 0
    unknown_unit_recycling = 0
    invalid_timestamp_recycling = 0

    for row in recycling_rows:
        quantity = _finite_number(row["quantity"])
        unit = _normalize_unit(row["quantity_unit"])
        processed = _is_processed(row["recycling_status"])
        is_unknown_unit = quantity is not None and quantity > 0 and unit != KG_UNIT
        is_valid_kg = quantity is not None and quantity > 0 and unit == KG_UNIT

        if processed:
            processed_records += 1
        else:
            unprocessed_records += 1

        if is_valid_kg:
            if processed:
                total_processed_kg += quantity
            else:
                total_unprocessed_kg += quantity
        elif is_unknown_unit:
            unknown_unit_recycling += 1

        cat_id = row["category_id"]
        if cat_id not in category_map:
            category_map[cat_id] = {
                "category_id": cat_id,
                "name": row["category_name"] or "Uncategorized",
                "recyclable": bool(row["category_recyclable"]) if row["category_recyclable"] is not None else False,
                "disposal_method": row["category_disposal_method"],
                "processed_quantity_kg": 0.0,
                "unprocessed_quantity_kg": 0.0,
                "total_quantity_kg": 0.0,
                "processed_records": 0,
                "unprocessed_records": 0,
                "unknown_unit_records": 0,
            }
        cat = category_map[cat_id]
        if processed:
            cat["processed_records"] += 1
        else:
            cat["unprocessed_records"] += 1
        if is_valid_kg:
            cat["total_quantity_kg"] += quantity
            if processed:
                cat["processed_quantity_kg"] += quantity
            else:
                cat["unprocessed_quantity_kg"] += quantity
        elif is_unknown_unit:
            cat["unknown_unit_records"] += 1

        parsed_time = _parse_collection_time(row["collection_time"])
        if parsed_time is None:
            invalid_timestamp_recycling += 1
            continue

        day_key = parsed_time.date().isoformat()
        week_start, iso_week = _week_bounds(parsed_time)
        day_bucket = daily.setdefault(day_key, _new_bucket())
        week_bucket = weekly.setdefault((week_start, iso_week), _new_bucket())
        if processed:
            day_bucket["processed_records"] += 1
            week_bucket["processed_records"] += 1
        else:
            day_bucket["unprocessed_records"] += 1
            week_bucket["unprocessed_records"] += 1
        if is_valid_kg:
            if processed:
                day_bucket["processed_recycled_mass_kg"] += quantity
                week_bucket["processed_recycled_mass_kg"] += quantity
            else:
                day_bucket["unprocessed_quantity_kg"] += quantity
                week_bucket["unprocessed_quantity_kg"] += quantity
        elif is_unknown_unit:
            day_bucket["unknown_unit_records"] += 1
            week_bucket["unknown_unit_records"] += 1

    unknown_unit_total = unknown_unit_collections + unknown_unit_recycling
    recycling_rate, recycling_rate_status = _rate_result(
        total_processed_kg, total_collected_kg, unknown_unit_total
    )

    warnings = []
    if unknown_unit_total > 0:
        warnings.append(
            f"{unknown_unit_total} record(s) have missing or unsupported units and were excluded from kg totals."
        )
    if total_collected_kg > 0 and total_processed_kg > total_collected_kg:
        warnings.append(
            "Processed recycled mass (kg) exceeds total collected mass (kg); recycling rate is withheld."
        )
    unlinked_ts = invalid_timestamp_collections + invalid_timestamp_recycling
    if unlinked_ts > 0:
        warnings.append(
            f"{unlinked_ts} record(s) had missing or invalid collection timestamps and were excluded from date trends."
        )

    category_performance = []
    for cat in category_map.values():
        processed_kg = round(cat["processed_quantity_kg"], 2)
        unprocessed_kg = round(cat["unprocessed_quantity_kg"], 2)
        total_kg = round(cat["total_quantity_kg"], 2)
        share_pct = (
            round(cat["processed_quantity_kg"] / total_processed_kg * 100.0, 2)
            if total_processed_kg > 0
            else None
        )
        category_performance.append({
            "category_id": cat["category_id"],
            "name": cat["name"],
            "recyclable": cat["recyclable"],
            "disposal_method": cat["disposal_method"],
            "processed_quantity_kg": processed_kg,
            "unprocessed_quantity_kg": unprocessed_kg,
            "total_quantity_kg": total_kg,
            "processed_records": cat["processed_records"],
            "unprocessed_records": cat["unprocessed_records"],
            "unknown_unit_records": cat["unknown_unit_records"],
            "share_of_processed_pct": share_pct,
        })
    category_performance.sort(
        key=lambda item: (-item["processed_quantity_kg"], -item["total_quantity_kg"], item["name"].casefold())
    )

    daily_trends = [
        _finalize_bucket(bucket, {"date": day_key})
        for day_key, bucket in sorted(daily.items())
    ]
    weekly_trends = [
        _finalize_bucket(bucket, {"week_start": week_start, "iso_week": iso_week})
        for (week_start, iso_week), bucket in sorted(weekly.items())
    ]

    overall_status = recycling_rate_status

    return {
        "status": overall_status,
        "source": "database",
        "method": "recycling_performance_v1",
        "unit": KG_UNIT,
        "timestamp_basis": "collection_records.collection_time",
        "processed_statuses": sorted(PROCESSED_STATUSES),
        "composting_note": (
            "Composting is not combined with recycling; only explicitly processed recycling records are counted."
        ),
        "summary": {
            "total_collected_mass_kg": round(total_collected_kg, 2),
            "total_processed_recycled_mass_kg": round(total_processed_kg, 2),
            "total_unprocessed_quantity_kg": round(total_unprocessed_kg, 2),
            "recycling_rate": recycling_rate,
            "recycling_rate_unit": "percent",
            "recycling_rate_status": recycling_rate_status,
            "recycling_rate_formula": "processed_recycled_mass_kg / total_collected_mass_kg * 100",
            "collection_records": collection_count,
            "recycling_records_total": len(recycling_rows),
            "processed_records": processed_records,
            "unprocessed_records": unprocessed_records,
            "unknown_unit_collection_records": unknown_unit_collections,
            "unknown_unit_recycling_records": unknown_unit_recycling,
            "unknown_unit_records": unknown_unit_total,
            "unlinked_or_invalid_timestamp_records": unlinked_ts,
        },
        "category_performance": category_performance,
        "daily_trends": daily_trends,
        "weekly_trends": weekly_trends,
        "data_quality_warnings": warnings,
    }
