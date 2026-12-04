# Smart Irrigation and Crop Management, with the Farmers' Community

A Flask and MySQL web application for small farms. It reads a soil moisture sensor on an ESP32, switches an irrigation pump automatically or by hand, recommends crops, analyses soil reports, shows local weather, and lets farmers help each other in a community where reputation is earned by solving problems, not by posting.

This is an upgrade of the original project. The backend layout, the ESP32 communication (`/api/sensor`, `/api/command` with the same fields), the pump logic, register and login, crop recommendation, soil report analysis and every original page are kept.

**Honest status, read this first**

* Nothing here has been run on real ESP32, sensor, relay or pump hardware. The firmware is written for the original pin layout and its JSON parsing was checked on a PC against the server's real response, nothing more. Test it in stages (see section 6).
* The automated tests (64) ran on MariaDB 10.11 on Linux, which is MySQL-compatible. They were not run on Oracle MySQL 8 or on Windows.
* Weather was tested with mocked OpenWeatherMap responses, not with a live key. The optional AI provider code was not tested against the live service.
* The crop model scores 99.5 percent on its held-out data, but that public dataset is almost perfectly separable. Treat that as a technical figure, not as a promise about real fields.
* The home page and some pages use photographs from Unsplash by their original IDs. They could not be checked from the build environment. If one fails to load, an illustration is shown instead.

---

## 1. Install on Windows

You need Python 3.10 or newer (tick "Add python.exe to PATH" in the installer) and MySQL 8 (MySQL Installer, "Server only" is enough).

1. **Unzip** the project, for example to `C:\smart_irrigation`. Open Command Prompt there.
2. **Create the database.** Open `sql\create_database.sql` in Notepad and change `CHANGE_ME_STRONG_PASSWORD` to a password of your own. Then run:
   ```
   "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p < sql\create_database.sql
   ```
3. **Virtual environment and packages**
   ```
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
4. **Settings.** Copy `.env.example` to `.env` and set `MYSQL_PASSWORD` to the password from step 2. Everything else is optional.
5. **Create the tables** (safe to repeat; the app also does this on start):
   ```
   python tools\setup_db.py
   ```
6. **Start the app**
   ```
   python app.py
   ```
   It prints the **device key** and the address. Open http://127.0.0.1:5000 , register, and you are in.

For everyday use, a production server is better than the built-in one: `pip install waitress` then `waitress-serve --listen=0.0.0.0:5000 --call app:create_app`.

Make someone a moderator (needed to review reported posts): `python tools\make_admin.py their@email --role moderator`.

### Coming from the old SQLite version
```
python tools\migrate_sqlite_to_mysql.py path\to\irrigation.db          (dry run, counts only)
python tools\migrate_sqlite_to_mysql.py path\to\irrigation.db --apply
```
Users keep their passwords, readings and events are copied, simulated readings are flagged, and old undelivered pump commands are marked expired so they can never fire. The old per-analysis summaries are not copied (the new tables store the full soil report); the script tells you how many were left out.

## 2. Try it without hardware

```
python tools\simulate_esp32.py
```
It sends SIMULATED readings and follows the server's commands (manual, weather hold, safety off). The dashboard labels this data "simulated" everywhere. It proves nothing about the real device.

If no device has ever reported, the dashboard says so and shows an obviously labelled demo state. It never shows invented numbers as real.

## 3. Connect the ESP32

1. Install the Arduino IDE and the ESP32 board package (no extra libraries needed).
2. Open `firmware\esp32_irrigation\esp32_irrigation.ino` and edit the block marked EDIT THESE:
   * `WIFI_SSID`, `WIFI_PASSWORD`
   * `SERVER_BASE`: `http://<your PC's IP>:5000`. Find the IP with `ipconfig` (IPv4 address). The PC and the ESP32 must be on the same Wi-Fi.
   * `DEVICE_KEY`: the key printed when the app starts (also in `instance\device_key.txt`).
   * `RELAY_ACTIVE_LOW`: check your relay module.
3. Allow the port through Windows Firewall (Private network): `netsh advfirewall firewall add rule name="Smart Irrigation" dir=in action=allow protocol=TCP localport=5000`
4. Upload. The Serial Monitor (115200) should show `POST /api/sensor -> 200`.

Wiring (unchanged): soil sensor AO to GPIO 34, relay IN to GPIO 27, pump on its own supply through the relay contacts, common ground. Never power the pump from the ESP32.

## 4. Optional features

