import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.environ.get("ECOSORT_SECRET_KEY")
    DATABASE_PATH = Path(os.environ.get("ECOSORT_DATABASE_PATH", BASE_DIR / "ecosort.db"))
    UPLOAD_FOLDER = Path(os.environ.get("ECOSORT_UPLOAD_FOLDER", BASE_DIR.parent / "uploads"))
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    HOTSPOT_CLUSTER_RADIUS_METERS = 250.0
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("ECOSORT_COOKIE_SECURE", "0") == "1"
    FRONTEND_ORIGIN = os.environ.get("ECOSORT_FRONTEND_ORIGIN")
