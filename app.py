"""
Smart Irrigation & Crop Management - Flask application (MySQL).

Run:   python app.py        (development server; see README for production notes)
Tests: python -m unittest discover -s tests -v

Module map
  config.py            environment-driven settings          db.py          MySQL access (PyMySQL)
  auth.py              sessions, decorators, CSRF origin    sql/schema.sql database schema
  blueprints/          routes: web (pages), api_core (auth, ESP32, irrigation, crop, soil),
                       community (feed, posts, answers, votes, leaderboard), profile, assistant
  models/              SQL operations: users, community, reputation, notifications
  services/            irrigation, weather(+policy), crop_model, soil_ocr, uploads, ai_assistant
  recommender.py / analysis.py   crop recommendation and soil analysis (unchanged public API)
"""
import threading
import time

from flask import Flask, jsonify, render_template, request

import auth
import db as dbmod
from config import INSTANCE_DIR, Config
from db import close_db, get_db, init_db  # noqa: F401  (re-exported for scripts and tests)

DEVICE_KEY = Config.DEVICE_KEY            # kept for compatibility with the original project


def create_app(overrides=None):
    app = Flask(__name__, instance_path=str(INSTANCE_DIR))
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    app.config["UPLOAD_DIR"].mkdir(parents=True, exist_ok=True)

    app.teardown_appcontext(close_db)

    from blueprints.web import bp as web_bp
    from blueprints.api_core import bp as api_bp
    from blueprints.community import bp as community_bp
    from blueprints.profile import bp as profile_bp
    from blueprints.assistant import bp as assistant_bp
    for b in (web_bp, api_bp, community_bp, profile_bp, assistant_bp):
        app.register_blueprint(b)

    @app.before_request
    def guards():
        if not auth.same_origin_ok():
            return jsonify(error="Cross-site request blocked."), 403
        if request.is_json and (request.content_length or 0) > app.config["MAX_JSON_BYTES"]:
            return jsonify(error="Request too large."), 413

    from models.reputation import LEVELS as _LEVELS
    from models.users import short_location as _short
    app.jinja_env.globals.update(LEVELS=_LEVELS, short_location=_short)

    @app.context_processor
    def inject_globals():
        from models import notifications as notif
        from models.reputation import LEVELS
        from models.users import short_location
        user = auth.current_user()
        unread = notif.unread_count(get_db(), user["id"]) if user else 0
        return {"current_user": user, "unread_count": unread, "LEVELS": LEVELS, "short_location": short_location,
                "photo": photo_url, "photo_credit": photo_credit}

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.errorhandler(413)
    def too_large(_e):
        return jsonify(error="Upload too large. Images must be 5 MB each, at most 4 per post."), 413

    @app.errorhandler(404)
    def not_found(_e):
        if request.path.startswith("/api/"):
            return jsonify(error="Not found."), 404
        return render_template("404.html", page=""), 404

    @app.errorhandler(500)
    def server_error(_e):
        if request.path.startswith("/api/"):
            return jsonify(error="Server error. Check the terminal running app.py."), 500
        return render_template("404.html", page="", error=True), 500

    if not app.config.get("TESTING"):
        init_db(app)
        _start_weather_refresher(app)
    return app


# ----------------------------------------------------------------- photos (unchanged approach)
PHOTOS = {
    "hero":       {"id": "photo-1709483850003-cf75eaae6503", "credit": "Sunrise at a rice field - Ridha Ahmad Firdaus / Unsplash"},
    "login":      {"id": "photo-1767457108672-79c6dd48a165", "credit": "Young seedling in dark soil - Unsplash"},
    "report":     {"id": "photo-1727620338160-489b7c3dc4c7", "credit": "Handful of soil - Big Dodzy / Unsplash"},
    "about":      {"id": "photo-1542601906990-b4d3fb778b09", "credit": "Hands holding a seedling - Unsplash"},
    "crop_wheat":   {"id": "photo-1609130825188-a66b4aef2278", "credit": "Wheat field - Beth Macdonald / Unsplash"},
    "crop_rice":    {"id": "photo-1730697897511-bafe1f939e6b", "credit": "Rice terrace - Eyestetix Studio / Unsplash"},
    "crop_maize":   {"id": "photo-1689291960891-fbcfe4f96aa4", "credit": "Corn field - Jacob Padilla / Unsplash"},
    "crop_cotton":  {"id": "photo-1633527992904-53f86f81a23a", "credit": "Cotton plant - Unsplash"},
    "crop_soybean": {"id": "photo-1663263687797-c0d079b662b7", "credit": "Illustrative crop field - Rondell Chaz Mabunga / Unsplash"},
    "crop_chickpea": {"id": "photo-1457530378978-8bac673b8062", "credit": "Illustrative green plants on soil - Unsplash"},
}


def photo_url(name, w=1600):
    """A local file static/img/<name>.jpg|png|webp wins; otherwise the Unsplash photo from PHOTOS (hot-linked).
    Every place using a photo also layers an original SVG landscape behind it, so pages look right offline."""
    from flask import url_for
    from config import BASE_DIR
    for ext in ("jpg", "jpeg", "png", "webp"):
        if (BASE_DIR / "static" / "img" / f"{name}.{ext}").exists():
            return url_for("static", filename=f"img/{name}.{ext}")
    p = PHOTOS.get(name)
    return f"https://images.unsplash.com/{p['id']}?auto=format&fit=crop&q=70&w={w}" if p else ""


def photo_credit(name):
    p = PHOTOS.get(name)
    return p["credit"] if p else ""


def crop_photos():
    return {k: {"url": photo_url(k, 900), "credit": photo_credit(k)} for k in PHOTOS if k.startswith("crop_")}


def _start_weather_refresher(app):
    """Keeps the in-memory forecast fresh so /api/command can use it without touching the network."""
    def loop():
        from services import weather as wx
        from services.irrigation import get_settings
        while True:
            try:
                key = app.config["OPENWEATHER_API_KEY"]
                if key:
                    conn = dbmod.connect_with(app)
                    try:
                        loc = get_settings(conn)["farm_location"]
                    finally:
                        conn.close()
                    wx.fetch(loc, key, ttl=app.config["WEATHER_CACHE_SECONDS"])
            except Exception:  # noqa: BLE001 - background thread must never die
                pass
            time.sleep(app.config["WEATHER_CACHE_SECONDS"])
    threading.Thread(target=loop, daemon=True, name="weather-refresher").start()


app = None
if __name__ == "__main__":
    app = create_app()
    # Local development only. Under gunicorn (Procfile) the key is never printed; set DEVICE_KEY instead.
    print("\n  Device API key for the ESP32 (X-Device-Key header):", app.config["DEVICE_KEY"])
    print("  Open http://127.0.0.1:5000\n")
    app.run(host="0.0.0.0", port=5000, debug=False)
