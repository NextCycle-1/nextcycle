from backend.database import get_db_connection

connection = get_db_connection()

categories = connection.execute(
    "SELECT * FROM waste_categories"
).fetchall()

print("\nECOSORT WASTE CATEGORIES\n")

for category in categories:
    print(
        category["id"],
        category["name"],
        category["disposal_method"]
    )

connection.close()