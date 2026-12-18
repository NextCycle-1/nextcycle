"""Provision the initial administrator interactively; never accepts a CLI password."""

import getpass
import sqlite3

from werkzeug.security import generate_password_hash

from backend.database import db_connection, initialize_database


def main():
    full_name = input("Administrator name: ").strip()
    email = input("Administrator email: ").strip().lower()
    if not full_name or len(full_name) > 100 or "@" not in email or len(email) > 254:
        raise SystemExit("A valid name and email are required.")
    password = getpass.getpass("Administrator password (10+ characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")
    if len(password) < 10 or len(password) > 256:
        raise SystemExit("Password must be between 10 and 256 characters.")

    initialize_database()
    try:
        with db_connection() as connection:
            connection.execute(
                "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, 'admin')",
                (full_name, email, generate_password_hash(password)),
            )
    except sqlite3.IntegrityError:
        raise SystemExit("That email already has an account; no account was created.")
    print("Administrator account created. Sign in through the app; the password was not displayed.")


if __name__ == "__main__":
    main()
