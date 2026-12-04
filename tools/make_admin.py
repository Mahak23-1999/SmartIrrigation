"""
Give a registered user the moderator or admin role (moderators can review community reports).

    python tools/make_admin.py someone@example.com              # admin
    python tools/make_admin.py someone@example.com --role moderator
    python tools/make_admin.py someone@example.com --role user  # remove the role
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app          # noqa: E402
from db import connect              # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("identifier", help="the email or username the person registered with")
ap.add_argument("--role", choices=["admin", "moderator", "user"], default="admin")
args = ap.parse_args()

app = create_app()
with app.app_context():
    db = connect()
    cur = db.execute("UPDATE users SET role=%s WHERE identifier=%s", (args.role, args.identifier.strip().lower()))
    db.commit()
    changed = cur.rowcount
    db.close()
print(f"{args.identifier}: role set to {args.role}" if changed else f"No user found with identifier '{args.identifier}' (or the role was already {args.role}).")
