"""Weather module: validation, policy (hold-only, never starts the pump), caching, API, ESP32 command integration."""
import time
import unittest
from unittest import mock

from tests.helpers import Base  # sets the test DB env vars first
from services import weather as wx  # noqa: E402
from services import weather_policy as policy  # noqa: E402

NOW = 1_800_000_000


def raw_current(**over):
    d = {"name": "Agra", "sys": {"country": "IN"}, "weather": [{"description": "light rain"}],
         "main": {"temp": 28.5, "humidity": 70}, "rain": {"1h": 0.4}}
    d.update(over)
    return d


def raw_forecast(rain=4.0, pop=0.8, n=8, start=NOW + 3600):
    return {"list": [{"dt": start + i * 10800, "main": {"temp": 27.0}, "pop": pop, "rain": {"3h": rain}} for i in range(n)]}


def good(rain=4.0, pop=0.8, now=NOW):
    return wx.parse(raw_current(), raw_forecast(rain, pop), now)


SETTINGS = {"weather_hold_enabled": True, "rain_hold_mm": 5.0, "rain_hold_prob": 60, "rain_hold_hours": 6, "critical_dry_threshold": 3900}


class ParseTests(unittest.TestCase):
    def test_valid_response_is_normalised(self):
        w = good()
        self.assertTrue(w["ok"])
        self.assertEqual(w["location"], {"name": "Agra", "country": "IN"})
        self.assertEqual(len(w["slots"]), 8)

    def test_malformed_and_implausible_data_rejected(self):
        bad_cases = [
            (raw_current(main={"temp": 999, "humidity": 50}), raw_forecast()),
            (raw_current(main={"temp": 20, "humidity": 140}), raw_forecast()),
            (raw_current(main={"humidity": 50}), raw_forecast()),
            (raw_current(), {"list": []}),
            (raw_current(), {"nope": 1}),
            (raw_current(), raw_forecast(pop=2.5)),
            (raw_current(), raw_forecast(rain=-1)),
            (raw_current(), raw_forecast(start=NOW + 30 * 86400)),
            (raw_current(main={"temp": "hot", "humidity": 50}), raw_forecast()),
            (raw_current(main={"temp": True, "humidity": 50}), raw_forecast()),
            ("garbage", raw_forecast()),
        ]
        for cur, fc in bad_cases:
            with self.assertRaises(wx.WeatherError, msg=str(cur)[:60]):
                wx.parse(cur, fc, NOW)

    def test_summarise_and_daily(self):
        w = good(rain=3.0, pop=0.5)
        s = wx.summarise(w, 6, NOW)
        self.assertEqual((s["slots"], s["rain_mm"], s["max_pop"]), (2, 6.0, 50))
        self.assertGreaterEqual(len(wx.daily(w)), 1)


class PolicyTests(unittest.TestCase):
    def test_hold_when_rain_expected_and_soil_dry_but_not_critical(self):
        d = policy.evaluate(good(4.0, 0.8), SETTINGS, 3600, True, NOW)
        self.assertTrue(d["hold"]); self.assertEqual(d["state"], "hold")

    def test_no_hold_cases(self):
        w = good(4.0, 0.8)
        cases = {
            "disabled": (w, dict(SETTINGS, weather_hold_enabled=False), 3600, True),
            "critically dry soil": (w, SETTINGS, 3950, True),
            "sensor offline": (w, SETTINGS, 3600, False),
            "no reading": (w, SETTINGS, None, True),
            "light rain": (good(0.5, 0.9), SETTINGS, 3600, True),
            "low probability": (good(4.0, 0.2), SETTINGS, 3600, True),
            "no forecast": (None, SETTINGS, 3600, True),
            "failed forecast": ({"ok": False}, SETTINGS, 3600, True),
        }
        for name, (w_, s_, raw, online) in cases.items():
            d = policy.evaluate(w_, s_, raw, online, NOW)
            self.assertFalse(d["hold"], name)

    def test_stale_forecast_ignored(self):
        d = policy.evaluate(good(), SETTINGS, 3600, True, NOW + 4 * 3600)
        self.assertFalse(d["hold"]); self.assertEqual(d["state"], "unavailable")

    def test_policy_result_can_only_hold(self):
        """The decision object has no way to request a pump start."""
        d = policy.evaluate(good(), SETTINGS, 3950, True, NOW)
        self.assertEqual(set(d), {"hold", "state", "reason", "rain_mm", "max_pop"})


