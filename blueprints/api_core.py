"""
Core JSON APIs. Paths, methods and request/response formats are those of the original project;
new fields are only ADDED. See docs/API.md.
"""
import os
import time
from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import analysis
import auth
import recommender
from auth import device_key_required, login_required
from db import fmt_ts, get_db, now
from models import users as users_model
from services import irrigation as irr
from services import soil_ocr
from services import weather as wx
from services import weather_policy as policy

bp = Blueprint("api", __name__)


# ------------------------------------------------------------------ auth
@bp.post("/api/register")
def api_register():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    identifier = str(data.get("identifier", "")).strip().lower()
    password = str(data.get("password", ""))
    state = str(data.get("state", "")).strip()[:80] or None
    district = str(data.get("district", "")).strip()[:80] or None

    errors = {}
    if len(name) < 2 or len(name) > 60:
        errors["name"] = "Please enter your name (2-60 characters)."
    if not (users_model.EMAIL_RE.match(identifier) or users_model.USERNAME_RE.match(identifier)):
        errors["identifier"] = "Enter a valid email, or a username of 3-30 letters, numbers, . _ -"
    if len(password) < 8:
        errors["password"] = "Password must be at least 8 characters."
    elif password.isdigit() or password.isalpha():
        errors["password"] = "Use a mix of letters and numbers."
    if errors:
        return jsonify(error="Please fix the highlighted fields.", fields=errors), 400

    db = get_db()
    if users_model.get_by_identifier(db, identifier):
        return jsonify(error="That email/username is already registered.", fields={"identifier": "Already registered."}), 409
    uid = users_model.create_user(db, name, identifier, generate_password_hash(password), state, district)
    db.commit()
    session.clear()
    session["user_id"] = uid
    session["user_name"] = name
    return jsonify(ok=True, redirect="/dashboard")


@bp.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("identifier", "")).strip().lower()
    password = str(data.get("password", ""))
    if not identifier or not password:
        return jsonify(error="Enter your email/username and password."), 400
    if auth.throttled(identifier):
        return jsonify(error="Too many failed attempts. Try again in a few minutes."), 429
    user = users_model.get_by_identifier(get_db(), identifier)
    if not user or not user["is_active"] or not check_password_hash(user["password_hash"], password):
        auth.record_failure(identifier)
        return jsonify(error="Incorrect email/username or password."), 401
    auth.clear_failures(identifier)
    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    nxt = data.get("next") or ""
    dest = nxt if nxt.startswith("/") and not nxt.startswith("//") else "/dashboard"
    return jsonify(ok=True, redirect=dest)


# ------------------------------------------------------------------ ESP32 / sensor
@bp.post("/api/sensor")
@device_key_required
def api_sensor_post():
    """ESP32 posts {"device_id": "esp32-01", "moisture_raw": 3120, "pump_on": false} (+ optional temperature, humidity)."""
    data = request.get_json(silent=True) or {}
    try:
        raw = int(data["moisture_raw"])
    except (KeyError, TypeError, ValueError):
        return jsonify(error="moisture_raw (integer 0-4095) is required."), 400
    if not 0 <= raw <= current_app.config["ADC_MAX"]:
        return jsonify(error="moisture_raw must be between 0 and 4095."), 400
    db = get_db()
    pct = irr.record_reading(db, data, str(data.get("device_id", "esp32"))[:40])
    db.commit()
    return jsonify(ok=True, moisture_pct=pct)


def _weather_decision(db, settings, cache_only=True):
    """Decision from the CACHED forecast (never blocks on the network when cache_only)."""
    w = wx.cached(settings["farm_location"])
    last = db.one("SELECT moisture_raw, ts FROM sensor_readings ORDER BY id DESC LIMIT 1")
    online = bool(last) and (datetime.now() - last["ts"]).total_seconds() <= current_app.config["LIVE_WINDOW_SECONDS"]
    return policy.evaluate(w, settings, last["moisture_raw"] if last else None, online), w


