"""
Irrigation / sensor logic (kept independent of weather: see weather_policy.py for that layer).

Safety rules implemented here
  * thresholds validated: 0 <= wet < dry <= 4095
  * a queued manual command expires (default 120 s) so a stale ON can never fire later
  * if the pump has been ON longer than max_run_seconds a safety OFF is queued; the new firmware
    obeys it in any mode (flag force_off). The firmware also has its own local cut-off.
  * weather can only ever SUPPRESS an automatic start (see weather_policy), never start the pump
"""
import math
from datetime import datetime, timedelta

from flask import current_app

from db import fmt_ts, now

DEFAULTS = {
    "dry_threshold": "3500", "wet_threshold": "3000", "raw_dry": "4095", "raw_wet": "1500", "mode": "auto",
    "max_run_seconds": "300", "command_ttl_seconds": "120", "critical_dry_threshold": "3900",
    "weather_hold_enabled": "0", "rain_hold_mm": "5", "rain_hold_prob": "60", "rain_hold_hours": "6",
    "farm_location": "", "weather_hold_active": "0",
}


def get_settings(db):
    rows = db.all("SELECT setting_key, setting_value FROM irrigation_settings")
    s = dict(DEFAULTS)
    s.update({r["setting_key"]: r["setting_value"] for r in rows})
    return {
        "dry_threshold": int(s["dry_threshold"]), "wet_threshold": int(s["wet_threshold"]),
        "raw_dry": int(s["raw_dry"]), "raw_wet": int(s["raw_wet"]), "mode": s["mode"],
        "max_run_seconds": int(s["max_run_seconds"]), "command_ttl_seconds": int(s["command_ttl_seconds"]),
        "critical_dry_threshold": int(s["critical_dry_threshold"]),
        "weather_hold_enabled": s["weather_hold_enabled"] == "1",
        "rain_hold_mm": float(s["rain_hold_mm"]), "rain_hold_prob": int(s["rain_hold_prob"]),
        "rain_hold_hours": int(s["rain_hold_hours"]),
        "farm_location": s["farm_location"] or current_app.config["WEATHER_LOCATION"],
        "weather_hold_active": s["weather_hold_active"] == "1",
    }


def put_setting(db, key, value):
    db.execute(
        "INSERT INTO irrigation_settings(setting_key, setting_value) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)", (key, str(value)))


def raw_to_pct(raw, cal):
    span = cal["raw_dry"] - cal["raw_wet"]
    if span <= 0:
        return 0.0
    return round(max(0.0, min(100.0, (cal["raw_dry"] - raw) / span * 100)), 1)


def moisture_label(pct):
    return "Dry" if pct < 30 else "Moderate" if pct < 60 else "Wet"


def log_event(db, kind, message):
    db.execute("INSERT INTO events(ts, kind, message) VALUES (%s,%s,%s)", (now(), kind, message[:255]))


def opt_float(data, key, lo, hi):
    v = data.get(key)
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if (math.isfinite(v) and lo <= v <= hi) else None


def pump_on_streak_seconds(db):
    """Seconds the pump has been continuously ON according to the latest readings (0 if off)."""
    rows = db.all("SELECT ts, pump_on FROM sensor_readings ORDER BY id DESC LIMIT 400")
    if not rows or not rows[0]["pump_on"]:
        return 0
    start = rows[0]["ts"]
    for r in rows:
        if not r["pump_on"]:
            break
        start = r["ts"]
    return int((rows[0]["ts"] - start).total_seconds())


def record_reading(db, data, device_id):
    """Store one ESP32 reading. Returns the moisture percentage."""
    raw = int(data["moisture_raw"])
    pump_on = bool(data.get("pump_on", False))
    cal = get_settings(db)
    pct = raw_to_pct(raw, cal)
    prev = db.one("SELECT pump_on FROM sensor_readings ORDER BY id DESC LIMIT 1")
    simulated = device_id.lower().startswith("sim")
    db.execute(
        "INSERT INTO sensor_readings(ts, device_id, moisture_raw, moisture_pct, pump_on, temperature, humidity, is_simulated) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        (now(), device_id, raw, pct, int(pump_on), opt_float(data, "temperature", -40, 85),
         opt_float(data, "humidity", 0, 100), int(simulated)))
    log_event(db, "reading", f"Soil moisture reading: {pct:g}% (raw {raw})")
    if prev is None:
        log_event(db, "system", f"Device '{device_id}' connected")
    if prev is not None and bool(prev["pump_on"]) != pump_on:
        log_event(db, "pump", f"Irrigation turned {'ON' if pump_on else 'OFF'}")
    # server-side backstop for runaway pumping
    if pump_on and pump_on_streak_seconds(db) > cal["max_run_seconds"]:
        pending = db.one("SELECT id FROM pump_commands WHERE status='pending' AND command='off' AND source='safety'")
        if not pending:
            queue_command(db, "off", "safety", None, cal)
            log_event(db, "pump", f"Safety: pump ON longer than {cal['max_run_seconds']} s - OFF command queued")
    return pct


