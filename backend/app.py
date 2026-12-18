"""EcoSort Flask application factory."""

import os
import secrets

from flask import Flask, jsonify, redirect, render_template, request, url_for

from backend.auth import auth_bp, csrf_before_request, current_user
from backend.config import Config
from backend.services.image_classifier import classify_image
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

    if not app.config.get("TESTING"):
        app.config.setdefault("IMAGE_CLASSIFIER", classify_image)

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
        return render_template("index.html")

    @app.get("/login")
    def login_page():
        return render_template("auth/login.html")

    @app.get("/register")
    def register_page():
        return render_template("auth/register.html")

    def render_dashboard(role, template):
        user = current_user()
        if not user:
            return redirect(url_for("login_page", next=request.path))
        if user["role"] != role:
            destination = {"citizen": "citizen_page", "admin": "admin_page", "worker": "worker_page"}.get(user["role"])
            if destination:
                return redirect(url_for(destination))
            return redirect(url_for("login_page"))
        return render_template(template, user=user)

    @app.get("/citizen")
    def citizen_page():
        return render_dashboard("citizen", "citizen/dashboard.html")

    @app.get("/admin")
    def admin_page():
        return render_dashboard("admin", "admin/dashboard.html")

    @app.get("/worker")
    def worker_page():
        return render_dashboard("worker", "worker/dashboard.html")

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
