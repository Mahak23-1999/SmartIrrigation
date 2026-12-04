"""
OpenWeatherMap client (current weather + 5-day / 3-hour forecast, free tier).

* Needs OPENWEATHER_API_KEY. Without it every call returns {"ok": False, "configured": False}.
* Every response is validated; malformed or implausible data is rejected, never trusted.
* Results are cached in memory. The ESP32 command endpoint reads ONLY the cache (never the network),
  so a slow weather service can never delay the device.
"""
import threading
import time
from datetime import datetime, timezone

import requests

API = "https://api.openweathermap.org/data/2.5"
_cache = {}
_lock = threading.Lock()


class WeatherError(Exception):
    pass


def _num(v, lo, hi, name):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not (lo <= v <= hi):
        raise WeatherError(f"implausible value for {name}: {v!r}")
    return float(v)


def parse(current, forecast, now_ts=None):
    """Validate raw API JSON and normalise it. Raises WeatherError on anything unexpected."""
    now_ts = now_ts or time.time()
    try:
        main = current["main"]
        cur = {
            "temp_c": _num(main["temp"], -60, 60, "temperature"),
            "humidity": _num(main["humidity"], 0, 100, "humidity"),
            "description": str((current.get("weather") or [{}])[0].get("description", "")),
            "rain_1h_mm": _num((current.get("rain") or {}).get("1h", 0), 0, 500, "rain_1h"),
        }
        city = {"name": str(current.get("name", "")), "country": str((current.get("sys") or {}).get("country", ""))}
        items = forecast["list"]
        if not isinstance(items, list) or len(items) < 4:
            raise WeatherError("forecast list missing or too short")
        slots = []
        for it in items:
            dt = it["dt"]
            if not isinstance(dt, int) or abs(dt - now_ts) > 8 * 86400:
                raise WeatherError("forecast timestamp out of range")
            slots.append({
                "dt": dt,
                "temp_c": _num(it["main"]["temp"], -60, 60, "forecast temperature"),
                "pop": _num(it.get("pop", 0), 0, 1, "pop"),
                "rain_mm": _num((it.get("rain") or {}).get("3h", 0), 0, 300, "forecast rain"),
            })
    except (KeyError, TypeError, IndexError) as exc:
        raise WeatherError(f"unexpected response shape: {exc}") from exc
    slots.sort(key=lambda s: s["dt"])
    return {"ok": True, "configured": True, "fetched_at": now_ts, "location": city, "current": cur, "slots": slots}


def summarise(w, hours, now_ts=None):
    """Rain expected within the next `hours` (3-hour slots that start inside the window)."""
    now_ts = now_ts or time.time()
    win = [s for s in w["slots"] if now_ts - 3 * 3600 < s["dt"] <= now_ts + hours * 3600]
    return {
        "hours": hours, "slots": len(win),
        "rain_mm": round(sum(s["rain_mm"] for s in win), 1),
        "max_pop": round(max((s["pop"] for s in win), default=0) * 100),
    }


def daily(w, days=5):
    out = {}
    for s in w["slots"]:
        d = datetime.fromtimestamp(s["dt"], tz=timezone.utc).astimezone().strftime("%Y-%m-%d")
        e = out.setdefault(d, {"date": d, "min": s["temp_c"], "max": s["temp_c"], "rain_mm": 0.0, "max_pop": 0})
        e["min"] = min(e["min"], s["temp_c"])
        e["max"] = max(e["max"], s["temp_c"])
        e["rain_mm"] = round(e["rain_mm"] + s["rain_mm"], 1)
        e["max_pop"] = max(e["max_pop"], round(s["pop"] * 100))
    return list(out.values())[:days]


def fetch(location, api_key, ttl=600, force=False):
    """Fetch (or return cached) validated weather for 'City,CC'. Never raises."""
    if not api_key:
        return {"ok": False, "configured": False, "error": "Weather is not configured (set OPENWEATHER_API_KEY)."}
    if not location:
        return {"ok": False, "configured": True, "error": "No farm location set. Enter a place such as Agra,IN."}
    key = location.strip().lower()
    with _lock:
        hit = _cache.get(key)
    if hit and not force and time.time() - hit["fetched_at"] < ttl:
        return hit
    try:
        params = {"q": location, "appid": api_key, "units": "metric"}
        rc = requests.get(f"{API}/weather", params=params, timeout=6)
        rf = requests.get(f"{API}/forecast", params=params, timeout=6)
        if rc.status_code == 401:
            raise WeatherError("the OpenWeatherMap API key was rejected")
        if rc.status_code == 404:
            raise WeatherError(f"location '{location}' was not found")
        rc.raise_for_status()
        rf.raise_for_status()
        result = parse(rc.json(), rf.json())
    except (requests.RequestException, ValueError, WeatherError) as exc:
        return {"ok": False, "configured": True, "error": f"Weather unavailable: {exc}"}
    with _lock:
        _cache[key] = result
    return result


def cached(location):
    """Cache-only read (no network). Used by the ESP32 command endpoint."""
    with _lock:
        return _cache.get((location or "").strip().lower())


def clear_cache():
    with _lock:
        _cache.clear()
