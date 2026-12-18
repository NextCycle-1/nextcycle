"""EcoSort Flask application factory."""

import os
import secrets

from flask import Flask, jsonify, request

from backend.auth import auth_bp, csrf_before_request
from backend.config import Config
from backend.database import initialize_database
from backend.routes.analytics import analytics_bp
from backend.routes.assignments import assignments_bp
from backend.routes.admin import admin_bp
from backend.routes.bins import bins_bp
from backend.routes.dashboard import dashboard_bp
from backend.routes.reports import reports_bp


def create_app(test_config=None):
    app = Flask(
        __name__,
        template_folder="../frontend/templates",
        static_folder="../frontend/static",
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    if not app.config.get("SECRET_KEY"):
        if os.environ.get("ECOSORT_ENV", "development") == "production":
            raise RuntimeError("ECOSORT_SECRET_KEY must be configured in production.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)

    app.before_request(csrf_before_request)
    app.register_blueprint(auth_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(bins_bp)
    app.register_blueprint(assignments_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(admin_bp)

    @app.after_request
    def allow_configured_frontend(response):
        origin = request.headers.get("Origin")
        allowed_origin = app.config.get("FRONTEND_ORIGIN")
        if allowed_origin and origin == allowed_origin:
            response.headers["Access-Control-Allow-Origin"] = allowed_origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, PUT, DELETE, OPTIONS"
            response.headers.add("Vary", "Origin")
        return response

    @app.get("/")
    def home():
        return jsonify({"project": "EcoSort", "status": "running", "api_version": "v1"})

    @app.get("/api/health")
    @app.get("/api/v1/health")
    def health():
        return jsonify({"status": "healthy"})

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify({"error": {"message": "Upload exceeds the 5 MB limit."}}), 413

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify({"error": {"message": "Resource not found."}}), 404

    @app.errorhandler(500)
    def internal_error(_error):
        app.logger.exception("Unhandled EcoSort request error")
        return jsonify({"error": {"message": "An internal error occurred."}}), 500

    return app


app = create_app()


if __name__ == "__main__":
    with app.app_context():
        initialize_database()
    app.run(debug=os.environ.get("ECOSORT_ENV", "development") != "production")