@bp.get("/api/command")
@device_key_required
def api_command_get():
    """
    ESP32 polls this. Original fields are unchanged (mode, command, dry_threshold, wet_threshold).
    Added flat fields (old firmware ignores them): weather_hold, force_off, max_run_seconds.
    """
    db = get_db()
    settings = irr.get_settings(db)
    command, force_off = irr.take_pending_command(db)
    decision, _ = _weather_decision(db, settings)
    if decision["hold"] != settings["weather_hold_active"]:
        irr.put_setting(db, "weather_hold_active", "1" if decision["hold"] else "0")
        irr.log_event(db, "system", ("Weather hold started: " if decision["hold"] else "Weather hold ended: ") + decision["reason"])
    db.commit()
    return jsonify(mode=settings["mode"], command=command,
                   dry_threshold=settings["dry_threshold"], wet_threshold=settings["wet_threshold"],
                   weather_hold=bool(decision["hold"]), force_off=bool(force_off),
                   max_run_seconds=settings["max_run_seconds"])


# ------------------------------------------------------------------ dashboard & history
@bp.get("/api/dashboard")
@login_required
def api_dashboard():
    return jsonify(irr.dashboard_payload(get_db()))


@bp.get("/api/readings")
@login_required
def api_readings():
    db = get_db()
    limit = max(1, min(int(request.args.get("limit", 10) or 10), 100))
    dry = irr.get_settings(db)["dry_threshold"]
    rows = db.all("SELECT ts, device_id, moisture_raw, moisture_pct, pump_on, is_simulated FROM sensor_readings ORDER BY id DESC LIMIT %s", (limit,))
    return jsonify(readings=[{
        "ts": fmt_ts(r["ts"]), "device_id": r["device_id"], "moisture_raw": r["moisture_raw"],
        "moisture_pct": float(r["moisture_pct"]), "pump_on": r["pump_on"],
        "status": "Low" if r["moisture_raw"] > dry else "Normal",
        "source": "simulated" if r["is_simulated"] else "live"} for r in rows])


