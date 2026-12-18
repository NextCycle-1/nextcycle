import io
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

import backend.database as database
from backend.app import create_app
from backend.database import db_connection, initialize_database
from backend.services.bin_prediction import _parse_timestamp
from backend.services.insights import detect_hotspots


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class EcoSortAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "test.sqlite"
        self.upload_path = root / "uploads"
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-session-key-only",
            "DATABASE_PATH": self.db_path,
            "UPLOAD_FOLDER": self.upload_path,
            "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,
            "ALLOWED_IMAGE_EXTENSIONS": {"jpg", "jpeg", "png", "webp"},
        })
        with self.app.app_context():
            initialize_database()
            with db_connection() as connection:
                connection.executemany(
                    "INSERT INTO waste_categories(name,recyclable,disposal_method) VALUES(?,?,?)",
                    [("Plastic", 1, "Recycle plastic"), ("Organic", 0, "Compost")],
                )
                connection.execute(
                    """INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,
                       reading_source,reading_at) VALUES('Test Depot',80,100,'high',19.2,73.1,'simulated',CURRENT_TIMESTAMP)"""
                )
                connection.execute(
                    "INSERT INTO users(full_name,email,password_hash,role) VALUES(?,?,?,'admin')",
                    ("Test Admin", "admin@example.test", generate_password_hash("admin-password-123")),
                )
                self.bin_id = connection.execute("SELECT id FROM smart_bins").fetchone()["id"]
                self.plastic_id = connection.execute(
                    "SELECT id FROM waste_categories WHERE name='Plastic'"
                ).fetchone()["id"]
                self.organic_id = connection.execute(
                    "SELECT id FROM waste_categories WHERE name='Organic'"
                ).fetchone()["id"]

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def csrf(client):
        response = client.get("/api/v1/auth/csrf")
        if response.status_code != 200:
            raise AssertionError(response.get_data(as_text=True))
        return response.get_json()["csrf_token"]

    def login(self, client, email, password):
        response = client.post(
            "/api/v1/auth/login", json={"email": email, "password": password},
            headers={"X-CSRF-Token": self.csrf(client)},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return self.csrf(client)

    def register_citizen(self, email="citizen@example.test"):
        client = self.app.test_client()
        response = client.post(
            "/api/v1/auth/register",
            json={"full_name": "Test Citizen", "email": email,
                  "password": "citizen-password-123", "role": "admin"},
            headers={"X-CSRF-Token": self.csrf(client)},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["role"], "citizen")
        self.login(client, email, "citizen-password-123")
        return client

    def admin_client(self):
        client = self.app.test_client()
        self.login(client, "admin@example.test", "admin-password-123")
        return client

    def create_verified_report(self, citizen, admin):
        response = citizen.post(
            "/api/v1/reports", json={"location": "Test Depot", "description": "plastic bottle",
                                      "bin_id": self.bin_id},
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        report_id = response.get_json()["id"]
        response = admin.patch(
            f"/api/v1/reports/{report_id}/status",
            json={"status": "verified", "category_id": self.plastic_id},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return report_id

    def create_assignment(self, admin, report_id):
        response = admin.post(
            "/api/v1/admin/workers",
            json={"full_name": "Test Worker", "email": "worker@example.test",
                  "password": "worker-password-123"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        worker_id = response.get_json()["id"]
        response = admin.post(
            "/api/v1/assignments",
            json={"bin_id": self.bin_id, "worker_id": worker_id,
                  "waste_record_id": report_id, "scheduled_for": "2026-12-19"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.get_json()["id"]

    def test_registration_login_and_public_role_is_citizen(self):
        client = self.register_citizen()
        with self.app.app_context(), db_connection() as connection:
            row = connection.execute("SELECT password_hash,role FROM users WHERE email=?",
                                     ("citizen@example.test",)).fetchone()
        self.assertEqual(row["role"], "citizen")
        self.assertNotEqual(row["password_hash"], "citizen-password-123")
        self.assertTrue(check_password_hash(row["password_hash"], "citizen-password-123"))
        self.assertEqual(client.get("/api/v1/auth/me").get_json()["role"], "citizen")

    def test_public_and_role_protected_pages_render(self):
        anonymous = self.app.test_client()
        for path in ("/", "/login", "/register"):
            response = anonymous.get(path)
            self.assertEqual(response.status_code, 200, path)
        css = anonymous.get("/static/css/style.css")
        api_js = anonymous.get("/static/js/api.js")
        self.assertEqual(css.status_code, 200)
        self.assertEqual(api_js.status_code, 200)
        css.close()
        api_js.close()
        self.assertEqual(anonymous.get("/citizen").status_code, 302)
        citizen = self.register_citizen()
        self.assertEqual(citizen.get("/citizen").status_code, 200)
        admin = self.admin_client()
        self.assertEqual(admin.get("/admin").status_code, 200)
        self.assertEqual(admin.get("/citizen").status_code, 302)
        worker_id_response = admin.post(
            "/api/v1/admin/workers",
            json={"full_name": "Page Worker", "email": "page-worker@example.test",
                  "password": "page-worker-password"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(worker_id_response.status_code, 201)
        worker = self.app.test_client()
        self.login(worker, "page-worker@example.test", "page-worker-password")
        self.assertEqual(worker.get("/worker").status_code, 200)
        self.assertEqual(worker.get("/admin").status_code, 302)

    def test_frontend_to_api_collection_workflow(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        worker_response = admin.post(
            "/api/v1/admin/workers",
            json={"full_name": "Workflow Worker", "email": "workflow-worker@example.test",
                  "password": "workflow-worker-password"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(worker_response.status_code, 201)
        worker_id = worker_response.get_json()["id"]

        categories = citizen.get("/api/v1/categories")
        self.assertEqual(categories.status_code, 200)
        self.assertIn(self.plastic_id, {row["id"] for row in categories.get_json()})
        submission = citizen.post(
            "/api/v1/reports",
            data={"category_id": str(self.plastic_id), "location": "Test Depot",
                  "description": "Uploaded through the citizen form"},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(submission.status_code, 201, submission.get_data(as_text=True))
        report_id = submission.get_json()["id"]
        self.assertEqual(admin.patch(
            f"/api/v1/reports/{report_id}/status", json={"status": "verified", "category_id": self.plastic_id},
            headers={"X-CSRF-Token": self.csrf(admin)},
        ).status_code, 200)
        assignment = admin.post(
            "/api/v1/assignments",
            json={"waste_record_id": report_id, "bin_id": self.bin_id, "worker_id": worker_id,
                  "scheduled_for": "2026-12-19T09:00:00"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(assignment.status_code, 201, assignment.get_data(as_text=True))
        assignment_id = assignment.get_json()["id"]
        worker = self.app.test_client()
        self.login(worker, "workflow-worker@example.test", "workflow-worker-password")
        self.assertEqual(worker.post(f"/api/v1/assignments/{assignment_id}/accept", json={}, headers={"X-CSRF-Token": self.csrf(worker)}).status_code, 200)
        self.assertEqual(worker.post(f"/api/v1/assignments/{assignment_id}/start", json={}, headers={"X-CSRF-Token": self.csrf(worker)}).status_code, 200)
        complete = worker.post(f"/api/v1/assignments/{assignment_id}/complete", json={"collected_weight": 8.5}, headers={"X-CSRF-Token": self.csrf(worker)})
        self.assertEqual(complete.status_code, 200, complete.get_data(as_text=True))
        self.assertEqual(citizen.get(f"/api/v1/reports/{report_id}").get_json()["status"], "collected")
        updates = citizen.get("/api/v1/citizen/collection-updates").get_json()
        self.assertEqual(updates[0]["report_id"], report_id)
        analytics = admin.get("/api/v1/admin/analytics").get_json()
        self.assertTrue(any(float(row["collected_weight_kg"]) >= 8.5 for row in analytics["collections_daily"]))

    def test_role_permissions_and_report_owner_scope(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        report_id = self.create_verified_report(citizen, admin)
        other = self.register_citizen("other@example.test")
        self.assertEqual(other.get(f"/api/v1/reports/{report_id}").status_code, 404)
        self.assertEqual(citizen.get("/api/v1/admin/ecopriority").status_code, 403)
        self.assertEqual(admin.get("/api/v1/reports").status_code, 200)

    def test_report_submission_and_retrieval(self):
        citizen = self.register_citizen()
        response = citizen.post(
            "/api/v1/reports", json={"location": "North Gate", "description": "plastic bottle"},
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["classification"]["status"], "not_run")
        report_id = response.get_json()["id"]
        report = citizen.get(f"/api/v1/reports/{report_id}")
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.get_json()["status"], "pending")
        self.assertIsNone(report.get_json()["classification"])

    def test_admin_review_requires_valid_transition(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        response = citizen.post("/api/v1/reports", json={"location": "North Gate"},
                                headers={"X-CSRF-Token": self.csrf(citizen)})
        report_id = response.get_json()["id"]
        response = admin.patch(f"/api/v1/reports/{report_id}/status", json={"status": "collected"},
                              headers={"X-CSRF-Token": self.csrf(admin)})
        self.assertEqual(response.status_code, 400)
        response = admin.patch(f"/api/v1/reports/{report_id}/status",
                               json={"status": "verified", "category_id": self.plastic_id},
                               headers={"X-CSRF-Token": self.csrf(admin)})
        self.assertEqual(response.status_code, 200)

    def test_assignment_accept_start_complete_updates_linked_report_once(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        report_id = self.create_verified_report(citizen, admin)
        assignment_id = self.create_assignment(admin, report_id)
        worker = self.app.test_client()
        self.login(worker, "worker@example.test", "worker-password-123")
        self.assertEqual(worker.post(f"/api/v1/assignments/{assignment_id}/accept",
                                     headers={"X-CSRF-Token": self.csrf(worker)}).status_code, 200)
        self.assertEqual(worker.post(f"/api/v1/assignments/{assignment_id}/start",
                                     headers={"X-CSRF-Token": self.csrf(worker)}).status_code, 200)
        payload = {"collected_weight": 12.5}
        response = worker.post(f"/api/v1/assignments/{assignment_id}/complete", json=payload,
                               headers={"X-CSRF-Token": self.csrf(worker)})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        collection_id = response.get_json()["collection_record_id"]
        repeated = worker.post(f"/api/v1/assignments/{assignment_id}/complete", json=payload,
                               headers={"X-CSRF-Token": self.csrf(worker)})
        self.assertEqual(repeated.status_code, 200)
        self.assertTrue(repeated.get_json()["already_completed"])
        with self.app.app_context(), db_connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM collection_records WHERE assignment_id=?", (assignment_id,)
            ).fetchone()[0], 1)
        report = citizen.get(f"/api/v1/reports/{report_id}").get_json()
        self.assertEqual(report["status"], "collected")
        updates = citizen.get("/api/v1/citizen/collection-updates").get_json()
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["report_id"], report_id)
        self.assertEqual(updates[0]["collection_id"], collection_id)

    def test_worker_cannot_access_another_workers_assignment(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        report_id = self.create_verified_report(citizen, admin)
        assignment_id = self.create_assignment(admin, report_id)
        with self.app.app_context(), db_connection() as connection:
            connection.execute(
                "INSERT INTO users(full_name,email,password_hash,role) VALUES(?,?,?,'worker')",
                ("Other Worker", "other-worker@example.test", generate_password_hash("worker-password-123")),
            )
        other = self.app.test_client()
        self.login(other, "other-worker@example.test", "worker-password-123")
        self.assertEqual(other.get(f"/api/v1/assignments/{assignment_id}").status_code, 404)

    def test_smart_bin_retrieval_and_ecopriority(self):
        admin = self.admin_client()
        bins = self.app.test_client()
        self.login(bins, "admin@example.test", "admin-password-123")
        response = bins.get("/api/v1/bins")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()[0]["reading_source"], "simulated")
        priority = admin.get("/api/v1/admin/ecopriority")
        self.assertEqual(priority.status_code, 200)
        self.assertEqual(priority.get_json()["items"][0]["method"], "rule_based_v1")
        self.assertEqual(priority.get_json()["items"][0]["score"], 52.0)

    def add_hotspot_reports(self, reports, now=None):
        now = now or datetime.now(timezone.utc)
        with self.app.app_context(), db_connection() as connection:
            for index, report in enumerate(reports):
                latitude, longitude = report.get("coordinates", (None, None))
                created_at = report.get("created_at", now).isoformat(timespec="seconds")
                category_id = report.get("category_id", self.plastic_id)
                connection.execute(
                    """INSERT INTO waste_records
                       (category_id, location, description, status, created_at, latitude, longitude)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (category_id, f"Test location {index}", "Hotspot test report",
                     report.get("status", "pending"), created_at, latitude, longitude),
                )

    def calculate_hotspots(self, now=None, **options):
        now = now or datetime.now(timezone.utc)
        with self.app.app_context(), db_connection() as connection:
            return detect_hotspots(connection, now=now, **options)

    def test_nearby_reports_form_one_hotspot_with_categories_and_dates(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.add_hotspot_reports([
            {"coordinates": (19.2, 73.1), "category_id": self.plastic_id},
            {"coordinates": (19.2, 73.101), "category_id": self.plastic_id},
            {"coordinates": (19.201, 73.1), "category_id": self.organic_id},
        ], now)
        hotspots = self.calculate_hotspots(now)
        self.assertEqual(len(hotspots), 1)
        hotspot = hotspots[0]
        self.assertTrue(hotspot["hotspot_id"].startswith("hotspot-"))
        self.assertEqual(hotspot["report_count"], 3)
        self.assertAlmostEqual(hotspot["latitude"], 19.200333, places=5)
        self.assertEqual({item["name"] for item in hotspot["waste_categories"]}, {"Plastic", "Organic"})
        self.assertEqual(hotspot["most_recent_report_at"], now.isoformat(timespec="seconds"))
        self.assertEqual(hotspot["oldest_report_at"], now.isoformat(timespec="seconds"))

    def test_distant_reports_form_separate_hotspots(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.add_hotspot_reports([
            {"coordinates": (19.2, 73.1)}, {"coordinates": (19.2002, 73.1001)},
            {"coordinates": (19.2001, 73.1002)}, {"coordinates": (19.21, 73.1)},
            {"coordinates": (19.2102, 73.1001)}, {"coordinates": (19.2101, 73.1002)},
        ], now)
        hotspots = self.calculate_hotspots(now)
        self.assertEqual(len(hotspots), 2)
        self.assertEqual(sorted(item["report_count"] for item in hotspots), [3, 3])
        self.assertNotEqual(hotspots[0]["hotspot_id"], hotspots[1]["hotspot_id"])

    def test_reports_without_coordinates_are_excluded(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.add_hotspot_reports([{}, {}, {"coordinates": (None, None)}], now)
        self.assertEqual(self.calculate_hotspots(now), [])

    def test_reports_older_than_30_days_are_excluded(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        old = now - timedelta(days=31)
        self.add_hotspot_reports([
            {"coordinates": (19.2, 73.1), "created_at": old},
            {"coordinates": (19.2001, 73.1001), "created_at": old},
            {"coordinates": (19.2002, 73.1002), "created_at": old},
        ], now)
        self.assertEqual(self.calculate_hotspots(now), [])

    def test_insufficient_data_returns_no_cluster(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.add_hotspot_reports([{"coordinates": (19.2, 73.1)}], now)
        self.assertEqual(self.calculate_hotspots(now), [])

    def test_invalid_coordinates_are_excluded(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.add_hotspot_reports([
            {"coordinates": (91, 73.1)}, {"coordinates": (-91, 73.1)},
            {"coordinates": (19.2, 181)}, {"coordinates": (19.2, 73.1)},
            {"coordinates": (19.2001, 73.1001)},
        ], now)
        self.assertEqual(self.calculate_hotspots(now), [])

    def test_hotspot_severity_uses_report_frequency_and_recency(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        reports = [
            {"coordinates": (19.2 + index * 0.00001, 73.1),
             "created_at": now - timedelta(hours=index)}
            for index in range(7)
        ]
        self.add_hotspot_reports(reports, now)
        hotspot = self.calculate_hotspots(now)[0]
        self.assertEqual(hotspot["severity"], "critical")
        self.assertEqual(hotspot["severity_score"], 85)
        self.assertIn("frequency points", hotspot["explanation"])
        self.assertIn("recency points", hotspot["explanation"])

    def test_hotspot_endpoint_is_admin_only_and_returns_metadata(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.add_hotspot_reports([{"coordinates": (19.2, 73.1)}], now)
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/v1/admin/hotspots").status_code, 401)
        response = self.admin_client().get("/api/v1/admin/hotspots")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "insufficient_data")
        self.assertEqual(payload["clustering_radius_meters"], 250)
        self.assertEqual(payload["lookback_days"], 30)
        self.assertEqual(payload["method"], "haversine_connected_components_v1")

    def add_bin_readings(self, bin_id, readings):
        with self.app.app_context(), db_connection() as connection:
            connection.executemany(
                "INSERT INTO bin_readings(bin_id,fill_level,source,recorded_at) VALUES(?,?,?,?)",
                [(bin_id, fill, source, timestamp) for timestamp, fill, source in readings],
            )

    def prediction_for(self, response, bin_id):
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return next(item for item in response.get_json()["items"] if item["bin_id"] == bin_id)

    def test_bin_predictions_require_admin(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/v1/admin/bin-predictions").status_code, 401)
        citizen = self.register_citizen()
        self.assertEqual(citizen.get("/api/v1/admin/bin-predictions").status_code, 403)
        self.assertEqual(self.admin_client().get("/api/v1/admin/bin-predictions").status_code, 200)

    def test_bin_prediction_one_reading_is_insufficient(self):
        self.add_bin_readings(self.bin_id, [("2026-12-18T10:00:00Z", 40, "device")])
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertEqual(result["prediction_status"], "insufficient_data")
        self.assertIsNone(result["filling_rate_per_hour"])
        self.assertEqual(result["distinct_timestamp_count"], 1)

    def test_two_distinct_timestamps_estimate_rate_and_time(self):
        self.add_bin_readings(self.bin_id, [
            ("2026-12-18T10:00:00Z", 10, "device"),
            ("2026-12-18T12:00:00Z", 30, "device"),
        ])
        with self.app.app_context(), db_connection() as connection:
            connection.execute("UPDATE smart_bins SET fill_level=30 WHERE id=?", (self.bin_id,))
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertEqual(result["filling_rate_per_hour"], 10.0)
        self.assertEqual(result["predicted_hours_to_90"], 6.0)
        self.assertEqual(result["prediction_status"], "available")
        self.assertIsNotNone(result["predicted_critical_at"])

    def test_same_timestamp_observations_do_not_produce_rate(self):
        self.add_bin_readings(self.bin_id, [
            ("2026-12-18T10:00:00Z", 20, "device"),
            ("2026-12-18T10:00:00Z", 50, "device"),
        ])
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertEqual(result["prediction_status"], "insufficient_data")
        self.assertIsNone(result["filling_rate_per_hour"])
        self.assertEqual(result["distinct_timestamp_count"], 1)

    def test_decreasing_fill_has_no_positive_accumulation_prediction(self):
        self.add_bin_readings(self.bin_id, [
            ("2026-12-18T10:00:00Z", 70, "device"),
            ("2026-12-18T12:00:00Z", 50, "device"),
        ])
        with self.app.app_context(), db_connection() as connection:
            connection.execute("UPDATE smart_bins SET fill_level=50 WHERE id=?", (self.bin_id,))
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertLess(result["filling_rate_per_hour"], 0)
        self.assertEqual(result["prediction_status"], "non_increasing")
        self.assertEqual(result["urgency"], "decreasing")
        self.assertIsNone(result["predicted_hours_to_90"])

    def test_zero_filling_rate_has_no_critical_prediction(self):
        self.add_bin_readings(self.bin_id, [
            ("2026-12-18T10:00:00Z", 50, "device"),
            ("2026-12-18T12:00:00Z", 50, "device"),
        ])
        with self.app.app_context(), db_connection() as connection:
            connection.execute("UPDATE smart_bins SET fill_level=50 WHERE id=?", (self.bin_id,))
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertEqual(result["filling_rate_per_hour"], 0.0)
        self.assertEqual(result["prediction_status"], "non_increasing")
        self.assertIsNone(result["predicted_hours_to_90"])

    def test_already_critical_bin_is_identified(self):
        with self.app.app_context(), db_connection() as connection:
            connection.execute("UPDATE smart_bins SET fill_level=95 WHERE id=?", (self.bin_id,))
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertEqual(result["prediction_status"], "already_critical")
        self.assertEqual(result["urgency"], "critical")
        self.assertEqual(result["predicted_hours_to_90"], 0.0)
        self.assertIsNotNone(result["predicted_critical_at"])

    def test_predictions_are_independent_per_bin_and_exclude_simulated_readings(self):
        with self.app.app_context(), db_connection() as connection:
            cursor = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,reading_source) "
                "VALUES('Second Depot',40,100,'normal','device')"
            )
            second_bin_id = cursor.lastrowid
        self.add_bin_readings(self.bin_id, [
            ("2026-12-18T10:00:00Z", 10, "device"),
            ("2026-12-18T12:00:00Z", 30, "device"),
            ("2026-12-18T14:00:00Z", 99, "simulated"),
        ])
        self.add_bin_readings(second_bin_id, [
            ("2026-12-18T10:00:00Z", 20, "manual"),
            ("2026-12-18T12:00:00Z", 40, "manual"),
        ])
        with self.app.app_context(), db_connection() as connection:
            connection.execute("UPDATE smart_bins SET fill_level=30 WHERE id=?", (self.bin_id,))
        response = self.admin_client().get("/api/v1/admin/bin-predictions")
        first = self.prediction_for(response, self.bin_id)
        second = self.prediction_for(response, second_bin_id)
        self.assertEqual(first["filling_rate_per_hour"], 10.0)
        self.assertEqual(first["excluded_reading_count"], 1)
        self.assertEqual(first["excluded_reading_sources"], ["simulated"])
        self.assertEqual(second["filling_rate_per_hour"], 10.0)
        self.assertNotEqual(first["bin_id"], second["bin_id"])

    def test_invalid_and_missing_timestamps_are_ignored_safely(self):
        self.add_bin_readings(self.bin_id, [
            ("not-a-timestamp", 10, "device"),
            ("", 20, "device"),
        ])
        result = self.prediction_for(self.admin_client().get("/api/v1/admin/bin-predictions"), self.bin_id)
        self.assertEqual(result["prediction_status"], "insufficient_data")
        self.assertEqual(result["excluded_reading_count"], 2)
        self.assertIsNone(_parse_timestamp(None))

    def test_circularity_and_unit_aware_analytics(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        report_id = self.create_verified_report(citizen, admin)
        assignment_id = self.create_assignment(admin, report_id)
        worker = self.app.test_client()
        self.login(worker, "worker@example.test", "worker-password-123")
        worker.post(f"/api/v1/assignments/{assignment_id}/accept", headers={"X-CSRF-Token": self.csrf(worker)})
        worker.post(f"/api/v1/assignments/{assignment_id}/start", headers={"X-CSRF-Token": self.csrf(worker)})
        done = worker.post(f"/api/v1/assignments/{assignment_id}/complete", json={"collected_weight": 10},
                           headers={"X-CSRF-Token": self.csrf(worker)})
        collection_id = done.get_json()["collection_record_id"]
        with self.app.app_context(), db_connection() as connection:
            organic_id = connection.execute(
                "SELECT id FROM waste_categories WHERE name='Organic'"
            ).fetchone()["id"]
            connection.execute(
                "INSERT INTO recycling_records(collection_id,category_id,quantity,quantity_unit,recycling_status) VALUES(?,?,?,'kg','processed')",
                (collection_id, self.plastic_id, 4),
            )
            connection.execute(
                "INSERT INTO recycling_records(collection_id,category_id,quantity,quantity_unit,recycling_status) VALUES(?,?,?,'kg','processed')",
                (collection_id, organic_id, 1),
            )
        self.assertEqual(admin.get("/api/v1/admin/circularity").get_json()["score"], 50.0)
        sorted_analytics = admin.get("/api/v1/admin/analytics").get_json()["recycling_by_category"]
        self.assertEqual(sorted_analytics[0]["name"], "Plastic")
        self.assertEqual(sorted_analytics[0]["quantity_kg"], 4)
        with self.app.app_context(), db_connection() as connection:
            connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit) VALUES(?,5,'lb')",
                (self.bin_id,),
            )
        self.assertEqual(admin.get("/api/v1/admin/circularity").get_json()["status"], "unit_metadata_missing")
        analytics = admin.get("/api/v1/admin/analytics")
        self.assertEqual(analytics.status_code, 200)
        day = analytics.get_json()["collections_daily"]
        self.assertTrue(all("collected_weight_kg" in row for row in day))
        self.assertTrue(all("quantity_kg" in row for row in analytics.get_json()["recycling_by_category"]))

    @staticmethod
    def png_bytes():
        output = io.BytesIO()
        Image.new("RGB", (8, 8), color="green").save(output, format="PNG")
        output.seek(0)
        return output

    def test_image_validation_upload_access_and_model_unavailable(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        valid = citizen.post(
            "/api/v1/reports",
            data={"location": "Image test", "image": (self.png_bytes(), "proof.png")},
            content_type="multipart/form-data", headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(valid.status_code, 201, valid.get_data(as_text=True))
        report_id = valid.get_json()["id"]
        image_response = citizen.get(f"/api/v1/reports/{report_id}/image")
        self.assertEqual(image_response.status_code, 200)
        image_response.close()
        invalid = citizen.post(
            "/api/v1/reports", data={"location": "Bad", "image": (io.BytesIO(b"not an image"), "bad.png")},
            content_type="multipart/form-data", headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(invalid.status_code, 400)
        invalid.close()
        unsupported = citizen.post(
            "/api/v1/reports", data={"location": "Bad", "image": (io.BytesIO(b"file"), "bad.gif")},
            content_type="multipart/form-data", headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(unsupported.status_code, 400)
        unsupported.close()
        existing_files = set(self.upload_path.iterdir())
        bad_reference = citizen.post(
            "/api/v1/reports",
            data={"location": "Bad category", "category_id": "999",
                  "image": (self.png_bytes(), "valid.png")},
            content_type="multipart/form-data", headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(bad_reference.status_code, 400)
        self.assertEqual(set(self.upload_path.iterdir()), existing_files)
        bad_reference.close()
        configured_limit = self.app.config["MAX_CONTENT_LENGTH"]
        self.assertEqual(configured_limit, 5 * 1024 * 1024)
        self.app.config["MAX_CONTENT_LENGTH"] = 1024
        oversized = citizen.post(
            "/api/v1/reports", data={"location": "Too large", "image": (io.BytesIO(b"x" * 2048), "large.png")},
            content_type="multipart/form-data", headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.app.config["MAX_CONTENT_LENGTH"] = configured_limit
        self.assertEqual(oversized.status_code, 413)
        oversized.close()
        unavailable = admin.post(f"/api/v1/reports/{report_id}/classify-image",
                                 headers={"X-CSRF-Token": self.csrf(admin)})
        self.assertEqual(unavailable.status_code, 503)

    def test_citizen_scanner_authorization_validation_and_low_confidence(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        self.app.config["IMAGE_CLASSIFIER"] = lambda path: {
            "category_id": self.plastic_id, "confidence": 0.55,
            "method": "test-model", "model_version": "test",
        }
        denied = admin.post("/api/v1/reports/scan-image",
                            headers={"X-CSRF-Token": self.csrf(admin)})
        self.assertEqual(denied.status_code, 403)
        missing = citizen.post("/api/v1/reports/scan-image",
                               headers={"X-CSRF-Token": self.csrf(citizen)})
        self.assertEqual(missing.status_code, 400)
        invalid = citizen.post(
            "/api/v1/reports/scan-image",
            data={"image": (io.BytesIO(b"not an image"), "bad.png")},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(invalid.status_code, 400)
        response = citizen.post(
            "/api/v1/reports/scan-image",
            data={"image": (self.png_bytes(), "scan.png")},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertEqual(payload["prediction"]["category"], "Plastic")
        self.assertEqual(payload["confidence_level"], "low")
        self.assertTrue(payload["manual_selection_required"])
        self.assertEqual(payload["guidance"]["stream"], "Recyclable / dry waste")
        self.assertIsNone(payload["guidance"]["bin_colour"])
        with self.app.app_context(), db_connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM ai_classification_records").fetchone()[0], 0)

    def test_scanner_guidance_for_model_categories_and_ewaste(self):
        from backend.routes.reports import _disposal_guidance

        for name in ("plastic", "paper", "cardboard", "glass", "metal"):
            self.assertEqual(_disposal_guidance(name)["stream"], "Recyclable / dry waste")
        self.assertEqual(_disposal_guidance("organic")["stream"], "Wet waste / composting")
        hazardous = _disposal_guidance("hazardous")
        self.assertIn("Separate hazardous", hazardous["stream"])
        self.assertTrue(hazardous["safety_warnings"])
        ewaste = _disposal_guidance("e-waste")
        self.assertIn("unsupported", ewaste["instructions"][0].lower())
        self.assertIn("authorised", ewaste["stream"])

    def test_admin_report_classifier_remains_admin_only_and_prediction_is_serialized(self):
        citizen = self.register_citizen()
        admin = self.admin_client()
        created = citizen.post(
            "/api/v1/reports",
            data={"category_id": str(self.plastic_id), "location": "Classifier test",
                  "image": (self.png_bytes(), "proof.png")},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        report_id = created.get_json()["id"]
        self.app.config["IMAGE_CLASSIFIER"] = lambda path: {
            "category_id": self.organic_id, "confidence": 0.42,
            "method": "test-model", "model_version": "test",
        }
        forbidden = citizen.post(f"/api/v1/reports/{report_id}/classify-image",
                                 headers={"X-CSRF-Token": self.csrf(citizen)})
        self.assertEqual(forbidden.status_code, 403)
        classified = admin.post(f"/api/v1/reports/{report_id}/classify-image",
                                headers={"X-CSRF-Token": self.csrf(admin)})
        self.assertEqual(classified.status_code, 201)
        report = admin.get("/api/v1/reports").get_json()[0]
        self.assertEqual(report["category_id"], self.plastic_id)
        self.assertEqual(report["classification"]["category_id"], self.organic_id)
        self.assertEqual(report["classification"]["confidence"], 0.42)

    def test_report_gps_submission_and_coordinate_validation(self):
        citizen = self.register_citizen()
        valid_json = citizen.post(
            "/api/v1/reports",
            json={"location": "GPS Spot", "description": "near park",
                  "latitude": 19.2401, "longitude": 73.1302},
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(valid_json.status_code, 201, valid_json.get_data(as_text=True))
        json_report_id = valid_json.get_json()["id"]
        saved_json = citizen.get(f"/api/v1/reports/{json_report_id}").get_json()
        self.assertAlmostEqual(saved_json["latitude"], 19.2401)
        self.assertAlmostEqual(saved_json["longitude"], 73.1302)

        valid_form = citizen.post(
            "/api/v1/reports",
            data={"location": "Multipart GPS Spot", "description": "corner bin",
                  "latitude": "19.25", "longitude": "73.14"},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(valid_form.status_code, 201, valid_form.get_data(as_text=True))
        form_report = citizen.get(f"/api/v1/reports/{valid_form.get_json()['id']}").get_json()
        self.assertAlmostEqual(form_report["latitude"], 19.25)
        self.assertAlmostEqual(form_report["longitude"], 73.14)

        missing = citizen.post(
            "/api/v1/reports",
            json={"location": "Manual only"},
            headers={"X-CSRF-Token": self.csrf(citizen)},
        )
        self.assertEqual(missing.status_code, 201, missing.get_data(as_text=True))
        saved_missing = citizen.get(f"/api/v1/reports/{missing.get_json()['id']}").get_json()
        self.assertIsNone(saved_missing["latitude"])
        self.assertIsNone(saved_missing["longitude"])

        for bad_payload in (
            {"location": "Lat only", "latitude": 19.2},
            {"location": "Lon only", "longitude": 73.1},
            {"location": "Lat too high", "latitude": 91, "longitude": 73.1},
            {"location": "Lat too low", "latitude": -91, "longitude": 73.1},
            {"location": "Lon too high", "latitude": 19.2, "longitude": 181},
            {"location": "Lon too low", "latitude": 19.2, "longitude": -181},
            {"location": "Non-numeric", "latitude": "abc", "longitude": 73.1},
            {"location": "NaN", "latitude": "nan", "longitude": 73.1},
            {"location": "Infinity", "latitude": "inf", "longitude": 73.1},
            {"location": "Bool lat", "latitude": True, "longitude": 73.1},
        ):
            response = citizen.post(
                "/api/v1/reports",
                json=bad_payload,
                headers={"X-CSRF-Token": self.csrf(citizen)},
            )
            self.assertEqual(response.status_code, 400, f"Expected 400 for {bad_payload}")

    def test_worker_assignment_coordinates_ordering_authorization_and_cancelled_exclusion(self):
        citizen = self.register_citizen()
        admin = self.admin_client()

        with self.app.app_context(), db_connection() as connection:
            no_coord_bin_id = connection.execute(
                """INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,
                   reading_source,reading_at) VALUES('No Coord Depot',40,100,'normal',NULL,NULL,'manual',CURRENT_TIMESTAMP)"""
            ).lastrowid

        w1_resp = admin.post(
            "/api/v1/admin/workers",
            json={"full_name": "Worker One", "email": "worker1@example.test",
                  "password": "worker1-password-123"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        w2_resp = admin.post(
            "/api/v1/admin/workers",
            json={"full_name": "Worker Two", "email": "worker2@example.test",
                  "password": "worker2-password-123"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(w1_resp.status_code, 201)
        self.assertEqual(w2_resp.status_code, 201)
        worker1_id = w1_resp.get_json()["id"]
        worker2_id = w2_resp.get_json()["id"]

        def make_verified_report(loc, target_bin_id):
            created = citizen.post(
                "/api/v1/reports",
                json={"location": loc, "description": "route test", "bin_id": target_bin_id},
                headers={"X-CSRF-Token": self.csrf(citizen)},
            )
            self.assertEqual(created.status_code, 201)
            rid = created.get_json()["id"]
            verified = admin.patch(
                f"/api/v1/reports/{rid}/status",
                json={"status": "verified", "category_id": self.plastic_id},
                headers={"X-CSRF-Token": self.csrf(admin)},
            )
            self.assertEqual(verified.status_code, 200)
            return rid

        r_null_early = make_verified_report("Null Early", self.bin_id)
        r_order_2 = make_verified_report("Order 2", no_coord_bin_id)
        r_order_1 = make_verified_report("Order 1", self.bin_id)
        r_null_late = make_verified_report("Null Late", self.bin_id)
        r_cancelled = make_verified_report("Cancelled Stop", self.bin_id)
        r_other = make_verified_report("Other Worker Stop", self.bin_id)

        def assign(rid, wid, target_bin, sched, route_order=None):
            body = {
                "bin_id": target_bin,
                "worker_id": wid,
                "waste_record_id": rid,
                "scheduled_for": sched,
            }
            if route_order is not None:
                body["route_order"] = route_order
            resp = admin.post("/api/v1/assignments", json=body, headers={"X-CSRF-Token": self.csrf(admin)})
            self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
            return resp.get_json()["id"]

        a_null_early = assign(r_null_early, worker1_id, self.bin_id, "2026-12-19T08:00:00Z")
        a_order_2 = assign(r_order_2, worker1_id, no_coord_bin_id, "2026-12-19T12:00:00Z", route_order=2)
        a_order_1 = assign(r_order_1, worker1_id, self.bin_id, "2026-12-19T11:00:00Z", route_order=1)
        a_null_late = assign(r_null_late, worker1_id, self.bin_id, "2026-12-19T10:00:00Z")
        a_cancelled = assign(r_cancelled, worker1_id, self.bin_id, "2026-12-19T07:00:00Z", route_order=3)
        a_other = assign(r_other, worker2_id, self.bin_id, "2026-12-19T09:00:00Z", route_order=1)

        cancel_resp = admin.patch(
            f"/api/v1/assignments/{a_cancelled}/status",
            json={"status": "cancelled"},
            headers={"X-CSRF-Token": self.csrf(admin)},
        )
        self.assertEqual(cancel_resp.status_code, 200)

        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/v1/assignments").status_code, 401)
        self.assertEqual(citizen.get("/api/v1/assignments").status_code, 403)

        worker1 = self.app.test_client()
        self.login(worker1, "worker1@example.test", "worker1-password-123")
        listed = worker1.get("/api/v1/assignments")
        self.assertEqual(listed.status_code, 200)
        items = listed.get_json()
        ids = [item["id"] for item in items]
        self.assertNotIn(a_other, ids)
        self.assertEqual(ids, [a_order_1, a_order_2, a_cancelled, a_null_early, a_null_late])

        by_id = {item["id"]: item for item in items}
        self.assertAlmostEqual(by_id[a_order_1]["latitude"], 19.2)
        self.assertAlmostEqual(by_id[a_order_1]["longitude"], 73.1)
        self.assertIsNone(by_id[a_order_2]["latitude"])
        self.assertIsNone(by_id[a_order_2]["longitude"])
        self.assertEqual(worker1.get(f"/api/v1/assignments/{a_other}").status_code, 404)

        dashboard = worker1.get("/api/v1/worker/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        summary = dashboard.get_json()
        self.assertEqual(summary["assignments"]["total"], 4)
        self.assertEqual(summary["assignments"]["assigned"], 4)
        upcoming_ids = [item["id"] for item in summary["upcoming"]]
        self.assertNotIn(a_cancelled, upcoming_ids)
        self.assertNotIn(a_other, upcoming_ids)
        self.assertEqual(upcoming_ids, [a_order_1, a_order_2, a_null_early, a_null_late])
        self.assertAlmostEqual(summary["upcoming"][0]["latitude"], 19.2)
        self.assertAlmostEqual(summary["upcoming"][0]["longitude"], 73.1)

    def test_recycling_performance_requires_admin_and_handles_empty_dataset(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/v1/admin/recycling-performance").status_code, 401)
        citizen = self.register_citizen()
        self.assertEqual(citizen.get("/api/v1/admin/recycling-performance").status_code, 403)
        response = self.admin_client().get("/api/v1/admin/recycling-performance")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "insufficient_data")
        self.assertIsNone(payload["summary"]["recycling_rate"])
        self.assertEqual(payload["summary"]["total_collected_mass_kg"], 0.0)
        self.assertEqual(payload["summary"]["total_processed_recycled_mass_kg"], 0.0)
        self.assertEqual(payload["summary"]["processed_records"], 0)
        self.assertEqual(payload["summary"]["unprocessed_records"], 0)
        self.assertEqual(payload["summary"]["unknown_unit_records"], 0)
        self.assertEqual(payload["daily_trends"], [])
        self.assertEqual(payload["weekly_trends"], [])

    def test_recycling_performance_aggregation_categories_trends_and_unprocessed(self):
        with self.app.app_context(), db_connection() as connection:
            c1 = connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit,collection_time) "
                "VALUES(?,10,'kg','2026-12-08 09:00:00')", (self.bin_id,)
            ).lastrowid
            c2 = connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit,collection_time) "
                "VALUES(?,20,'kg','2026-12-09 10:00:00')", (self.bin_id,)
            ).lastrowid
            c3 = connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit,collection_time) "
                "VALUES(?,20,'kg','2026-12-15 11:00:00')", (self.bin_id,)
            ).lastrowid
            connection.executemany(
                "INSERT INTO recycling_records(collection_id,category_id,quantity,quantity_unit,recycling_status) "
                "VALUES(?,?,?,?,?)",
                [
                    (c1, self.plastic_id, 4, "kg", "processed"),
                    (c1, self.plastic_id, 3, "kg", "pending"),
                    (c2, self.organic_id, 6, "kg", "processed"),
                    (c2, self.plastic_id, 2, "kg", "rejected"),
                    (c3, self.plastic_id, 5, "kg", "recycled"),
                ],
            )
        payload = self.admin_client().get("/api/v1/admin/recycling-performance").get_json()
        self.assertEqual(payload["status"], "available")
        summary = payload["summary"]
        self.assertEqual(summary["total_collected_mass_kg"], 50.0)
        self.assertEqual(summary["total_processed_recycled_mass_kg"], 15.0)
        self.assertEqual(summary["total_unprocessed_quantity_kg"], 5.0)
        self.assertEqual(summary["recycling_rate"], 30.0)
        self.assertEqual(summary["recycling_rate_status"], "available")
        self.assertEqual(summary["processed_records"], 3)
        self.assertEqual(summary["unprocessed_records"], 2)
        self.assertEqual(summary["unknown_unit_records"], 0)

        by_cat = {item["name"]: item for item in payload["category_performance"]}
        self.assertEqual(by_cat["Plastic"]["processed_quantity_kg"], 9.0)
        self.assertEqual(by_cat["Plastic"]["unprocessed_quantity_kg"], 5.0)
        self.assertEqual(by_cat["Plastic"]["processed_records"], 2)
        self.assertEqual(by_cat["Plastic"]["unprocessed_records"], 2)
        self.assertEqual(by_cat["Plastic"]["share_of_processed_pct"], 60.0)
        self.assertEqual(by_cat["Organic"]["processed_quantity_kg"], 6.0)
        self.assertEqual(by_cat["Organic"]["unprocessed_quantity_kg"], 0.0)
        self.assertEqual(by_cat["Organic"]["share_of_processed_pct"], 40.0)

        daily = payload["daily_trends"]
        self.assertEqual([d["date"] for d in daily], ["2026-12-08", "2026-12-09", "2026-12-15"])
        self.assertEqual(daily[0]["collected_weight_kg"], 10.0)
        self.assertEqual(daily[0]["processed_recycled_mass_kg"], 4.0)
        self.assertEqual(daily[0]["unprocessed_quantity_kg"], 3.0)
        self.assertEqual(daily[0]["recycling_rate"], 40.0)
        self.assertEqual(daily[1]["processed_recycled_mass_kg"], 6.0)
        self.assertEqual(daily[1]["recycling_rate"], 30.0)
        self.assertEqual(daily[2]["processed_recycled_mass_kg"], 5.0)
        self.assertEqual(daily[2]["recycling_rate"], 25.0)

        weekly = payload["weekly_trends"]
        self.assertEqual([w["week_start"] for w in weekly], ["2026-12-07", "2026-12-14"])
        self.assertEqual(weekly[0]["collected_weight_kg"], 30.0)
        self.assertEqual(weekly[0]["processed_recycled_mass_kg"], 10.0)
        self.assertEqual(weekly[0]["recycling_rate"], 33.33)
        self.assertEqual(weekly[1]["collected_weight_kg"], 20.0)
        self.assertEqual(weekly[1]["processed_recycled_mass_kg"], 5.0)
        self.assertEqual(weekly[1]["recycling_rate"], 25.0)

    def test_recycling_performance_unknown_units_and_zero_collected_mass(self):
        with self.app.app_context(), db_connection() as connection:
            c_zero = connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit,collection_time) "
                "VALUES(?,0,'kg','2026-12-10 08:00:00')", (self.bin_id,)
            ).lastrowid
            connection.execute(
                "INSERT INTO recycling_records(collection_id,category_id,quantity,quantity_unit,recycling_status) "
                "VALUES(?,?,2,'kg','processed')", (c_zero, self.plastic_id)
            )
        zero_payload = self.admin_client().get("/api/v1/admin/recycling-performance").get_json()
        self.assertEqual(zero_payload["summary"]["total_collected_mass_kg"], 0.0)
        self.assertIsNone(zero_payload["summary"]["recycling_rate"])
        self.assertEqual(zero_payload["summary"]["recycling_rate_status"], "insufficient_data")

        with self.app.app_context(), db_connection() as connection:
            c_kg = connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit,collection_time) "
                "VALUES(?,10,'kg','2026-12-11 08:00:00')", (self.bin_id,)
            ).lastrowid
            connection.execute(
                "INSERT INTO collection_records(bin_id,collected_weight,collected_weight_unit,collection_time) "
                "VALUES(?,5,'lb','2026-12-11 09:00:00')", (self.bin_id,)
            )
            connection.execute(
                "INSERT INTO recycling_records(collection_id,category_id,quantity,quantity_unit,recycling_status) "
                "VALUES(?,?,500,'g','processed')", (c_kg, self.plastic_id)
            )
            connection.execute(
                "INSERT INTO recycling_records(collection_id,category_id,quantity,quantity_unit,recycling_status) "
                "VALUES(?,?,1,NULL,'pending')", (c_kg, self.organic_id)
            )
        unknown_payload = self.admin_client().get("/api/v1/admin/recycling-performance").get_json()
        self.assertEqual(unknown_payload["status"], "unit_metadata_missing")
        self.assertIsNone(unknown_payload["summary"]["recycling_rate"])
        self.assertEqual(unknown_payload["summary"]["total_collected_mass_kg"], 10.0)
        self.assertEqual(unknown_payload["summary"]["total_processed_recycled_mass_kg"], 2.0)
        self.assertEqual(unknown_payload["summary"]["unknown_unit_collection_records"], 1)
        self.assertEqual(unknown_payload["summary"]["unknown_unit_recycling_records"], 2)
        self.assertEqual(unknown_payload["summary"]["unknown_unit_records"], 3)
        self.assertTrue(unknown_payload["data_quality_warnings"])

    def test_route_plan_auth_and_parameter_validation(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/v1/admin/route-plan?latitude=19.2&longitude=73.1").status_code, 401)
        citizen = self.register_citizen()
        self.assertEqual(citizen.get("/api/v1/admin/route-plan?latitude=19.2&longitude=73.1").status_code, 403)
        admin = self.admin_client()
        for query in (
            "",
            "latitude=19.2",
            "longitude=73.1",
            "latitude=91&longitude=73.1",
            "latitude=19.2&longitude=181",
            "latitude=nan&longitude=73.1",
            "latitude=inf&longitude=73.1",
            "latitude=19.2&longitude=73.1&minimum_fill=105",
            "latitude=19.2&longitude=73.1&minimum_fill=-1",
            "latitude=19.2&longitude=73.1&limit=0",
            "latitude=19.2&longitude=73.1&limit=101",
            "latitude=19.2&longitude=73.1&limit=abc",
        ):
            response = admin.get(f"/api/v1/admin/route-plan?{query}")
            self.assertEqual(response.status_code, 400, f"Expected 400 for query: {query}")

    def test_route_plan_validation_priority_selection_ordering_and_distances(self):
        with self.app.app_context(), db_connection() as connection:
            # Remove default bin so candidate set is fully explicit.
            connection.execute("DELETE FROM smart_bins WHERE id = ?", (self.bin_id,))
            far_high_priority = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Far Priority',75,100,'high',19.22,73.10,'device')"
            ).lastrowid
            near_low_priority = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Near Lower',80,100,'high',19.205,73.10,'device')"
            ).lastrowid
            very_far_lowest = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Very Far Low',72,100,'high',19.23,73.10,'device')"
            ).lastrowid
            below_fill = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Low Fill',40,100,'normal',19.201,73.10,'device')"
            ).lastrowid
            missing_coords = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Missing Coords',90,100,'critical',NULL,NULL,'device')"
            ).lastrowid
            invalid_range = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Bad Range',90,100,'critical',95.0,73.10,'device')"
            ).lastrowid
            invalid_text = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Bad Text',90,100,'critical','not-a-num',73.10,'device')"
            ).lastrowid
            cancelled_bin = connection.execute(
                "INSERT INTO smart_bins(location,fill_level,capacity,status,latitude,longitude,reading_source) "
                "VALUES('Cancelled Bin',95,100,'cancelled',19.202,73.10,'device')"
            ).lastrowid
            # Add 5 pending reports to far_high_priority so its EcoPriority beats near_low_priority.
            for idx in range(5):
                connection.execute(
                    "INSERT INTO waste_records(category_id,bin_id,location,status,created_at) "
                    "VALUES(?,?,'Far Priority','pending',datetime('now','-1 hour'))",
                    (self.plastic_id, far_high_priority),
                )

        admin = self.admin_client()
        # With limit=2, EcoPriority selects far_high_priority and near_low_priority (excluding very_far_lowest).
        resp = admin.get("/api/v1/admin/route-plan?latitude=19.20&longitude=73.10&minimum_fill=70&limit=2")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        plan = resp.get_json()
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["method"], "ecopriority_nearest_neighbor_v1")
        self.assertIn("not road navigation", plan["note"].lower())

        items = plan["items"]
        self.assertEqual(len(items), 2)
        # Nearest-neighbor from (19.20, 73.10) visits near_low_priority (19.205) then far_high_priority (19.22).
        self.assertEqual([s["id"] for s in items], [near_low_priority, far_high_priority])
        self.assertEqual([s["route_order"] for s in items], [1, 2])
        self.assertGreater(items[1]["priority_score"], items[0]["priority_score"])
        self.assertAlmostEqual(items[0]["distance_from_previous_km"], 0.56, places=1)
        self.assertAlmostEqual(items[1]["distance_from_previous_km"], 1.67, places=1)
        self.assertEqual(
            plan["total_straight_line_km"],
            round(sum(s["distance_from_previous_km"] for s in items), 2),
        )
        self.assertEqual(items[1]["cumulative_distance_km"], plan["total_straight_line_km"])

        counts = plan["excluded_counts"]
        self.assertEqual(counts["missing_coordinates"], 1)
        self.assertEqual(counts["invalid_coordinates"], 2)
        self.assertEqual(counts["below_minimum_fill"], 1)
        self.assertEqual(counts["unavailable_status"], 1)
        self.assertEqual(counts["over_limit"], 1)
        self.assertEqual(plan["excluded_without_coordinates"], 3)
        reasons = {entry["id"]: entry["reason"] for entry in plan["excluded_bins"]}
        self.assertEqual(reasons[missing_coords], "missing_coordinates")
        self.assertEqual(reasons[invalid_range], "invalid_coordinates")
        self.assertEqual(reasons[invalid_text], "invalid_coordinates")
        self.assertEqual(reasons[below_fill], "below_minimum_fill")
        self.assertEqual(reasons[cancelled_bin], "unavailable_status")
        self.assertEqual(reasons[very_far_lowest], "over_limit")

    def test_route_plan_empty_and_non_finite_coordinate_sets(self):
        admin = self.admin_client()
        # Default bin is at 80% fill with valid coords; requiring 95% yields no_eligible_bins.
        empty_resp = admin.get("/api/v1/admin/route-plan?latitude=19.2&longitude=73.1&minimum_fill=95")
        self.assertEqual(empty_resp.status_code, 200)
        empty_plan = empty_resp.get_json()
        self.assertEqual(empty_plan["status"], "no_eligible_bins")
        self.assertEqual(empty_plan["items"], [])
        self.assertEqual(empty_plan["total_straight_line_km"], 0.0)

        with self.app.app_context(), db_connection() as connection:
            connection.execute(
                "UPDATE smart_bins SET fill_level = 96, latitude = ?, longitude = 73.1 WHERE id = ?",
                (float("inf"), self.bin_id),
            )
        inf_plan = admin.get("/api/v1/admin/route-plan?latitude=19.2&longitude=73.1&minimum_fill=90").get_json()
        self.assertEqual(inf_plan["status"], "insufficient_coordinates")
        self.assertEqual(inf_plan["items"], [])
        self.assertEqual(inf_plan["excluded_counts"]["invalid_coordinates"], 1)


class MigrationTests(unittest.TestCase):
    def test_flask_frontend_template_and_static_roots(self):
        app = create_app({"TESTING": True, "SECRET_KEY": "test"})
        self.assertEqual(
            (Path(app.root_path) / app.template_folder).resolve(),
            PROJECT_ROOT / "frontend" / "templates",
        )
        self.assertEqual(
            Path(app.static_folder).resolve(),
            PROJECT_ROOT / "frontend" / "static",
        )
        self.assertTrue((PROJECT_ROOT / "frontend" / "templates").is_dir())
        self.assertTrue((PROJECT_ROOT / "frontend" / "static").is_dir())

    def test_importing_app_factory_does_not_create_or_migrate_database(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "must-not-exist.sqlite"
            create_app({"TESTING": True, "SECRET_KEY": "test", "DATABASE_PATH": target})
            self.assertFalse(target.exists())

    def test_existing_v1_database_is_backed_up_and_rows_are_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "legacy.sqlite"
            connection = sqlite3.connect(copy)
            fixture = PROJECT_ROOT / "tests" / "fixtures" / "v1_schema.sql"
            connection.executescript(fixture.read_text(encoding="utf-8"))
            connection.close()
            before = database.DB_PATH
            database.DB_PATH = copy
            try:
                version_before = database._read_schema_version(copy)
                self.assertEqual(version_before, 1)
                initialize_database()
                backups = list(Path(td).glob("legacy.pre-migration-*.sqlite.bak"))
                self.assertEqual(len(backups), 1)
                connection = sqlite3.connect(copy)
                try:
                    self.assertEqual(connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 2)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM smart_bins").fetchone()[0], 10)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM waste_categories").fetchone()[0], 8)
                    columns = {row[1] for row in connection.execute("PRAGMA table_info(collection_assignments)")}
                    self.assertIn("waste_record_id", columns)
                finally:
                    connection.close()
            finally:
                database.DB_PATH = before


if __name__ == "__main__":
    unittest.main()
