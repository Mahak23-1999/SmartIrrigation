"""Existing project features: pages, auth, ESP32 API, irrigation, crop recommendation, soil analysis, upload."""
import io
import unittest

import recommender
from services import soil_ocr
from tests.helpers import Base, png_bytes

GOOD = {"N": 90, "P": 45, "K": 40, "ph": 6.5, "temperature": 22, "humidity": 60, "rainfall": 150}
PAGES_PUBLIC = ["/", "/about", "/login"]
PAGES_PRIVATE = ["/dashboard", "/irrigation", "/crop", "/report", "/community", "/community/new", "/community/leaderboard",
                 "/assistant", "/notifications", "/profile/edit"]


class CoreTests(Base):
    # ---- database
    def test_mysql_connectivity_and_schema(self):
        tables = {list(r.values())[0] for r in self.query("SHOW TABLES")}
        for t in ("users", "sensor_readings", "irrigation_settings", "pump_commands", "crop_recommendations", "soil_reports",
                  "soil_analyses", "posts", "post_images", "answers", "answer_votes", "accepted_solutions", "farmer_reputation",
                  "leaderboard_records", "notifications", "reputation_events", "content_reports", "categories"):
            self.assertIn(t, tables)
        self.assertEqual(len(self.query("SELECT id FROM categories")), 9)
        fks = self.query("SELECT COUNT(*) n FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=DATABASE()")
        self.assertGreater(fks[0]["n"], 15)

    # ---- pages
    def test_public_pages(self):
        c = self.app.test_client()
        for p in PAGES_PUBLIC:
            self.assertEqual(c.get(p).status_code, 200, p)

    def test_private_pages_redirect_when_logged_out(self):
        c = self.app.test_client()
        for p in PAGES_PRIVATE:
            r = c.get(p)
            self.assertEqual(r.status_code, 302, p)
            self.assertIn("/login", r.headers["Location"])

    def test_private_pages_after_login(self):
        c, _ = self.new_client()
        for p in PAGES_PRIVATE:
            self.assertEqual(c.get(p).status_code, 200, p)

    def test_no_emojis_in_rendered_pages(self):
        import re
        c, _ = self.new_client()
        pat = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
        for p in PAGES_PUBLIC + PAGES_PRIVATE:
            self.assertIsNone(pat.search(c.get(p).get_data(as_text=True)), p)

    # ---- auth
    def test_register_validation_hashing_duplicate(self):
        c = self.app.test_client()
        r = c.post("/api/register", json={"name": "A", "identifier": "x", "password": "123"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("password", r.get_json()["fields"])
        self.assertEqual(c.post("/api/register", json={"name": "Hash Check", "identifier": "hashcheck", "password": "secret123"}).status_code, 200)
        row = self.query("SELECT password_hash FROM users WHERE identifier='hashcheck'")[0]
        self.assertNotIn("secret123", row["password_hash"])
        self.assertEqual(c.post("/api/register", json={"name": "Hash Check", "identifier": "hashcheck", "password": "secret123"}).status_code, 409)

    def test_login_logout_wrong_password_and_throttle(self):
        c, _ = self.new_client(identifier="login_user_1")
        self.assertEqual(self.app.test_client().post("/api/login", json={"identifier": "login_user_1", "password": "nope12345"}).status_code, 401)
        ok = self.app.test_client().post("/api/login", json={"identifier": "login_user_1", "password": "abc12345", "next": "/crop"})
        self.assertEqual(ok.get_json()["redirect"], "/crop")
        evil = self.app.test_client().post("/api/login", json={"identifier": "login_user_1", "password": "abc12345", "next": "//evil.com"})
        self.assertEqual(evil.get_json()["redirect"], "/dashboard")
        c.get("/logout")
        self.assertEqual(c.get("/dashboard").status_code, 302)
        t = self.app.test_client()
        codes = [t.post("/api/login", json={"identifier": "ghost_user", "password": "bad12345"}).status_code for _ in range(10)]
        self.assertEqual(codes[-1], 429)

    def test_cross_site_post_blocked(self):
        c, _ = self.new_client()
        r = c.post("/api/settings", json={"dry_threshold": 3500, "wet_threshold": 3000}, headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)

    # ---- crop recommendation (ML) and rules fallback
    def test_recommend_ml_and_validation(self):
        c, _ = self.new_client()
        r = c.post("/api/recommend", json={"N": 80, "P": 47, "K": 40, "ph": 6.4, "temperature": 23, "humidity": 82, "rainfall": 236})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertEqual(d["engine"], "ml")
        self.assertEqual(d["crop"], "Rice")
        self.assertEqual(len(d["factors"]), 7)
        self.assertIn("Hold-out accuracy", d["method"])
        self.assertEqual(self.query("SELECT top_crop FROM crop_recommendations ORDER BY id DESC LIMIT 1")[0]["top_crop"], "Rice")
        far = c.post("/api/recommend", json=dict(GOOD, rainfall=1600)).get_json()
        self.assertTrue(far["warnings"], "out-of-training-range input must warn")
        bad = c.post("/api/recommend", json=dict(GOOD, ph=20, N="abc"))
        self.assertEqual(bad.status_code, 400)
        self.assertIn("ph", bad.get_json()["fields"])
        self.assertEqual(c.post("/api/recommend", json={k: v for k, v in GOOD.items() if k != "K"}).status_code, 400)

    def test_rule_based_fallback_is_labelled_and_unchanged(self):
        rice = {"N": 90, "P": 45, "K": 45, "ph": 6.2, "temperature": 27, "humidity": 82, "rainfall": 1600}
        r = recommender.recommend_rules(rice)
        self.assertEqual(r["crop"], "Rice")
        self.assertEqual(r["engine"], "rules")
        self.assertIn("not a trained ML model", r["method"])

    def test_model_info(self):
        c, _ = self.new_client()
        d = c.get("/api/model-info").get_json()
        self.assertEqual(d["engine"], "ml")
        self.assertGreater(d["holdout_accuracy"], 0.9)

    # ---- soil analysis
    def test_analyze_stores_report(self):
        c, uid = self.new_client()
        d = c.post("/api/analyze", json=GOOD).get_json()
        for key in ("summary", "ph", "findings", "next_steps", "how", "disclaimer", "values", "recommendation"):
            self.assertIn(key, d)
        self.assertIn("laboratory", d["disclaimer"].lower())
        self.assertEqual(len(self.query("SELECT id FROM soil_reports WHERE user_id=%s", (uid,))), 1)
        self.assertEqual(len(self.query("SELECT id FROM soil_analyses WHERE user_id=%s", (uid,))), 1)
        c.post("/api/analyze", json=dict(GOOD, source="upload", source_file="soil.pdf"))
        self.assertEqual(self.query("SELECT source FROM soil_reports WHERE user_id=%s ORDER BY id DESC LIMIT 1", (uid,))[0]["source"], "upload")

    # ---- upload / OCR
    def test_upload_validation(self):
        c, _ = self.new_client()
        post = lambda data, name: c.post("/api/upload-report", data={"report": (io.BytesIO(data), name)}, content_type="multipart/form-data")
        self.assertEqual(post(b"hi", "r.exe").status_code, 400)
        self.assertEqual(post(b"not a pdf", "r.pdf").status_code, 400)
        self.assertEqual(post(b"%PDF" + b"0" * (5 * 1024 * 1024 + 10), "r.pdf").status_code, 400)
        self.assertEqual(c.post("/api/upload-report", data={}, content_type="multipart/form-data").status_code, 400)

    def test_upload_unreadable_pdf_is_honest(self):
        c, _ = self.new_client()
        r = c.post("/api/upload-report", data={"report": (io.BytesIO(b"%PDF-1.4 broken"), "r.pdf")}, content_type="multipart/form-data").get_json()
        self.assertFalse(r["extracted"])
        self.assertEqual(r["values"], {})
        self.assertTrue(r["needs_review"])

    def test_ocr_parses_text_and_checks_units(self):
        txt = "Soil Health Report\nAvailable Nitrogen (N)   88 kg/ha  Low\nAvailable Phosphorus (P2O5) 42 kg/ha\nPotassium (K2O): 51\nSoil pH 6.8\nOrganic Carbon 0.5 %"
        v = soil_ocr.parse_values(txt)
        self.assertEqual({k: x["value"] for k, x in v.items()}, {"N": 88.0, "P": 42.0, "K": 51.0, "ph": 6.8})
        self.assertEqual(soil_ocr.parse_values("nothing useful here"), {})

    def test_ocr_image_end_to_end_if_tesseract_present(self):
        with self.app.app_context():
            ok, _ = soil_ocr.tesseract_status()
        if not ok:
            self.skipTest("Tesseract not installed")
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("RGB", (900, 300), "white")
        d = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)
        except OSError:
            font = ImageFont.load_default()
        for i, line in enumerate(["Nitrogen: 90", "Phosphorus: 45", "Potassium: 40", "Soil pH: 6.5"]):
            d.text((30, 20 + i * 60), line, fill="black", font=font)
        buf = io.BytesIO(); img.save(buf, "PNG")
        c, _ = self.new_client()
        r = c.post("/api/upload-report", data={"report": (io.BytesIO(buf.getvalue()), "s.png")}, content_type="multipart/form-data").get_json()
        self.assertTrue(r["extracted"], r)
        self.assertEqual(r["values"].get("N"), 90.0)
        self.assertEqual(r["values"].get("ph"), 6.5)

    # ---- ESP32 device API
    def test_device_flow_demo_live_simulated(self):
        self.execute("DELETE FROM sensor_readings")
        c, _ = self.new_client()
        d = c.get("/api/dashboard").get_json()
        self.assertEqual(d["mode"], "demo")
        self.assertTrue(d["temperature"]["demo"])
        hdr = {"X-Device-Key": self.app.config["DEVICE_KEY"]}
        self.assertEqual(c.post("/api/sensor", json={"moisture_raw": 3000}).status_code, 401)
        self.assertEqual(c.post("/api/sensor", json={"moisture_raw": 99999}, headers=hdr).status_code, 400)
        self.assertEqual(c.post("/api/sensor", json={"moisture_raw": "x"}, headers=hdr).status_code, 400)
        r = c.post("/api/sensor", json={"device_id": "esp32-01", "moisture_raw": 3300, "pump_on": True}, headers=hdr)
        self.assertEqual(r.status_code, 200)
        self.assertIn("moisture_pct", r.get_json())
        d = c.get("/api/dashboard").get_json()
        self.assertEqual((d["mode"], d["connection"]["state"]), ("live", "online"))
        self.assertIsNone(d["temperature"]["value"])
        self.assertTrue(d["pump"]["on"])
        c.post("/api/sensor", json={"device_id": "sim-esp32", "moisture_raw": 2800}, headers=hdr)
        self.assertEqual(c.get("/api/dashboard").get_json()["mode"], "simulated")
        rd = c.get("/api/readings").get_json()["readings"]
        self.assertEqual(rd[0]["source"], "simulated")
        c.post("/api/sensor", json={"device_id": "esp32-01", "moisture_raw": 3100, "temperature": 31.5, "humidity": 55}, headers=hdr)
        d = c.get("/api/dashboard").get_json()
        self.assertEqual(d["temperature"]["value"], 31.5)
        h = c.get("/api/history?hours=6").get_json()
        self.assertGreaterEqual(len(h["points"]), 3)

    def test_settings_validation_and_roundtrip(self):
        c, _ = self.new_client()
        self.assertEqual(c.post("/api/settings", json={"dry_threshold": 3000, "wet_threshold": 3500}).status_code, 400)
        self.assertEqual(c.post("/api/settings", json={"dry_threshold": 3600, "wet_threshold": 3100, "mode": "bad"}).status_code, 400)
        self.assertEqual(c.post("/api/settings", json={"dry_threshold": 3600, "wet_threshold": 3100, "farm_location": "<script>"}).status_code, 400)
        ok = c.post("/api/settings", json={"dry_threshold": 3600, "wet_threshold": 3100, "mode": "manual", "farm_location": "Agra,IN",
                                           "weather_hold_enabled": True, "max_run_seconds": 120}).get_json()["settings"]
        self.assertEqual((ok["mode"], ok["farm_location"], ok["weather_hold_enabled"], ok["max_run_seconds"]), ("manual", "Agra,IN", True, 120))
        self.assertEqual(c.get("/api/settings").get_json()["dry_threshold"], 3600)
        c.post("/api/settings", json={"dry_threshold": 3500, "wet_threshold": 3000, "mode": "auto", "weather_hold_enabled": False, "max_run_seconds": 300})

    def test_pump_command_flow_expiry_and_firmware_fields(self):
        c, _ = self.new_client()
        hdr = {"X-Device-Key": self.app.config["DEVICE_KEY"]}
        c.post("/api/settings", json={"dry_threshold": 3500, "wet_threshold": 3000, "mode": "manual"})
        self.assertEqual(c.post("/api/pump", json={"command": "explode"}).status_code, 400)
        r = c.post("/api/pump", json={"command": "on"}).get_json()
        self.assertTrue(r["ok"])
        self.assertEqual(c.get("/api/command").status_code, 401)
        cmd = c.get("/api/command", headers=hdr).get_json()
        for key in ("mode", "command", "dry_threshold", "wet_threshold"):       # original contract
            self.assertIn(key, cmd)
        self.assertEqual((cmd["command"], cmd["mode"]), ("on", "manual"))
        self.assertIn("weather_hold", cmd); self.assertIn("force_off", cmd); self.assertIn("max_run_seconds", cmd)
        self.assertIsNone(c.get("/api/command", headers=hdr).get_json()["command"])     # delivered only once
        c.post("/api/pump", json={"command": "on"})
        self.execute("UPDATE pump_commands SET expires_at = NOW() - INTERVAL 5 MINUTE WHERE status='pending'")
        self.assertIsNone(c.get("/api/command", headers=hdr).get_json()["command"], "stale command must expire")
        self.assertEqual(self.query("SELECT status FROM pump_commands ORDER BY id DESC LIMIT 1")[0]["status"], "expired")
        auto = c.post("/api/settings", json={"dry_threshold": 3500, "wet_threshold": 3000, "mode": "auto"})
        w = c.post("/api/pump", json={"command": "on"}).get_json()
        self.assertIn("automatic", w["warning"])

    def test_safety_off_queued_when_pump_runs_too_long(self):
        c, _ = self.new_client()
        hdr = {"X-Device-Key": self.app.config["DEVICE_KEY"]}
        c.post("/api/settings", json={"dry_threshold": 3500, "wet_threshold": 3000, "mode": "auto", "max_run_seconds": 30})
        self.execute("DELETE FROM sensor_readings"); self.execute("DELETE FROM pump_commands")
        self.execute("INSERT INTO sensor_readings(ts, device_id, moisture_raw, moisture_pct, pump_on) VALUES (NOW() - INTERVAL 100 SECOND,'esp32-01',3800,10,1)")
        c.post("/api/sensor", json={"device_id": "esp32-01", "moisture_raw": 3800, "pump_on": True}, headers=hdr)
        cmd = c.get("/api/command", headers=hdr).get_json()
        self.assertTrue(cmd["force_off"])
        c.post("/api/settings", json={"dry_threshold": 3500, "wet_threshold": 3000, "mode": "auto", "max_run_seconds": 300})


if __name__ == "__main__":
    unittest.main()
