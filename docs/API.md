# EcoSort backend API (v1)

The Flask server serves same-origin JSON at `/api/v1`. Responses use JSON; errors use
`{"error":{"message":"..."}}`. Times are SQLite UTC timestamps. Role and record
ownership checks happen on the server.

## Session and CSRF flow

1. `GET /api/v1/auth/csrf` creates/returns a CSRF token and session cookie.
2. Send the cookie and `X-CSRF-Token` header on every `POST`, `PATCH`, `PUT`, or `DELETE`.
3. `POST /api/v1/auth/register` accepts `full_name`, `email`, and `password`; public
   registration always creates a citizen, regardless of extra input fields.
4. `POST /api/v1/auth/login` accepts `email` and `password`. Fetch the current CSRF token
   after login because the session token rotates.
5. `POST /api/v1/auth/logout` ends the session. `GET /api/v1/auth/me` returns the user.

Passwords must contain 10–256 characters. Configure `ECOSORT_SECRET_KEY` in production;
development generates a process-local random key. Cookies are HttpOnly and SameSite=Lax.
For HTTPS deployments set `ECOSORT_COOKIE_SECURE=1`. If the frontend is served from a
different origin, set `ECOSORT_FRONTEND_ORIGIN` to that exact origin; CORS is otherwise
disabled. Browser requests must include credentials.

Create the first administrator locally with `python -m backend.create_admin`. It prompts
for the password without echoing it. Never add an admin role to public registration.
Run `python -m backend.database` to apply migrations, or start with `python -m backend.app`;
both paths back up an existing database before applying a pending versioned migration.
The backup is written beside the database as `*.pre-migration-<UTC timestamp>*.bak`.
Importing `backend.app` alone does not initialize the database.