class FetchTests(unittest.TestCase):
    def setUp(self):
        wx.clear_cache()

    def test_unconfigured_and_no_location(self):
        self.assertFalse(wx.fetch("Agra,IN", "")["configured"])
        r = wx.fetch("", "key")
        self.assertFalse(r["ok"]); self.assertTrue(r["configured"])

    def _resp(self, status, body):
        m = mock.Mock(status_code=status)
        m.json.return_value = body
        m.raise_for_status.side_effect = None if status < 400 else __import__("requests").HTTPError("bad")
        return m

    def test_success_cache_and_failures(self):
        t = time.time()
        fc = raw_forecast(start=int(t) + 3600)
        with mock.patch("services.weather.requests.get", side_effect=[self._resp(200, raw_current()), self._resp(200, fc)]) as g:
            r = wx.fetch("Agra,IN", "k")
            self.assertTrue(r["ok"]); self.assertEqual(g.call_count, 2)
            self.assertTrue(wx.fetch("Agra,IN", "k")["ok"]); self.assertEqual(g.call_count, 2, "second call served from cache")
        self.assertIsNotNone(wx.cached("agra,in"))
        wx.clear_cache()
        with mock.patch("services.weather.requests.get", return_value=self._resp(401, {})):
            self.assertIn("rejected", wx.fetch("Agra,IN", "bad")["error"])
        with mock.patch("services.weather.requests.get", return_value=self._resp(404, {})):
            self.assertIn("not found", wx.fetch("Nowhere", "k")["error"])
        with mock.patch("services.weather.requests.get", side_effect=__import__("requests").ConnectionError("down")):
            r = wx.fetch("Agra,IN", "k")
            self.assertFalse(r["ok"]); self.assertIn("unavailable", r["error"])
        self.assertIsNone(wx.cached("agra,in"), "failures are never cached as good data")


class WeatherIntegrationTests(Base):
    def setUp(self):
        super().setUp()
        wx.clear_cache()
        self.c, _ = self.new_client()
        self.hdr = {"X-Device-Key": self.app.config["DEVICE_KEY"]}

    def tearDown(self):
        wx.clear_cache()

    def settings(self, **kw):
        body = {"dry_threshold": 3500, "wet_threshold": 3000, "mode": "auto", "farm_location": "Agra,IN", "weather_hold_enabled": True}
        body.update(kw)
        self.assertEqual(self.c.post("/api/settings", json=body).status_code, 200)

    def live_reading(self, raw):
        self.execute("DELETE FROM sensor_readings")
        self.c.post("/api/sensor", json={"device_id": "esp32-01", "moisture_raw": raw}, headers=self.hdr)

    def prime_cache(self, rain=4.0, pop=0.8, age=0):
        w = wx.parse(raw_current(), raw_forecast(rain, pop, start=int(time.time()) + 3600), time.time() - age)
        wx._cache["agra,in"] = w

    def test_api_weather_unconfigured(self):
        self.app.config["OPENWEATHER_API_KEY"] = ""
        r = self.c.get("/api/weather").get_json()
        self.assertFalse(r["ok"]); self.assertFalse(r["configured"])
        self.assertEqual(self.app.test_client().get("/api/weather").status_code, 401)

    def test_api_weather_with_mocked_provider(self):
        self.settings()
        self.app.config["OPENWEATHER_API_KEY"] = "test-key"
        try:
            fc = raw_forecast(start=int(time.time()) + 3600)
            m = mock.Mock(status_code=200); m.raise_for_status.return_value = None
            m.json.side_effect = [raw_current(), fc]
            with mock.patch("services.weather.requests.get", return_value=m):
                r = self.c.get("/api/weather?refresh=1").get_json()
            self.assertTrue(r["ok"]); self.assertEqual(r["source"], "OpenWeatherMap")
            self.assertEqual(r["location"]["name"], "Agra")
            self.assertIn("rain_next_6h", r); self.assertIn("decision", r)
        finally:
            self.app.config["OPENWEATHER_API_KEY"] = ""

    def test_command_reports_hold_from_cached_forecast_without_network(self):
        self.settings(); self.live_reading(3600); self.prime_cache()
        with mock.patch("services.weather.requests.get", side_effect=AssertionError("network must not be used")):
            cmd = self.c.get("/api/command", headers=self.hdr).get_json()
        self.assertTrue(cmd["weather_hold"])
        self.assertIsNone(cmd["command"], "weather never creates a pump command")
        self.assertEqual(cmd["mode"], "auto")

    def test_no_hold_when_critically_dry_stale_disabled_or_offline(self):
        self.settings(); self.live_reading(3950); self.prime_cache()
        self.assertFalse(self.c.get("/api/command", headers=self.hdr).get_json()["weather_hold"])
        self.live_reading(3600); self.prime_cache(age=5 * 3600)
        self.assertFalse(self.c.get("/api/command", headers=self.hdr).get_json()["weather_hold"])
        self.prime_cache(); self.settings(weather_hold_enabled=False)
        self.assertFalse(self.c.get("/api/command", headers=self.hdr).get_json()["weather_hold"])
        self.settings(); self.execute("UPDATE sensor_readings SET ts = NOW() - INTERVAL 1 HOUR")
        self.assertFalse(self.c.get("/api/command", headers=self.hdr).get_json()["weather_hold"])

    def test_manual_pump_command_is_not_blocked_by_weather(self):
        self.settings(mode="manual"); self.live_reading(3600); self.prime_cache()
        self.c.post("/api/pump", json={"command": "on"})
        cmd = self.c.get("/api/command", headers=self.hdr).get_json()
        self.assertEqual(cmd["command"], "on", "the farmer's explicit command is never overridden by a forecast")

    def test_no_forecast_means_normal_sensor_control(self):
        self.settings(); self.live_reading(3600)
        cmd = self.c.get("/api/command", headers=self.hdr).get_json()
        self.assertFalse(cmd["weather_hold"])


if __name__ == "__main__":
    unittest.main()
