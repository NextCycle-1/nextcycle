"""Session authentication, role guards, and CSRF protection."""

import hmac
import secrets
import sqlite3
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from backend.database import db_connection

auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def error(message, status):
    return jsonify({"error": {"message": message}}), status


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    with db_connection() as connection:
        row = connection.execute(
            "SELECT id, full_name, email, role, active FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if not row or not row["active"]:
        session.clear()
        return None
    return dict(row)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        g.user = current_user()
        if not g.user:
            return error("Authentication required.", 401)
        return view(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    def decorate(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                return error("You do not have access to this resource.", 403)
            return view(*args, **kwargs)
        return wrapped
    return decorate


def csrf_before_request():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        token = session.get("csrf_token")
        provided = request.headers.get("X-CSRF-Token", "")
        if not token or not hmac.compare_digest(token, provided):
            return error("Missing or invalid CSRF token.", 400)
        if request.is_json and not isinstance(request.get_json(silent=True), dict):
            return error("JSON request body must be an object.", 400)


@auth_bp.get("/csrf")
def csrf_token():
    token = session.setdefault("csrf_token", secrets.token_urlsafe(32))
    return jsonify({"csrf_token": token})


@auth_bp.post("/register")
def register():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("full_name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = payload.get("password", "")
    if not name or len(name) > 100:
        return error("A name of up to 100 characters is required.", 400)
    if "@" not in email or len(email) > 254:
        return error("Enter a valid email address.", 400)
    if not isinstance(password, str) or len(password) < 10 or len(password) > 256:
        return error("Password must be between 10 and 256 characters.", 400)
    with db_connection() as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, 'citizen')",
                (name, email, generate_password_hash(password)),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" in str(exc).upper():
                return error("An account with this email already exists.", 409)
            raise
        user_id = cursor.lastrowid
    return jsonify({"id": user_id, "full_name": name, "email": email, "role": "citizen"}), 201


@auth_bp.post("/login")
def login():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()
    password = payload.get("password", "")
    if not isinstance(password, str) or len(password) > 256:
        return error("Email or password is incorrect.", 401)
    with db_connection() as connection:
        user = connection.execute(
            "SELECT id, full_name, email, password_hash, role, active FROM users WHERE email = ?",
            (email,),
        ).fetchone()
    if not user or not user["active"] or not check_password_hash(user["password_hash"], password):
        return error("Email or password is incorrect.", 401)
    session.clear()
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({"id": user["id"], "full_name": user["full_name"],
                    "email": user["email"], "role": user["role"]})


@auth_bp.post("/logout")
@login_required
def logout():
    session.clear()
    return jsonify({"message": "Signed out."})


@auth_bp.get("/me")
@login_required
def me():
    return jsonify(g.user)
