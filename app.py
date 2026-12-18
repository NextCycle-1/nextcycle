"""Compatibility entry point for the single modular Flask application."""

from backend.app import app
from backend.database import initialize_database


if __name__ == "__main__":
    with app.app_context():
        initialize_database()
    app.run(debug=app.config.get("DEBUG", False))