@bp.get("/api/history")
@login_required
def api_history():
    """Moisture history for the chart range selector. Real stored readings only (empty list if none)."""
    hours = max(1, min(int(request.args.get("hours", 24) or 24), 24 * 30))
    since = datetime.now() - timedelta(hours=hours)
    rows = get_db().all("SELECT ts, moisture_pct, pump_on, is_simulated FROM sensor_readings WHERE ts >= %s ORDER BY ts", (since,))
    step = max(1, len(rows) // 240)
    rows = rows[::step]
    fmt = "%H:%M" if hours <= 24 else "%d %b %H:%M"
    return jsonify(hours=hours, simulated=any(r["is_simulated"] for r in rows),
                   points=[{"t": r["ts"].strftime(fmt), "v": float(r["moisture_pct"]), "pump": bool(r["pump_on"])} for r in rows])


# ------------------------------------------------------------------ settings & pump
def _settings_json(db):
    s = irr.get_settings(db)
    return {k: s[k] for k in ("dry_threshold", "wet_threshold", "raw_dry", "raw_wet", "mode", "max_run_seconds",
                              "critical_dry_threshold", "weather_hold_enabled", "rain_hold_mm", "rain_hold_prob",
                              "rain_hold_hours", "farm_location")}


@bp.route("/api/settings", methods=["GET", "POST"])
@login_required
def api_settings():
    db = get_db()
    if request.method == "GET":
        return jsonify(_settings_json(db))
    data = request.get_json(silent=True) or {}
    cur = irr.get_settings(db)
    adc = current_app.config["ADC_MAX"]
    try:
        dry, wet = int(data["dry_threshold"]), int(data["wet_threshold"])
    except (KeyError, TypeError, ValueError):
        return jsonify(error="Both thresholds must be whole numbers."), 400
    if not (0 <= wet < dry <= adc):
        return jsonify(error="Thresholds must satisfy 0 <= wet < dry <= 4095."), 400
    mode = data.get("mode", cur["mode"])
    if mode not in ("auto", "manual"):
        return jsonify(error="Mode must be 'auto' or 'manual'."), 400
    updates = {"dry_threshold": dry, "wet_threshold": wet, "mode": mode}
    try:
        if "critical_dry_threshold" in data:
            c = int(data["critical_dry_threshold"])
            if not (dry <= c <= adc):
                return jsonify(error="Critical dry threshold must be between the dry threshold and 4095."), 400
            updates["critical_dry_threshold"] = c
        if "max_run_seconds" in data:
            m = int(data["max_run_seconds"])
            if not 10 <= m <= 3600:
                return jsonify(error="Maximum pump run time must be 10-3600 seconds."), 400
            updates["max_run_seconds"] = m
        if "rain_hold_mm" in data:
            v = float(data["rain_hold_mm"])
            if not 0.5 <= v <= 100:
                return jsonify(error="Rain threshold must be 0.5-100 mm."), 400
            updates["rain_hold_mm"] = v
        if "rain_hold_prob" in data:
            v = int(data["rain_hold_prob"])
            if not 10 <= v <= 100:
                return jsonify(error="Rain probability must be 10-100 %."), 400
            updates["rain_hold_prob"] = v
        if "rain_hold_hours" in data:
            v = int(data["rain_hold_hours"])
            if not 3 <= v <= 24:
                return jsonify(error="Rain window must be 3-24 hours."), 400
            updates["rain_hold_hours"] = v
    except (TypeError, ValueError):
        return jsonify(error="Numeric settings must be numbers."), 400
    if "weather_hold_enabled" in data:
        updates["weather_hold_enabled"] = "1" if data["weather_hold_enabled"] in (True, 1, "1", "true") else "0"
    if "farm_location" in data:
        loc = str(data["farm_location"]).strip()[:80]
        if loc and not all(ch.isalnum() or ch in " ,.-'" for ch in loc):
            return jsonify(error="Location may contain letters, numbers, spaces, comma and hyphen only."), 400
        updates["farm_location"] = loc
    for k, v in updates.items():
        irr.put_setting(db, k, v)
    db.commit()
    return jsonify(ok=True, settings=_settings_json(db))


@bp.post("/api/pump")
@login_required
def api_pump():
    """Queue a manual pump command. It is delivered when the ESP32 polls /api/command and expires after command_ttl_seconds."""
    data = request.get_json(silent=True) or {}
    cmd = data.get("command")
    if cmd not in ("on", "off"):
        return jsonify(error="command must be 'on' or 'off'."), 400
    db = get_db()
    settings = irr.get_settings(db)
    status, _ = irr.build_status(db)
    online = bool(status and status["online"])
    irr.queue_command(db, cmd, "manual", auth.current_user()["id"], settings)
    irr.log_event(db, "pump", f"Manual command queued: pump {cmd.upper()} (waiting for device to poll)")
    db.commit()
    warnings = []
    if settings["mode"] != "manual":
        warnings.append("Mode is automatic: the device ignores manual commands until Manual control is switched on.")
    if not online:
        warnings.append("The device is not online right now.")
    return jsonify(ok=True, device_online=online, warning=" ".join(warnings) or None, expires_in_seconds=settings["command_ttl_seconds"],
                   message=f"Command '{cmd}' queued. It only takes effect when the ESP32 polls for commands "
                           f"and expires after {settings['command_ttl_seconds']} seconds.")


# ------------------------------------------------------------------ weather
@bp.get("/api/weather")
@login_required
def api_weather():
    db = get_db()
    settings = irr.get_settings(db)
    key = current_app.config["OPENWEATHER_API_KEY"]
    w = wx.fetch(settings["farm_location"], key, ttl=current_app.config["WEATHER_CACHE_SECONDS"], force=request.args.get("refresh") == "1")
    decision, _ = _weather_decision(db, settings)
    if not w.get("ok"):
        return jsonify(ok=False, configured=w.get("configured", False), error=w.get("error"), decision=decision,
                       source="OpenWeatherMap", location_setting=settings["farm_location"])
    return jsonify(ok=True, configured=True, source="OpenWeatherMap", fetched_at=fmt_ts(datetime.fromtimestamp(w["fetched_at"])),
                   location=w["location"], current=w["current"],
                   rain_next_6h=wx.summarise(w, 6), rain_next_24h=wx.summarise(w, 24), daily=wx.daily(w), decision=decision)


# ------------------------------------------------------------------ crop recommendation / soil analysis
@bp.post("/api/recommend")
@login_required
def api_recommend():
    clean, errors = recommender.validate(request.get_json(silent=True) or {})
    if errors:
        return jsonify(error="Please correct the highlighted values.", fields=errors), 400
    result = recommender.recommend(clean)
    db = get_db()
    db.execute("INSERT INTO crop_recommendations(user_id, ts, n_value, p_value, k_value, ph, temperature, humidity, rainfall, top_crop, score, engine) "
               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
               (auth.current_user()["id"], now(), clean["N"], clean["P"], clean["K"], clean["ph"], clean["temperature"],
                clean["humidity"], clean["rainfall"], result["crop"], result["score"], result.get("engine", "rules")))
    db.commit()
    return jsonify(result)


@bp.get("/api/model-info")
@login_required
def api_model_info():
    from services import crop_model
    m = crop_model.metrics()
    return jsonify(engine="ml" if crop_model.available() else "rules",
                   algorithm=m.get("algorithm"), rows=m.get("rows"), crops=len(m.get("classes", [])),
                   holdout_accuracy=m.get("holdout_accuracy"), cv_accuracy=m.get("cv_accuracy_mean"),
                   training_ranges=m.get("training_ranges"))


@bp.post("/api/analyze")
@login_required
def api_analyze():
    body = request.get_json(silent=True) or {}
    clean, errors = recommender.validate(body)
    if errors:
        return jsonify(error="Please correct the highlighted values.", fields=errors), 400
    result = analysis.analyze(clean)
    db, uid = get_db(), auth.current_user()["id"]
    source = "upload" if body.get("source") == "upload" else "manual"
    cur = db.execute(
        "INSERT INTO soil_reports(user_id, created_at, source, source_file, n_value, p_value, k_value, ph, temperature, humidity, rainfall) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (uid, now(), source, str(body.get("source_file", ""))[:255] or None, clean["N"], clean["P"], clean["K"],
         clean["ph"], clean["temperature"], clean["humidity"], clean["rainfall"]))
    db.execute("INSERT INTO soil_analyses(report_id, user_id, created_at, top_crop, summary, level) VALUES (%s,%s,%s,%s,%s,%s)",
               (cur.lastrowid, uid, now(), result["recommendation"]["crop"], result["summary"][:500], result["summary_level"]))
    db.commit()
    return jsonify(result)


