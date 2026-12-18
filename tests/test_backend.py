import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

import backend.database as database
from backend.app import create_app
from backend.database import db_connection, initialize_database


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
