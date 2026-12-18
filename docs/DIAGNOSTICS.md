# Read-only database diagnostics

Run these commands from the repository root. They list existing tables, waste
categories, or smart bins; they do not seed or modify the database.

```powershell
python -m backend.diagnostics.check_database
python -m backend.diagnostics.check_categories
python -m backend.diagnostics.check_bins
```

Use the project's virtual environment's Python executable if it is active in your
shell. The commands use the database path configured by EcoSort and should be run
only when that database is available.
