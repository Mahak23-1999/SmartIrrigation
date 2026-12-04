"""
Copy data from the ORIGINAL SQLite database (instance/irrigation.db of the old project) into MySQL.

    python tools/migrate_sqlite_to_mysql.py path/to/irrigation.db          # dry run, only counts
    python tools/migrate_sqlite_to_mysql.py path/to/irrigation.db --apply  # really copy

Rules
  * The MySQL connection comes from .env (MYSQL_*), like the app. The schema is created first if missing.
  * Safe to re-run: users are matched by identifier, settings are upserted, readings/events/commands are only
    copied when the MySQL tables for them are still empty (so a second run cannot duplicate them).
  * Passwords are copied as they are (the hash format is unchanged), so existing logins keep working.
  * Readings from device ids starting with "sim" are flagged is_simulated=1.
  * The old `analyses` table (summary text only, no soil values) cannot fill the new soil_analyses table
    (which needs a stored report), so it is NOT migrated. The count is printed so nothing is lost silently.
"""
import argparse
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app          # noqa: E402
from db import connect, init_db     # noqa: E402


def ts(value):
    """Old timestamps are 'YYYY-MM-DD HH:MM:SS' text. Return a datetime, or now() if unreadable."""
    try:
        return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return datetime.now().replace(microsecond=0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sqlite_file")
    ap.add_argument("--apply", action="store_true", help="write to MySQL (default is a dry run)")
    args = ap.parse_args()
    src_path = Path(args.sqlite_file)
    if not src_path.exists():
        raise SystemExit(f"SQLite file not found: {src_path}")
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row

    def rows(table):
        try:
            return src.execute(f"SELECT * FROM {table}").fetchall()
        except sqlite3.OperationalError:
            return []

    old = {t: rows(t) for t in ("users", "readings", "events", "settings", "commands", "analyses")}
    print("Found in SQLite:", {t: len(r) for t, r in old.items()})
    if not args.apply:
        print("Dry run only. Add --apply to copy.")
        return

    app = create_app()                       # also runs init_db (creates tables if needed)
    with app.app_context():
        db = connect()
        try:
            added_users = 0
            for u in old["users"]:
                if db.one("SELECT id FROM users WHERE identifier=%s", (u["identifier"],)):
                    continue
                db.execute("INSERT INTO users(name, identifier, password_hash, created_at) VALUES (%s,%s,%s,%s)",
                           (u["name"][:60], u["identifier"], u["password_hash"], ts(u["created_at"])))
                added_users += 1

            for s in old["settings"]:
                db.execute("INSERT INTO irrigation_settings(setting_key, setting_value) VALUES (%s,%s) "
                           "ON DUPLICATE KEY UPDATE setting_value=VALUES(setting_value)", (s["key"], s["value"]))

            n_read = n_evt = n_cmd = 0
            if db.scalar("SELECT COUNT(*) FROM sensor_readings") == 0:
                for r in old["readings"]:
                    db.execute("INSERT INTO sensor_readings(ts, device_id, moisture_raw, moisture_pct, pump_on, temperature, humidity, is_simulated) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                               (ts(r["ts"]), r["device_id"], r["moisture_raw"], r["moisture_pct"], int(bool(r["pump_on"])),
                                r["temperature"], r["humidity"], 1 if str(r["device_id"]).lower().startswith("sim") else 0))
                    n_read += 1
            if db.scalar("SELECT COUNT(*) FROM events") == 0:
                for e in old["events"]:
                    db.execute("INSERT INTO events(ts, kind, message) VALUES (%s,%s,%s)", (ts(e["ts"]), e["kind"][:20], e["message"][:255]))
                    n_evt += 1
            if db.scalar("SELECT COUNT(*) FROM pump_commands") == 0:
                for c in old["commands"]:
                    t = ts(c["ts"])
                    status = "delivered" if c["delivered"] else "expired"        # an old undelivered command must never fire now
                    db.execute("INSERT INTO pump_commands(ts, command, source, status, expires_at, delivered_at) VALUES (%s,%s,'manual',%s,%s,%s)",
                               (t, c["command"], status, t + timedelta(minutes=2), t if c["delivered"] else None))
                    n_cmd += 1
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    print(f"Copied: users={added_users} readings={n_read} events={n_evt} commands={n_cmd} settings={len(old['settings'])}")
    if old["analyses"]:
        print(f"NOT migrated: {len(old['analyses'])} old crop-analysis summaries (the new schema stores full soil reports).")


if __name__ == "__main__":
    main()
