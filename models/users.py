"""User and profile operations."""
import re

from db import now

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,30}$")


def location_text(row):
    parts = [row.get("village"), row.get("district"), row.get("state")]
    return ", ".join(p for p in parts if p)


def short_location(row):
    parts = [row.get("district"), row.get("state")]
    return ", ".join(p for p in parts if p)


def get_user(db, user_id):
    return db.one("SELECT * FROM users WHERE id=%s AND is_active=1", (user_id,))


def get_by_identifier(db, identifier):
    return db.one("SELECT * FROM users WHERE identifier=%s", (identifier,))


def create_user(db, name, identifier, password_hash, state=None, district=None):
    cur = db.execute("INSERT INTO users(name, identifier, password_hash, state, district, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                     (name, identifier, password_hash, state, district, now()))
    return cur.lastrowid


def get_crops(db, user_id):
    return [r["crop"] for r in db.all("SELECT crop FROM user_crops WHERE user_id=%s ORDER BY crop", (user_id,))]


def get_expertise(db, user_id):
    return db.all("SELECT c.id, c.slug, c.name FROM user_expertise e JOIN categories c ON c.id=e.category_id "
                  "WHERE e.user_id=%s ORDER BY c.sort_order", (user_id,))


def update_profile(db, user_id, fields, crops, expertise_ids):
    db.execute("UPDATE users SET name=%s, village=%s, district=%s, state=%s, experience_years=%s, bio=%s WHERE id=%s",
               (fields["name"], fields["village"], fields["district"], fields["state"],
                fields["experience_years"], fields["bio"], user_id))
    db.execute("DELETE FROM user_crops WHERE user_id=%s", (user_id,))
    for crop in crops:
        db.execute("INSERT IGNORE INTO user_crops(user_id, crop) VALUES (%s,%s)", (user_id, crop))
    db.execute("DELETE FROM user_expertise WHERE user_id=%s", (user_id,))
    for cid in expertise_ids:
        db.execute("INSERT IGNORE INTO user_expertise(user_id, category_id) VALUES (%s,%s)", (user_id, cid))


def set_avatar(db, user_id, path):
    old = db.scalar("SELECT avatar_path FROM users WHERE id=%s", (user_id,))
    db.execute("UPDATE users SET avatar_path=%s WHERE id=%s", (path, user_id))
    return old
