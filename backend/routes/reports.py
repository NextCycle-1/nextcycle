import math
import secrets
import tempfile
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request, send_file
from PIL import Image, UnidentifiedImageError

from backend.auth import roles_required
from backend.database import db_connection

reports_bp = Blueprint("reports", __name__, url_prefix="/api/v1/reports")


def _valid_image(file):
    extension = Path(file.filename or "").suffix.lower().lstrip(".")
    formats = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}
    if extension not in current_app.config["ALLOWED_IMAGE_EXTENSIONS"] or extension not in formats:
        return None
    expected_format = formats[extension]
    try:
        file.stream.seek(0)
        with Image.open(file.stream) as image:
            if image.format != expected_format:
                return None
            width, height = image.size
            if width < 1 or height < 1 or width > 4096 or height > 4096 or width * height > 16_000_000:
                return None
            image.verify()
        file.stream.seek(0)
        with Image.open(file.stream) as image:
            image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None
    finally:
        file.stream.seek(0)
    return extension


@reports_bp.post("")
@roles_required("citizen")
def create_report():
    payload = request.form if request.form else (request.get_json(silent=True) or {})
    location = str(payload.get("location", "")).strip()
    description = str(payload.get("description", "")).strip()
    if not location or len(location) > 250 or len(description) > 2000:
        return jsonify({"error": {"message": "Location is required (up to 250 characters); description must be at most 2,000 characters."}}), 400

    def optional_number(name, minimum, maximum):
        raw = payload.get(name)
        if raw in (None, ""):
            return None
        if isinstance(raw, bool):
            raise ValueError(f"{name} must be numeric.")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be numeric.")
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError(f"{name} is out of range.")
        return value

    try:
        latitude = optional_number("latitude", -90, 90)
        longitude = optional_number("longitude", -180, 180)
        if (latitude is None) != (longitude is None):
            raise ValueError("Provide both latitude and longitude together.")
        category_id = optional_number("category_id", 1, 2**31 - 1)
        bin_id = optional_number("bin_id", 1, 2**31 - 1)
    except ValueError as exc:
        return jsonify({"error": {"message": str(exc)}}), 400

    upload = request.files.get("image")
    saved_path = None
    if upload and upload.filename:
        extension = _valid_image(upload)
        if not extension:
            return jsonify({"error": {"message": "Image must be a valid JPG, PNG, or WebP file."}}), 400
        filename = f"{secrets.token_hex(20)}.{extension}"
        folder = Path(current_app.config["UPLOAD_FOLDER"])
        folder.mkdir(parents=True, exist_ok=True)
        saved_path = folder / filename
        upload.save(saved_path)

    try:
        with db_connection() as connection:
            if category_id is not None and not connection.execute(
                "SELECT 1 FROM waste_categories WHERE id = ?", (int(category_id),)
            ).fetchone():
                raise ValueError("Unknown waste category.")
            if bin_id is not None and not connection.execute(
                "SELECT 1 FROM smart_bins WHERE id = ?", (int(bin_id),)
            ).fetchone():
                raise ValueError("Unknown smart bin.")
            cursor = connection.execute(
                """INSERT INTO waste_records
                   (category_id, bin_id, location, description, status, reporter_id,
                    latitude, longitude, image_path)
                   VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)""",
                (int(category_id) if category_id is not None else None,
                 int(bin_id) if bin_id is not None else None,
                 location, description or None, g.user["id"], latitude, longitude,
                 saved_path.name if saved_path else None),
            )
            report_id = cursor.lastrowid
            connection.execute(
                "INSERT INTO report_status_history (waste_record_id, changed_by, new_status) VALUES (?, ?, 'pending')",
                (report_id, g.user["id"]),
            )
    except ValueError as exc:
        if saved_path:
            saved_path.unlink(missing_ok=True)
        return jsonify({"error": {"message": str(exc)}}), 400
    except Exception:
        if saved_path:
            saved_path.unlink(missing_ok=True)
        raise
    return jsonify({"id": report_id, "status": "pending", "message": "Report submitted.",
                    "classification": {"status": "not_run"}}), 201


