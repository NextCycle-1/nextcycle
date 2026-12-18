"""Sustainability guidance grounded in categories and the user's records."""


def citizen_waste_guidance(connection, user_id):
    rows = connection.execute(
        """SELECT c.id, c.name, c.recyclable, c.disposal_method,
                  COUNT(*) AS report_count,
                  SUM(CASE WHEN w.category_id IS NULL THEN 1 ELSE 0 END) AS ai_sourced_count
             FROM waste_records w
             LEFT JOIN ai_classification_records a ON a.id = (
                 SELECT a2.id FROM ai_classification_records a2
                  WHERE a2.waste_record_id = w.id ORDER BY a2.id DESC LIMIT 1
             )
             JOIN waste_categories c ON c.id = COALESCE(w.category_id, a.predicted_category_id)
            WHERE w.reporter_id = ?
              AND (w.category_id IS NOT NULL OR
                   (a.predicted_category_id IS NOT NULL AND a.confidence >= 0.75))
            GROUP BY c.id ORDER BY report_count DESC, c.name LIMIT 5""",
        (user_id,),
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        if item["recyclable"]:
            action = f"Keep {item['name'].lower()} separate from mixed waste and use an approved recycling collection point."
        else:
            action = item.get("disposal_method") or "Follow your local authority's disposal guidance for this material."
        items.append({
            "category_id": item["id"],
            "category": item["name"],
            "based_on_report_count": item["report_count"],
            "based_on_ai_predictions": item["ai_sourced_count"],
            "recyclable": bool(item["recyclable"]),
            "disposal_method": item["disposal_method"],
            "suggested_action": action,
        })
    return {"items": items, "source": "citizen_report_categories", "status": "available" if items else "insufficient_data"}
