"""
Weather-aware irrigation decision, deliberately separate from the sensor logic.

The ONLY effect weather can have is to HOLD (suppress) an automatic pump start. It can never
turn the pump on, and it never overrides a critically dry soil or a missing/offline sensor.
All of these must be true for a hold:
  - the farmer enabled weather hold
  - the forecast is verified (validated response, fresher than MAX_AGE seconds, enough slots)
  - expected rain in the window >= rain_hold_mm AND max probability >= rain_hold_prob
  - a LIVE sensor reading exists and soil is NOT critically dry (raw <= critical_dry_threshold)
"""
import time

from services import weather as wx

MAX_AGE = 3 * 3600


def evaluate(w, settings, reading_raw=None, reading_online=False, now_ts=None):
    now_ts = now_ts or time.time()
    out = {"hold": False, "state": "disabled", "reason": "Weather hold is switched off.", "rain_mm": None, "max_pop": None}
    if not settings["weather_hold_enabled"]:
        return out
    if not w or not w.get("ok"):
        out.update(state="unavailable", reason="No verified forecast is available, so irrigation follows the soil sensor only.")
        return out
    if now_ts - w["fetched_at"] > MAX_AGE:
        out.update(state="unavailable", reason="The forecast is more than 3 hours old and is ignored.")
        return out
    s = wx.summarise(w, settings["rain_hold_hours"], now_ts)
    out.update(rain_mm=s["rain_mm"], max_pop=s["max_pop"])
    if s["slots"] < 1:
        out.update(state="unavailable", reason="The forecast does not cover the next hours.")
        return out
    if not reading_online or reading_raw is None:
        out.update(state="no_hold", reason="No live soil reading, so weather cannot delay irrigation.")
        return out
    if reading_raw > settings["critical_dry_threshold"]:
        out.update(state="no_hold", reason="Soil is critically dry: irrigation is not delayed for rain.")
        return out
    if s["rain_mm"] >= settings["rain_hold_mm"] and s["max_pop"] >= settings["rain_hold_prob"]:
        out.update(hold=True, state="hold",
                   reason=f"About {s['rain_mm']} mm of rain ({s['max_pop']}% chance) expected within {s['hours']} h: automatic watering is paused.")
        return out
    out.update(state="no_hold", reason=f"Little rain expected ({s['rain_mm']} mm, {s['max_pop']}% chance in {s['hours']} h): normal sensor control.")
    return out