| Feature | How to switch on |
|---|---|
| Weather | Get a free key at openweathermap.org, put it in `.env` as `OPENWEATHER_API_KEY`, then on the Irrigation page enter your location (for example `Agra,IN`) and switch on weather hold |
| Soil report OCR | Install Tesseract for Windows (UB Mannheim build), then set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `.env`. PDFs with a text layer work without it |
| Farming assistant | `AI_PROVIDER=anthropic`, `AI_API_KEY=...`. Default `none`: every question is handed to the community |
| Retrain crop model | `pip install pandas` then `python tools\train_crop_model.py` (dataset in `data\`). If the model cannot load with your scikit-learn version, the app falls back to the rule engine and labels it `rules` |

## 5. How the main parts behave

**Irrigation and safety**
* Automatic: dry (raw above the dry threshold) starts the pump, wet stops it. Manual: your ON/OFF command is queued and delivered when the device polls. Commands expire after 120 seconds so an old one cannot fire later.
* The pump is stopped after the run limit (default 5 minutes) both by the firmware and by a server-sent safety OFF.
* **Weather can only hold back an automatic start.** It never starts the pump and never blocks your manual command. No hold happens if the soil is critically dry, the sensor is offline, the forecast is older than 3 hours, it fails validation, or the feature is off. If the device cannot reach the server, it clears the hold and follows the soil sensor.

**Crop recommendation.** A random forest trained on the included dataset. Inputs outside what it was trained on produce a visible warning. A rule-based engine remains as a fallback and is labelled as rules, never as machine learning.

**Soil reports.** Upload a PDF or image, or type values. OCR results are suggestions: they are pre-filled and highlighted for you to check. If nothing could be read, it says so.

**Community and reputation**

| Event | Points |
|---|---|
| Asker accepts your answer | +10 |
| Another farmer marks your answer helpful | +5 |
| Another farmer marks your reply helpful | +2 |
| Posting a question or an answer | 0 |

The "+2 for a meaningful helpful vote on a contribution" was implemented for replies in a discussion; helpful votes on a top-level answer earn the +5. If you meant something else, it is one number in `config.py`.

Protections: no self-votes or self-acceptance, one vote per farmer per item (enforced by a database constraint), contributions under 30 characters earn nothing, at most 3 scoring events of one kind between the same two farmers, a daily cap on vote points, optional minimum account age for voters, and un-voting or un-accepting reverses the points. Levels (Bronze New Contributor, Silver Active Helper, Gold Experienced Helper, Platinum Community Expert) need points, accepted solutions and several different farmers helped, so they cannot be reached by volume alone. The leaderboard (weekly, monthly, all time) shows the Gold position in a distinct plate with a crown.

Deleting a post that other farmers answered hides it instead of erasing it, so their earned reputation stays. Photos are validated, re-encoded and stripped of GPS and EXIF data, stored with random names under the upload folder, and served only to signed-in members.

## 6. Test it

Create a separate test database and user once:
```
mysql -u root -p -e "CREATE DATABASE smart_irrigation_test CHARACTER SET utf8mb4; CREATE USER 'si'@'localhost' IDENTIFIED BY 'si_test_pw'; GRANT ALL ON smart_irrigation_test.* TO 'si'@'localhost';"
python -m unittest discover -s tests -v
```
The tests drop and recreate every table in a database whose name ends in `_test` and refuse to run on any other. Override with `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`. Tesseract tests are skipped if Tesseract is missing.

Suggested hardware order: (1) flash and watch the Serial Monitor with only the sensor, (2) check the relay clicks with **no pump connected**, (3) connect the pump with a short run limit and watch it, (4) only then leave it running.

## 7. Project layout

```
app.py              app factory and entry point        config.py   settings from environment
db.py  auth.py      MySQL access, sessions and guards  recommender.py analysis.py  original logic, kept
blueprints/         web, api_core, community, profile, assistant
models/             users, community, reputation, notifications (all SQL lives here and in services)
services/           irrigation, weather, weather_policy, crop_model, soil_ocr, uploads, ai_assistant
sql/                create_database.sql, schema.sql      tools/   setup_db, migrate, make_admin, simulate, train
firmware/           ESP32 sketch      templates/ static/   interface      tests/   automated tests
docs/API.md         every endpoint
```

## 8. Implemented and pending

**Implemented and tested in software:** MySQL schema with foreign keys and indexes, all queries parameterised, secrets from the environment; every original feature and API; live, simulated and demo data kept apart; pump safety and expiry; weather module with validation and hold-only policy; ML crop recommendation with labelled fallback; soil report OCR with review; the full community (feed with search and filters, posts with photos, edit and delete by owner, answers and replies, helpful votes, accepted solution, reports and moderation, notifications, profiles); reputation, levels and the leaderboard; assistant scaffold with community hand-off; responsive interface without emojis (checked by an automated test); security checks (origin check, login throttling, upload validation, owner-only edits).

**Not done or not verified:**
* Real hardware (ESP32, sensor, relay, pump), a live OpenWeatherMap key, the live AI provider, Oracle MySQL 8 and Windows itself.
* No email verification or password reset (accounts use any email or username, as in the original).
* Login throttling and posting rate limits are kept in memory, so they reset on restart and are per process.
* Photos are not checked for content; moderation is by reports.
* The interface is English only.
* The assistant gives no answers until you configure a provider and test it with your own key.
