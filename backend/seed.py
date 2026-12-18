from backend.database import get_db_connection


def seed_waste_categories():

    categories = [
        ("Plastic", 1, "Plastic recycling"),
        ("Paper", 1, "Paper recycling"),
        ("Metal", 1, "Metal recycling"),
        ("Glass", 1, "Glass recycling"),
        ("Organic", 0, "Composting"),
        ("E-waste", 1, "Authorised e-waste recycling"),
        ("Hazardous", 0, "Specialised disposal"),
        ("Cardboard", 1, "Cardboard recycling")
    ]

    connection = get_db_connection()

    connection.executemany("""
        INSERT OR IGNORE INTO waste_categories
        (name, recyclable, disposal_method)
        VALUES (?, ?, ?)
    """, categories)

    connection.commit()
    connection.close()

    print("Waste categories added successfully!")


if __name__ == "__main__":
    seed_waste_categories()