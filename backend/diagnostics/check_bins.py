from backend.database import get_db_connection

connection = get_db_connection()

bins = connection.execute(
    "SELECT * FROM smart_bins"
).fetchall()

for bin_data in bins:
    print(dict(bin_data))

connection.close()