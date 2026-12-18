"""Explainable fill-level trend estimates from recorded bin observations.

Device and manual readings are eligible for estimating accumulation. Simulated
readings are reported as excluded because they do not describe observed waste
generation.
"""

from datetime import datetime, timedelta, timezone
import math


SUITABLE_SOURCES = frozenset({"device", "manual"})
CRITICAL_FILL = 90.0


def _parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


def _fill_value(value):
    try:
        fill = float(value)
    except (TypeError, ValueError):
        return None
    return fill if math.isfinite(fill) and 0 <= fill <= 100 else None


def _confidence(observation_count, span_hours):
    if observation_count >= 5 and span_hours >= 24:
        return "high"
    if observation_count >= 3 and span_hours >= 6:
        return "medium"
    return "low"


def _urgency(hours):
    if hours <= 6:
        return "critical"
    if hours <= 24:
        return "high"
    if hours <= 72:
        return "medium"
    return "low"


def _linear_rate(observations):
    """Return OLS slope in percentage points per hour and observation span."""
    first_timestamp = min(item[0] for item in observations)
    points = [((timestamp - first_timestamp).total_seconds() / 3600, fill)
              for timestamp, fill in observations]
    mean_x = sum(x for x, _ in points) / len(points)
    mean_y = sum(y for _, y in points) / len(points)
    denominator = sum((x - mean_x) ** 2 for x, _ in points)
    if denominator <= 0:
        return None, 0.0
    slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / denominator
    span_hours = (max(item[0] for item in observations) - first_timestamp).total_seconds() / 3600
    return slope, span_hours


def get_bin_fill_predictions(connection, now=None):
    """Build one prediction record for every bin, without changing stored data."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    bins = connection.execute(
        """SELECT id, location, fill_level, reading_source
             FROM smart_bins ORDER BY id"""
    ).fetchall()
    readings = connection.execute(
        """SELECT bin_id, fill_level, source, recorded_at
             FROM bin_readings ORDER BY bin_id, recorded_at, id"""
    ).fetchall()
    readings_by_bin = {}
    for reading in readings:
        readings_by_bin.setdefault(reading["bin_id"], []).append(reading)

    predictions = []
    for bin_row in bins:
        bin_id = bin_row["id"]
        current_fill = _fill_value(bin_row["fill_level"])
        source = bin_row["reading_source"] or "unknown"
        eligible = []
        excluded_count = 0
        excluded_sources = set()
        exclusion_reasons = {}

        for reading in readings_by_bin.get(bin_id, []):
            fill = _fill_value(reading["fill_level"])
            timestamp = _parse_timestamp(reading["recorded_at"])
            reason = None
            if reading["source"] not in SUITABLE_SOURCES:
                reason = "unsuitable_source"
            elif fill is None:
                reason = "invalid_fill_level"
            elif timestamp is None:
                reason = "invalid_timestamp"
            if reason:
                excluded_count += 1
                excluded_sources.add(reading["source"] or "unknown")
                exclusion_reasons[reason] = exclusion_reasons.get(reason, 0) + 1
                continue
            eligible.append((timestamp, fill))

        # Combine simultaneous samples so they do not overweight one instant.
        fills_by_timestamp = {}
        for timestamp, fill in eligible:
            fills_by_timestamp.setdefault(timestamp, []).append(fill)
        observations = sorted(
            (timestamp, sum(fills) / len(fills))
            for timestamp, fills in fills_by_timestamp.items()
        )

        result = {
            "bin_id": bin_id,
            "location": bin_row["location"],
            "current_fill": current_fill,
            "filling_rate_per_hour": None,
            "predicted_hours_to_90": None,
            "predicted_critical_at": None,
            "urgency": "unknown",
            "confidence": "low",
            "reading_source": source,
            "prediction_status": "insufficient_data",
            "valid_reading_count": len(eligible),
            "distinct_timestamp_count": len(observations),
            "excluded_reading_count": excluded_count,
            "excluded_reading_sources": sorted(excluded_sources),
            "excluded_reading_reasons": exclusion_reasons,
        }

        if current_fill is not None and current_fill >= CRITICAL_FILL:
            result.update({
                "predicted_hours_to_90": 0.0,
                "predicted_critical_at": now.isoformat(),
                "urgency": "critical",
                "prediction_status": "already_critical",
            })

        if len(observations) < 2:
            predictions.append(result)
            continue

        rate, span_hours = _linear_rate(observations)
        if rate is None or not math.isfinite(rate):
            predictions.append(result)
            continue

        result["filling_rate_per_hour"] = round(rate, 4)
        result["confidence"] = _confidence(len(observations), span_hours)

        if current_fill is not None and current_fill >= CRITICAL_FILL:
            predictions.append(result)
            continue
        if current_fill is None:
            result["prediction_status"] = "insufficient_data"
        elif rate <= 0:
            result["prediction_status"] = "non_increasing"
            result["urgency"] = "decreasing" if rate < 0 else "low"
        else:
            hours = (CRITICAL_FILL - current_fill) / rate
            if not math.isfinite(hours) or hours < 0:
                result["prediction_status"] = "insufficient_data"
            else:
                try:
                    critical_at = now + timedelta(hours=hours)
                except (OverflowError, ValueError):
                    result.update({
                        "predicted_hours_to_90": round(hours, 2),
                        "urgency": _urgency(hours),
                        "prediction_status": "beyond_datetime_range",
                    })
                    predictions.append(result)
                    continue
                result.update({
                    "predicted_hours_to_90": round(hours, 2),
                    "predicted_critical_at": critical_at.isoformat(),
                    "urgency": _urgency(hours),
                    "prediction_status": "available",
                })
        predictions.append(result)

    return predictions
