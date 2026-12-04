"""
Pretend to be the ESP32 so you can test the website WITHOUT hardware.

    python tools/simulate_esp32.py                # sends a reading every 3 seconds
    python tools/simulate_esp32.py --count 20

The dashboard marks this data as SIMULATED (device_id starts with "sim"), never as a real sensor.
The simulator also asks the server for commands, like the real firmware does, and follows them:
a manual ON/OFF from the website, the weather hold (only blocks an automatic start) and the server's
safety OFF. So you can test the whole control loop from the website without hardware.
It does NOT prove anything about the real ESP32, relay or pump.

Uses only the Python standard library. The device key comes from --key, the DEVICE_KEY environment
variable, or instance/device_key.txt.
"""
import argparse
import json
import math
import os
import time
import urllib.request
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--server", default="http://127.0.0.1:5000")
parser.add_argument("--key", default=None, help="device key (default: read instance/device_key.txt)")
parser.add_argument("--interval", type=float, default=3.0)
parser.add_argument("--count", type=int, default=0, help="0 = run until Ctrl+C")
args = parser.parse_args()

key = args.key or os.environ.get("DEVICE_KEY")
if not key:
    path = Path(__file__).resolve().parent.parent / "instance" / "device_key.txt"
    if not path.exists():
        raise SystemExit("Start the Flask app once first (python app.py) so the device key file exists.")
    key = path.read_text().strip()

pump = False
manual = False
hold = False
dry, wet = 3500, 3000
n = 0


def call(path, body=None):
    req = urllib.request.Request(args.server + path, data=body, headers={"Content-Type": "application/json", "X-Device-Key": key})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, json.loads(r.read() or b"{}")


print("Sending SIMULATED readings. Press Ctrl+C to stop.")
while args.count == 0 or n < args.count:
    # a slow sine wave around the thresholds: raw 2600..3800 (higher = drier)
    raw = int(3200 + 600 * math.sin(n / 6))
    try:
        status, cmd = call("/api/command")
        dry, wet = cmd.get("dry_threshold", dry), cmd.get("wet_threshold", wet)
        manual = cmd.get("mode") == "manual"
        hold = bool(cmd.get("weather_hold"))
        if cmd.get("force_off"):
            pump = False
        elif manual and cmd.get("command") in ("on", "off"):
            pump = cmd["command"] == "on"
    except Exception as e:
        hold = False                      # same fail-safe as the firmware
        print("command poll failed:", e)
    if not manual:
        if raw > dry and not hold:
            pump = True
        elif raw < wet:
            pump = False
    body = json.dumps({"device_id": "sim-esp32", "moisture_raw": raw, "pump_on": pump}).encode()
    try:
        status, _ = call("/api/sensor", body)
        print(n, raw, "pump", "ON" if pump else "OFF", "(manual)" if manual else "(auto)", "(weather hold)" if hold else "", "->", status)
    except Exception as e:
        print("failed:", e)
    n += 1
    time.sleep(args.interval)