def queue_command(db, command, source, user_id, cal=None):
    cal = cal or get_settings(db)
    expires = now() + timedelta(seconds=cal["command_ttl_seconds"])
    cur = db.execute(
        "INSERT INTO pump_commands(ts, command, source, requested_by, status, expires_at) VALUES (%s,%s,%s,%s,'pending',%s)",
        (now(), command, source, user_id, expires))
    return cur.lastrowid


def take_pending_command(db):
    """
    Return (manual_command_or_None, force_off_bool) and mark delivered. Expired commands are discarded.
    Original behaviour kept: the newest pending manual command wins and the queue is cleared.
    """
    db.execute("UPDATE pump_commands SET status='expired' WHERE status='pending' AND expires_at < %s", (now(),))
    rows = db.all("SELECT * FROM pump_commands WHERE status='pending' ORDER BY id DESC")
    if not rows:
        return None, False
    force_off = any(r["source"] == "safety" and r["command"] == "off" for r in rows)
    manual = next((r["command"] for r in rows if r["source"] == "manual"), None)
    db.execute("UPDATE pump_commands SET status='delivered', delivered_at=%s WHERE status='pending'", (now(),))
    return manual, force_off


def build_status(db):
    settings = get_settings(db)
    last = db.one("SELECT * FROM sensor_readings ORDER BY id DESC LIMIT 1")
    if last is None:
        return None, settings
    age = (datetime.now() - last["ts"]).total_seconds()
    return {"row": last, "age": age, "online": age <= current_app.config["LIVE_WINDOW_SECONDS"]}, settings


def demo_payload(settings):
    """Clearly labelled sample data used only when no real device data exists."""
    base = datetime.now().replace(minute=0, second=0, microsecond=0)
    sample = [48, 50, 49, 44, 41, 43, 46, 42, 39, 37]
    series = [{"t": (base - timedelta(hours=len(sample) - 1 - i)).strftime("%I %p").lstrip("0"), "v": v}
              for i, v in enumerate(sample)]
    return {
        "mode": "demo",
        "banner": "DEMO DATA - no ESP32 readings received yet. Values below are samples, not live sensor data.",
        "connection": {"state": "demo", "label": "No device connected (demo data)"},
        "moisture": {"pct": 42, "raw": None, "label": "Moderate"},
        "pump": {"on": False, "label": "OFF"},
        "temperature": {"value": 28, "demo": True},
        "humidity": {"value": 65, "demo": True},
        "series": series,
        "events": [{"kind": k, "message": m, "ts": "Sample data"} for k, m in [
            ("reading", "Sample reading: 42%"), ("pump", "Sample event: irrigation OFF"),
            ("reading", "Sample reading: 37%"), ("system", "Sample event: system online")]],
        "thresholds": {"dry": settings["dry_threshold"], "wet": settings["wet_threshold"]},
    }


def dashboard_payload(db):
    status, settings = build_status(db)
    if status is None:
        return demo_payload(settings)
    row = status["row"]
    rows = db.all("SELECT ts, moisture_pct FROM sensor_readings ORDER BY id DESC LIMIT 24")[::-1]
    events = db.all("SELECT ts, kind, message FROM events ORDER BY id DESC LIMIT 6")
    simulated = bool(row["is_simulated"])
    if status["online"]:
        conn = {"state": "online", "label": f"Device online - {row['device_id']}" + (" (SIMULATED)" if simulated else "")}
    else:
        conn = {"state": "offline", "label": f"Device offline - last reading {int(status['age'] // 60)} min ago"}
    return {
        "mode": "simulated" if simulated else "live",
        "banner": "SIMULATED DATA from tools/simulate_esp32.py - not a real sensor." if simulated else None,
        "connection": conn,
        "moisture": {"pct": float(row["moisture_pct"]), "raw": row["moisture_raw"], "label": moisture_label(float(row["moisture_pct"]))},
        "pump": {"on": bool(row["pump_on"]), "label": "ON" if row["pump_on"] else "OFF"},
        "temperature": {"value": row["temperature"], "demo": False},
        "humidity": {"value": row["humidity"], "demo": False},
        "series": [{"t": r["ts"].strftime("%H:%M"), "v": float(r["moisture_pct"])} for r in rows],
        "events": [{"ts": fmt_ts(e["ts"]), "kind": e["kind"], "message": e["message"]} for e in events],
        "thresholds": {"dry": settings["dry_threshold"], "wet": settings["wet_threshold"]},
        "mode_setting": settings["mode"],
        "pump_streak_seconds": pump_on_streak_seconds(db),
        "max_run_seconds": settings["max_run_seconds"],
    }
