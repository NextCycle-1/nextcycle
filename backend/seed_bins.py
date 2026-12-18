"""Add the demo bin locations once; never overwrite existing readings or rows."""

from backend.database import db_connection, initialize_database


def seed_smart_bins():
    bins = [
        ("Kalyan Station", 92, 100),
        ("Birla College", 45, 100),
        ("Khadakpada", 78, 150),
        ("Shahad", 25, 100),
        ("Durgadi Fort", 97, 150),
    ]

    initialize_database()
    added = 0
    with db_connection() as connection:
        for location, fill_level, capacity in bins:
            exists = connection.execute(
                "SELECT id FROM smart_bins WHERE location = ? COLLATE NOCASE LIMIT 1",
                (location,),
            ).fetchone()
            if exists:
                continue
            status = "critical" if fill_level >= 90 else "high" if fill_level >= 75 else "normal"
            cursor = connection.execute(
                """INSERT INTO smart_bins
                   (location, fill_level, capacity, status, reading_source, reading_at)
                   VALUES (?, ?, ?, ?, 'simulated', CURRENT_TIMESTAMP)""",
                (location, fill_level, capacity, status),
            )
            connection.execute(
                "INSERT INTO bin_readings (bin_id, fill_level, source) VALUES (?, ?, 'simulated')",
                (cursor.lastrowid, fill_level),
            )
            added += 1

    print(f"Added {added} simulated smart bin(s); existing locations and readings were preserved.")


if __name__ == "__main__":
    seed_smart_bins()