ALLOWED_UPLOADS = {".pdf": b"%PDF", ".png": b"\x89PNG", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
MAX_UPLOAD = 5 * 1024 * 1024


@bp.post("/api/upload-report")
@login_required
def api_upload_report():
    """
    Validates the file (type, size, signature), then tries to read N, P, K and pH from it
    (PDF text layer or Tesseract OCR). Values are SUGGESTIONS only: nothing is analysed until the
    farmer confirms them in the form. The file itself is not stored.
    """
    f = request.files.get("report")
    if f is None or not f.filename:
        return jsonify(error="Choose a PDF or image file first."), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_UPLOADS:
        return jsonify(error="Unsupported file type. Upload a PDF, PNG or JPG."), 400
    data = f.stream.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        return jsonify(error="File is larger than 5 MB."), 400
    if not data.startswith(ALLOWED_UPLOADS[ext]):
        return jsonify(error="The file content does not match its extension."), 400

    started = time.time()
    res = soil_ocr.extract(data, ext)
    values = {k: v["value"] for k, v in res["values"].items()}
    found = [k for k in values]
    if res["status"] == "ok":
        msg = ("Values were read from your file. They may be wrong: check every number and its unit, fill in the "
               "remaining fields, then press Analyze.")
    elif res["status"] == "no_values":
        msg = "The file was read, but no nitrogen, phosphorus, potassium or pH values were recognised. Please type them in manually."
    elif res["status"] == "ocr_unavailable":
        msg = "Automatic reading is not available on this server (" + " ".join(res["warnings"]) + ") Please type the values in manually."
    else:
        msg = "The file could not be read. Please type the values in manually."
    return jsonify(ok=True, filename=os.path.basename(f.filename), size=len(data), extracted=bool(values),
                   needs_review=True, values=values, found=found,
                   missing=[k for k in ("N", "P", "K", "ph") if k not in values],
                   ocr={"status": res["status"], "engine": res["engine"], "warnings": res["warnings"],
                        "seconds": round(time.time() - started, 1)},
                   evidence={k: v["line"] for k, v in res["values"].items()}, message=msg)