@reports_bp.get("")
@roles_required("citizen", "admin")
def list_reports():
    with db_connection() as connection:
        if g.user["role"] == "admin":
            rows = connection.execute(
                """SELECT w.*,
                          (SELECT a.predicted_category_id FROM ai_classification_records a
                            WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS predicted_category_id,
                          (SELECT a.confidence FROM ai_classification_records a
                            WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS classification_confidence,
                          (SELECT a.method FROM ai_classification_records a
                            WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS classification_method
                     FROM waste_records w ORDER BY w.created_at DESC, w.id DESC LIMIT 500"""
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT w.*,
                          (SELECT a.predicted_category_id FROM ai_classification_records a
                            WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS predicted_category_id,
                          (SELECT a.confidence FROM ai_classification_records a
                            WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS classification_confidence,
                          (SELECT a.method FROM ai_classification_records a
                            WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS classification_method
                     FROM waste_records w WHERE w.reporter_id = ? ORDER BY w.created_at DESC, w.id DESC""",
                (g.user["id"],),
            ).fetchall()
    return jsonify([_serialize_report(row) for row in rows])


def _serialize_report(row):
    item = dict(row)
    item["image_url"] = f"/api/v1/reports/{item['id']}/image" if item.get("image_path") else None
    item["classification"] = None
    if item.get("predicted_category_id") is not None:
        item["classification"] = {
            "category_id": item["predicted_category_id"],
            "confidence": item.get("classification_confidence"),
            "method": item.get("classification_method"),
        }
    item.pop("predicted_category_id", None)
    item.pop("classification_confidence", None)
    item.pop("classification_method", None)
    item.pop("image_path", None)
    return item


@reports_bp.get("/<int:report_id>")
@roles_required("citizen", "admin")
def get_report(report_id):
    with db_connection() as connection:
        row = connection.execute(
            """SELECT w.*,
                      (SELECT a.predicted_category_id FROM ai_classification_records a
                        WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS predicted_category_id,
                      (SELECT a.confidence FROM ai_classification_records a
                        WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS classification_confidence,
                      (SELECT a.method FROM ai_classification_records a
                        WHERE a.waste_record_id = w.id ORDER BY a.id DESC LIMIT 1) AS classification_method
                 FROM waste_records w WHERE w.id = ?""", (report_id,)
        ).fetchone()
        if not row or (g.user["role"] == "citizen" and row["reporter_id"] != g.user["id"]):
            return jsonify({"error": {"message": "Report not found."}}), 404
        history = connection.execute(
            "SELECT old_status, new_status, note, changed_at FROM report_status_history WHERE waste_record_id = ? ORDER BY id",
            (report_id,),
        ).fetchall()
    return jsonify({**_serialize_report(row), "history": [dict(item) for item in history]})


@reports_bp.patch("/<int:report_id>/status")
@roles_required("admin")
def update_report_status(report_id):
    payload = request.get_json(silent=True) or {}
    status = payload.get("status")
    allowed = {"pending", "verified", "rejected"}
    if status not in allowed:
        return jsonify({"error": {"message": f"Status must be one of: {', '.join(sorted(allowed))}."}}), 400
    note = str(payload.get("note", "")).strip()[:500]
    with db_connection() as connection:
        row = connection.execute("SELECT status FROM waste_records WHERE id = ?", (report_id,)).fetchone()
        if not row:
            return jsonify({"error": {"message": "Report not found."}}), 404
        transitions = {
            "pending": {"verified", "rejected"},
            "verified": {"pending", "rejected"},
            "rejected": {"pending"},
        }
        if status != row["status"] and status not in transitions.get(row["status"], set()):
            return jsonify({"error": {"message": "Invalid report status transition."}}), 409
        category_id = payload.get("category_id")
        if category_id is not None:
            try:
                category_id = int(category_id)
            except (TypeError, ValueError):
                return jsonify({"error": {"message": "category_id must be an integer."}}), 400
            if not connection.execute("SELECT 1 FROM waste_categories WHERE id = ?", (category_id,)).fetchone():
                return jsonify({"error": {"message": "Waste category not found."}}), 400
            connection.execute("UPDATE waste_records SET status = ?, category_id = ? WHERE id = ?",
                               (status, category_id, report_id))
        else:
            connection.execute("UPDATE waste_records SET status = ? WHERE id = ?", (status, report_id))
        connection.execute(
            "INSERT INTO report_status_history (waste_record_id, changed_by, old_status, new_status, note) VALUES (?, ?, ?, ?, ?)",
            (report_id, g.user["id"], row["status"], status, note or None),
        )
    return jsonify({"id": report_id, "status": status})


@reports_bp.get("/<int:report_id>/image")
@roles_required("citizen", "admin")
def report_image(report_id):
    with db_connection() as connection:
        row = connection.execute(
            "SELECT reporter_id, image_path FROM waste_records WHERE id = ?", (report_id,)
        ).fetchone()
    if not row or not row["image_path"] or (
        g.user["role"] == "citizen" and row["reporter_id"] != g.user["id"]
    ):
        return jsonify({"error": {"message": "Image not found."}}), 404
    path = (Path(current_app.config["UPLOAD_FOLDER"]) / row["image_path"]).resolve()
    if path.parent != Path(current_app.config["UPLOAD_FOLDER"]).resolve() or not path.is_file():
        return jsonify({"error": {"message": "Image not found."}}), 404
    return send_file(path, conditional=True, max_age=0)


@reports_bp.post("/<int:report_id>/classify-image")
@roles_required("admin")
def classify_report_image(report_id):
    """Invoke only an explicitly configured image-model adapter; never text fallback."""
    adapter = current_app.config.get("IMAGE_CLASSIFIER")
    if not callable(adapter):
        return jsonify({"error": {"code": "image_model_unavailable",
                                  "message": "No image classifier is configured."}}), 503
    with db_connection() as connection:
        row = connection.execute(
            "SELECT image_path FROM waste_records WHERE id = ?", (report_id,)
        ).fetchone()
        if not row or not row["image_path"]:
            return jsonify({"error": {"message": "Report image not found."}}), 404
        image_path = (Path(current_app.config["UPLOAD_FOLDER"]) / row["image_path"]).resolve()
        if image_path.parent != Path(current_app.config["UPLOAD_FOLDER"]).resolve() or not image_path.is_file():
            return jsonify({"error": {"message": "Report image not found."}}), 404
        try:
            prediction = adapter(image_path)
        except Exception:
            current_app.logger.exception("Configured image classifier failed")
            return jsonify({"error": {"code": "image_model_error",
                                      "message": "Image classification failed."}}), 502
        if not isinstance(prediction, dict):
            return jsonify({"error": {"code": "invalid_model_response",
                                      "message": "Image classifier returned an invalid response."}}), 502
        try:
            category_id = int(prediction["category_id"])
            confidence = float(prediction["confidence"])
            method = str(prediction["method"])
            model_version = str(prediction["model_version"])
            if not math.isfinite(confidence) or not 0 <= confidence <= 1 or not method or not model_version:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            return jsonify({"error": {"code": "invalid_model_response",
                                      "message": "Classifier must return category_id, confidence, method, and model_version."}}), 502
        if not connection.execute("SELECT 1 FROM waste_categories WHERE id = ?", (category_id,)).fetchone():
            return jsonify({"error": {"code": "invalid_model_category",
                                      "message": "Classifier returned an unknown category."}}), 502
        cursor = connection.execute(
            """INSERT INTO ai_classification_records
               (waste_record_id, predicted_category_id, confidence, method, model_version)
               VALUES (?, ?, ?, ?, ?)""",
            (report_id, category_id, confidence, method, model_version),
        )
        classification_id = cursor.lastrowid
    return jsonify({"id": classification_id, "report_id": report_id,
                    "category_id": category_id, "confidence": confidence,
                    "method": method, "model_version": model_version}), 201


@reports_bp.post("/scan-image")
@roles_required("citizen")
def scan_image():
    """Classify an uploaded image for the signed-in citizen without saving a report."""
    adapter = current_app.config.get("IMAGE_CLASSIFIER")
    if not callable(adapter):
        return jsonify({"error": {"code": "image_model_unavailable",
                                  "message": "No image classifier is configured."}}), 503
    upload = request.files.get("image")
    if not upload or not upload.filename:
        return jsonify({"error": {"message": "Choose an image to scan."}}), 400
    extension = _valid_image(upload)
    if not extension:
        return jsonify({"error": {"message": "Image must be a valid JPG, PNG, or WebP file."}}), 400

    # The classifier service accepts a filesystem path. Use a temporary file and
    # remove it immediately; citizen scans do not create reports or AI records.
    with tempfile.TemporaryDirectory() as temporary_directory:
        image_path = Path(temporary_directory) / f"scan.{extension}"
        upload.save(image_path)
        try:
            prediction = adapter(image_path)
        except Exception:
            current_app.logger.exception("Configured citizen image classifier failed")
            return jsonify({"error": {"code": "image_model_error",
                                      "message": "Image classification failed."}}), 502
    try:
        category_id = int(prediction["category_id"])
        confidence = float(prediction["confidence"])
        method = str(prediction["method"])
        if not math.isfinite(confidence) or not 0 <= confidence <= 1 or not method:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": {"code": "invalid_model_response",
                                  "message": "Image classifier returned an invalid response."}}), 502
    with db_connection() as connection:
        category = connection.execute(
            "SELECT id, name FROM waste_categories WHERE id = ?", (category_id,)
        ).fetchone()
    if not category:
        return jsonify({"error": {"code": "invalid_model_category",
                                  "message": "Classifier returned an unknown category."}}), 502
    name = category["name"].strip().casefold()
    guidance = _disposal_guidance(name)
    confidence_level = "low" if confidence < 0.60 else "tentative" if confidence < 0.80 else "higher_confidence"
    return jsonify({
        "prediction": {"category_id": category_id, "category": category["name"],
                       "confidence": confidence, "method": method},
        "confidence_level": confidence_level,
        "manual_selection_required": confidence < 0.60,
        "guidance": guidance,
    })


def _disposal_guidance(category_name):
    """Localize bin colour only when a municipality is configured; none is today."""
    recyclable = {"plastic", "paper", "cardboard", "glass", "metal"}
    if category_name in recyclable:
        return {
            "stream": "Recyclable / dry waste",
            "bin_colour": None,
            "bin_label": "Use the locally designated dry-waste or recycling bin",
            "instructions": ["Keep recyclable items separate from wet waste.",
                             "Follow local collection rules for rinsing or sorting."],
            "safety_warnings": [],
        }
    if category_name == "organic":
        return {
            "stream": "Wet waste / composting",
            "bin_colour": None,
            "bin_label": "Use the locally designated wet-waste or compost bin",
            "instructions": ["Keep food and garden waste separate from dry recyclables.",
                             "Use the municipal composting or wet-waste collection service."],
            "safety_warnings": [],
        }
    if category_name == "hazardous":
        return {
            "stream": "Separate hazardous waste handling",
            "bin_colour": None,
            "bin_label": "Do not place in household dry- or wet-waste bins",
            "instructions": ["Arrange collection through an authorised municipal or specialist service."],
            "safety_warnings": ["Do not open, mix, crush, burn, or handle leaking or unknown material.",
                                "Keep others away and contact local authorities or an authorised collector."],
        }
    if category_name in {"e-waste", "electronic waste", "electronics"}:
        return {
            "stream": "Separate authorised e-waste collection",
            "bin_colour": None,
            "bin_label": "Use an authorised e-waste collection point",
            "instructions": ["E-waste is unsupported by this model; this is separate guidance only.",
                             "Contact an authorised e-waste collector or municipal service."],
            "safety_warnings": ["Do not put electronics or batteries in household recycling or general waste."],
        }
    return {
        "stream": "Manual category selection required",
        "bin_colour": None,
        "bin_label": "Follow locally published municipal segregation guidance",
        "instructions": ["Select the category manually before deciding how to dispose of this item."],
        "safety_warnings": [],
    }
