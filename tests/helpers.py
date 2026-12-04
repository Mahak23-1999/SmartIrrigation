"""Shared test setup. Tests run against a REAL MySQL/MariaDB database whose name must end in _test.

    MYSQL_HOST / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DATABASE are read from the environment
    (defaults below match README section "Running the tests").
"""
import io
import itertools
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("MYSQL_DATABASE", "smart_irrigation_test")
os.environ.setdefault("MYSQL_USER", "si")
os.environ.setdefault("MYSQL_PASSWORD", "si_test_pw")

import app as appmod  # noqa: E402
import auth  # noqa: E402
from db import connect, init_db  # noqa: E402
from PIL import Image  # noqa: E402

_counter = itertools.count(1)
GOOD_PW = "abc12345"


def make_app():
    tmp = tempfile.mkdtemp(prefix="si_uploads_")
    app = appmod.create_app({"TESTING": True, "UPLOAD_DIR": Path(tmp)})
    assert app.config["MYSQL_DATABASE"].endswith("_test"), "refusing to wipe a non-test database"
    with app.app_context():
        db = connect()
        db.execute("SET FOREIGN_KEY_CHECKS=0")
        for r in db.all("SHOW TABLES"):
            db.execute(f"DROP TABLE `{list(r.values())[0]}`")
        db.execute("SET FOREIGN_KEY_CHECKS=1")
        db.commit()
        db.close()
    init_db(app)
    return app


def png_bytes(size=(120, 90), color=(40, 120, 60), fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = make_app()

    def setUp(self):
        auth.reset_throttle()

    def new_client(self, name=None, **extra):
        """Register a fresh user and return (client, user_id)."""
        n = next(_counter)
        c = self.app.test_client()
        body = {"name": name or f"Farmer {n}", "identifier": f"farmer{n}_{os.getpid()}", "password": GOOD_PW,
                "state": "Uttar Pradesh", "district": "Agra"}
        body.update(extra)
        r = c.post("/api/register", json=body)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with self.app.app_context():
            from db import get_db
            uid = get_db().scalar("SELECT id FROM users WHERE identifier=%s", (body["identifier"],))
        return c, uid

    def query(self, sql, params=()):
        with self.app.app_context():
            db = connect()
            try:
                return db.all(sql, params)
            finally:
                db.close()

    def execute(self, sql, params=()):
        with self.app.app_context():
            db = connect()
            db.execute(sql, params)
            db.commit()
            db.close()

    def post_form(self, c, **over):
        data = {"title": "Yellow spots on mustard leaves", "body": "Lower leaves show yellow spots after the rain, spreading upward since a week.",
                "crop": "mustard", "category": "crop-diseases", "state": "Uttar Pradesh", "district": "Agra", "village": "Fatehabad"}
        data.update(over)
        return data

    def create_post(self, c, images=(), **over):
        data = self.post_form(c, **over)
        files = [(io.BytesIO(b), n) for n, b in images]
        for f in files:
            pass
        payload = dict(data)
        if images:
            payload["images"] = [(io.BytesIO(b), n) for n, b in images]
        r = c.post("/api/community/posts", data=payload, content_type="multipart/form-data")
        return r

    def answer(self, c, post_id, body="Spray a copper-based fungicide as per the label and avoid overhead watering for a week.", parent_id=None):
        payload = {"body": body}
        if parent_id:
            payload["parent_id"] = parent_id
        return c.post(f"/api/community/posts/{post_id}/answers", json=payload)
