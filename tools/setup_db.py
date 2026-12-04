"""
Create all tables and seed defaults (safe to run again). Uses the MYSQL_* values from .env.

    python tools/setup_db.py

The database and MySQL user must already exist: run sql/create_database.sql once as a MySQL administrator.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app          # noqa: E402
from db import connect              # noqa: E402

app = create_app()                  # create_app() runs init_db() and exits with a readable message on failure
with app.app_context():
    db = connect()
    tables = [list(r.values())[0] for r in db.all("SHOW TABLES")]
    db.close()
print(f"Database ready: {len(tables)} tables.")
print(", ".join(sorted(tables)))