## Implemented endpoints

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/v1/health` | Public | Health check |
| `GET /api/v1/categories` | Authenticated | Waste category options |
| `GET /api/v1/bins` | Authenticated | Stored bin locations and readings, including `reading_source` |
| `GET /api/v1/bins/nearby?latitude=&longitude=&radius_km=` | Authenticated | Nearby bins with coordinates |
| `POST /api/v1/bins/{id}/readings` | Admin | Record manual, device, or simulated reading |
| `POST /api/v1/admin/bins` | Admin | Create bin with optional map coordinates |
| `PATCH /api/v1/admin/bins/{id}` | Admin | Maintain bin location, capacity, and coordinates |
| `POST /api/v1/reports` | Citizen | Submit JSON or multipart report; multipart image field is `image` |
| `GET /api/v1/reports` | Citizen/Admin | Own reports or admin report queue |
| `GET /api/v1/reports/{id}` | Owner/Admin | Report and status history |
| `GET /api/v1/reports/{id}/image` | Owner/Admin | Authorized uploaded image |
| `POST /api/v1/reports/{id}/classify-image` | Admin | Invoke configured image-model adapter; returns 503 if none is configured |
| `PATCH /api/v1/reports/{id}/status` | Admin | Set status and optional verified category |
| `GET /api/v1/citizen/dashboard` | Citizen | Own report totals and recent reports |
| `GET /api/v1/citizen/collection-updates` | Citizen | Collections for bins tied to own reports |
| `GET /api/v1/citizen/recommendations` | Citizen | Disposal guidance based on own categorized reports |
| `GET /api/v1/worker/dashboard` | Worker | Assignment totals and upcoming work |
| `GET /api/v1/assignments` | Admin/Worker | All assignments or the worker's own |
| `GET /api/v1/assignments/{id}` | Admin/Assigned Worker | Collection and bin details |
| `POST /api/v1/assignments` | Admin | Assign a verified report and its bin to a worker |
| `POST /api/v1/assignments/{id}/accept` | Assigned Worker | Accept an assignment |
| `POST /api/v1/assignments/{id}/start` | Accepted Worker | Start collection |
| `POST /api/v1/assignments/{id}/complete` | Assigned Worker | Complete collection with collected weight in kg; repeat completion is idempotent |
| `PATCH /api/v1/assignments/{id}/status` | Admin | Cancel an assignment |
| `GET /api/v1/assignments/collections` | Admin/Worker | Collection history, scoped for workers |
| `GET /api/v1/admin/dashboard` | Admin | Operational overview from database records |
| `GET /api/v1/admin/workers` | Admin | Worker list |
| `POST /api/v1/admin/workers` | Admin | Provision worker with initial password |
| `PATCH /api/v1/admin/workers/{id}/active` | Admin | Activate/deactivate worker |
| `POST /api/v1/admin/recycling-records` | Admin | Record recycling quantity (kg) and status |
| `GET /api/v1/admin/ecopriority` | Admin | Explainable rule-based priority queue |
| `GET /api/v1/admin/hotspots` | Admin | Explainable geographic clusters from geocoded reports in the last 30 days |
| `GET /api/v1/admin/circularity` | Admin | Recycled kg / collected kg, with data quality state |
| `GET /api/v1/admin/route-plan?latitude=&longitude=&minimum_fill=` | Admin | Route order preview for geocoded bins |
| `GET /api/v1/admin/waste-forecast` | Admin | Four-week report-volume trend forecast when enough history exists |
| `GET /api/v1/admin/analytics` | Admin | Chart-ready report, collection, recycling aggregates |

Assignment creation requires a report that an admin has marked `verified`; it moves the
report to `assigned`. The assigned worker must accept and start it before completion.
Completion creates exactly one collection record, updates the linked report to
`collected`, and writes its status history in the same transaction. Recycling records
currently accept kilograms only. Legacy rows without kg units are excluded from mass
aggregates and cause `unit_metadata_missing` when they affect the circularity calculation.
Bin readings include `simulated`, `device`, or `manual` source; current seeded readings
are simulated until a real device integration is configured.
Images are decoded with Pillow, allow-listed as JPG/JPEG, PNG, or WebP, capped at 5 MB
per request and 4096 pixels per dimension (16 megapixels total). Stored filenames are
random server-generated names outside the static frontend directory.

## P1 calculation behavior

- **EcoPriority:** fill level contributes up to 65 points; pending reports linked to the
  bin contribute up to 25; wait time contributes up to 10. The response includes factors
  and `method: rule_based_v1`.
- **Hotspots:** reports in the last 30 days with valid coordinates are clustered by
  Haversine distance. A connected pair is joined when it is within 250 m, and a cluster
  must contain at least three reports. Severity is a transparent 0–100 score: up to 50
  points for report frequency and up to 50 for how recently its newest report was filed.
  This is rule-based geospatial clustering, not an AI/ML prediction.

Example response:

```json
{
  "status": "available",
  "clustering_radius_meters": 250.0,
  "lookback_days": 30,
  "minimum_reports": 3,
  "method": "haversine_connected_components_v1",
  "source": "geocoded_waste_reports",
  "items": [{
    "hotspot_id": "hotspot-1a2b3c4d5e6f7890",
    "latitude": 19.2,
    "longitude": 73.1,
    "report_count": 3,
    "waste_categories": [{"category_id": 1, "name": "Plastic", "report_count": 2}],
    "oldest_report_at": "2026-12-18 09:00:00",
    "most_recent_report_at": "2026-12-18 11:00:00",
    "severity": "high",
    "severity_score": 65,
    "explanation": "3 reports contribute 15/50 frequency points; ..."
  }]
}
```
When no cluster meets the minimum, `items` is empty and `status` is
`insufficient_data`. The 250 m radius can be overridden through the Flask
`HOTSPOT_CLUSTER_RADIUS_METERS` configuration value.
- **Circularity:** processed recycled mass divided by collected mass. The score is null
  when there is insufficient mass data, legacy unit metadata is missing, or recycled
  mass exceeds collected mass.

## ML status

Report submission does not generate a classification. Image classification is exposed
through `/reports/{id}/classify-image` and requires an `IMAGE_CLASSIFIER` callable in
Flask app configuration. The adapter must return `category_id`, `confidence` (0–1),
`method`, and `model_version`. The route persists only that adapter's result and returns
503 when no image model is configured. The existing text Naive Bayes module is not used
for image classification. No trained image artifact is bundled.

## Still to implement

Road-aware route optimization, mass-based forecasting, a real IoT device adapter, image
classification, and richer admin report filters are follow-up work. The route preview uses
a straight-line nearest-neighbor heuristic, not road routing; it
requires coordinates and identifies bins excluded for missing coordinates. The forecast
is a simple report-count trend and returns insufficient data until it has 12 weeks of
history with at least 8 active weeks and 24 reports. Recommendations are rule-based
disposal guidance grounded in waste-category records, not a generated AI model. These
limitations are included in endpoint responses rather than hidden from the interface.

## Existing duplicate bins and coordinate entry

The current database contains duplicate rows for each of the five seeded locations.
Do not delete or merge them automatically. First inspect each bin ID, sensor/source,
reading history, and any assignment/report references. Enter verified coordinates for
the selected bin IDs through the admin API, for example:

```http
PATCH /api/v1/admin/bins/3
Content-Type: application/json
X-CSRF-Token: <session token>

{"latitude": 19.24, "longitude": 73.13}
```

To reconcile a duplicate pair, make a separate database backup, choose a canonical bin
only after checking all references, then update referencing rows in a reviewed SQLite
transaction and verify foreign keys and row counts before considering any archival step.
The current API does not merge or delete bins.
