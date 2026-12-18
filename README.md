# NextCycle

NextCycle combines a Flask and SQLite API with the citizen, administrator, and worker dashboards. The dashboards use the same Flask session and role checks as the API.

## Run locally

1. Activate your Python virtual environment.
2. Install the dependencies with `pip install -r requirements.txt`.
3. Apply the versioned database migrations with `python -m backend.database`.
4. Start Flask with `python -m backend.app`.
5. Open `http://127.0.0.1:5000/`.

Set `ECOSORT_SECRET_KEY` before running in production. Configure `ECOSORT_DATABASE_PATH` only when you intentionally need a different database location. The application uses `backend/ecosort.db` by default and does not initialize or migrate it merely by importing the app factory.

Public registration creates citizen accounts only. Admin and worker access requires accounts provisioned through the existing backend administration process. Never add administrator or worker roles to public registration.

The frontend uses the same-origin API at `/api/v1`. Mutating API requests use the session cookie and the CSRF token returned by `/api/v1/auth/csrf`. Bin readings identify simulated sources, and image classification stays unavailable until a real image-model adapter is configured.

## Tests

Run the automated suite with `python -m unittest discover -s tests -v`. Tests use temporary SQLite databases and do not use the local EcoSort database.

API details and diagnostic commands are in [docs/API.md](docs/API.md) and [docs/DIAGNOSTICS.md](docs/DIAGNOSTICS.md).
