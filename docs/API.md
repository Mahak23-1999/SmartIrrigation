# API reference

Base URL: `http://<server>:5000`. All bodies are JSON unless stated. Errors are `{"error": "...", "fields": {"name": "message"}}` with a 4xx status.

Three kinds of caller:

| Caller | How it authenticates |
|---|---|
| ESP32 (`/api/sensor`, `/api/command`) | header `X-Device-Key: <key>` (printed when `app.py` starts, stored in `instance/device_key.txt` or `DEVICE_KEY`). Wrong or missing key: 401 |
| Signed-in farmer (everything else under `/api/`) | session cookie from `/api/login`. Not signed in: 401 |
| Moderator or admin | same cookie, but the user row must have `role` of `moderator` or `admin` (`python tools/make_admin.py`). Otherwise 403 |

Browser calls that change data must come from the same site (the `Origin` or `Referer` header is checked), which is the CSRF defence together with `SameSite=Lax` cookies. Scripts such as curl send neither header and are unaffected.

Existing endpoints keep their original request and response formats. Fields marked **new** are additive: older clients can ignore them.

## Accounts

### POST /api/register
`{"name", "identifier", "password", "state"?, "district"?}` (state and district are **new**, optional).
Password: at least 8 characters with letters and numbers. Success: `{"ok": true, "redirect": "/dashboard"}` and the session cookie. 409 if the identifier exists.

### POST /api/login
`{"identifier", "password"}`. Success: `{"ok": true, "redirect": ...}`. After 8 failures in 10 minutes from one address and identifier: 429.

## Device (ESP32)

### POST /api/sensor
`{"device_id": "esp32-01", "moisture_raw": 3120, "pump_on": false, "temperature"?, "humidity"?}`
`moisture_raw` must be an integer from 0 to 4095. A `device_id` starting with `sim` is stored as simulated and shown as SIMULATED everywhere. Success: `{"ok": true, "moisture_pct": 21.4}`.

### GET /api/command
Response (flat JSON on purpose, so the firmware's small parser keeps working):

```json
{"mode": "auto", "command": null, "dry_threshold": 3500, "wet_threshold": 3000,
 "weather_hold": false, "force_off": false, "max_run_seconds": 300}
```

* `command` is `"on"`, `"off"` or `null`. A manual command is delivered once and expires after 120 seconds if the device does not poll.
* **new** `weather_hold`: true only while a verified forecast says rain is coming, the soil is not critically dry and the sensor is live. It can only suppress an automatic start.
* **new** `force_off`: the server asks the pump to stop (it has been on longer than `max_run_seconds`).
* **new** `max_run_seconds`: the run limit. The firmware only accepts a value lower than its own.
* The endpoint reads the cached forecast only and never calls the weather service, so it is never slowed down by it.

## Dashboard and irrigation (signed in)

| Endpoint | Purpose |
|---|---|
| `GET /api/dashboard` | Live state: moisture, pump, device online or offline, `mode` of `live`, `simulated` or `demo`, and a banner when data is not real |
| `GET /api/readings?limit=10` | Latest stored readings, each with `source` of `live` or `simulated` |
| `GET /api/history?hours=24` | **new** Chart points `{t, v, pump}` from stored readings only (empty when none) |
| `GET /api/settings` | Thresholds, mode and the safety and weather settings |
| `POST /api/settings` | Any of `dry_threshold`, `wet_threshold` (dry must be higher), `mode` (`auto` or `manual`), `raw_dry`, `raw_wet`, and **new** optional `max_run_seconds`, `critical_dry_threshold`, `weather_hold_enabled`, `rain_hold_mm`, `rain_hold_prob`, `rain_hold_hours`, `farm_location` (letters, digits, comma, space, dot, hyphen). Omitted keys are left unchanged |
| `POST /api/pump` | `{"command": "on"\|"off"}`. Returns `{ok, message, device_online, warning, expires_in_seconds}`. Queued only; it takes effect when the device polls |
| `GET /api/weather[?refresh=1]` | **new** `{ok, configured, source: "OpenWeatherMap", fetched_at, location, current, rain_next_6h, rain_next_24h, daily, decision}`. Without a key or on failure: `{ok: false, configured, error, decision}` |

## Crop recommendation and soil report (signed in)

### POST /api/recommend
`{"N", "P", "K", "ph", "temperature", "humidity", "rainfall"}` (numbers, validated against allowed ranges).
Response keeps the original keys (`crop`, `score`, `alternatives`, ...) and adds **new** `engine` (`"ml"` or `"rules"`), `confidence` and `warnings` (inputs outside the range the model was trained on). Rainfall in the trained dataset is 20 to 299 mm.

### GET /api/model-info
**new** Model type, training rows, crops, hold-out and cross-validation accuracy, and the caveat that the dataset is close to separable, so these numbers are not a field-accuracy claim.

### POST /api/analyze
Same inputs plus optional `source` (`manual` or `report`) and `source_file`. Stores the report and returns the analysis (`engine`, `how`, per-nutrient levels, `warnings`).

### POST /api/upload-report
Multipart field `file` (PDF, PNG or JPG, at most 5 MB, content checked against the extension).
Response: `{ok, filename, size, extracted, values, found, missing, ocr, evidence, needs_review, message}`. Extracted values are suggestions: the page pre-fills the form and the farmer must check and correct them. If nothing could be read, `extracted` is false and the message says so.

## Farmers' Community (signed in)

Pages: `/community`, `/community/new`, `/community/post/<id>`, `/community/post/<id>/edit`, `/community/leaderboard`, `/community/farmers/<id>`, `/community/moderation` (moderators), `/profile`, `/profile/edit`, `/notifications`, `/assistant`.

### Posts
| Endpoint | Notes |
|---|---|
| `GET /api/community/posts` | Query: `q`, `crop`, `category` (slug), `state`, `district`, `status` (`open`, `solved`, `unanswered`), `sort` (`activity`, `newest`, `helpful`, `unanswered`), `page`. Returns `{posts, total, page, pages}`. `q` matches title, body and crop; wildcards are escaped |
| `GET /api/community/similar?q=` | Similar open posts, used while writing a new post |
| `POST /api/community/posts` | Multipart: `title`, `body`, `crop`, `category`, `state`, `district`, `village`?, `growth_stage`?, `started_on`? (not in the future), `images` (up to 4, each at most 5 MB, jpg, png or webp). Rate limit 10 per hour |
| `PUT` or `POST /api/community/posts/<id>` | Owner only (403 otherwise). Same fields, plus `remove_images` (comma-separated image ids) |
| `DELETE /api/community/posts/<id>` | Owner only. If other farmers answered, the post is hidden (`soft: true`) so their earned reputation is kept; otherwise it is erased with its photos |

Categories: crop-diseases, pest-attacks, soil-problems, irrigation, fertilizer, weather, crop-growth, harvest-storage, other.

### Answers, replies, votes
| Endpoint | Notes |
|---|---|
| `POST /api/community/posts/<id>/answers` | `{"body", "parent_id"?}`. A reply to a reply is attached to the top answer. Length: answers 20 to 5000 characters, replies 2 to 2000. Rate limit 40 per hour |
| `PUT /api/community/answers/<id>` | Author only |
| `DELETE /api/community/answers/<id>` | Author only. An accepted answer returns 409. One with votes or replies is withdrawn (`soft: true`) |
| `POST /api/community/answers/<id>/helpful` | Toggles the signed-in farmer's helpful vote. Own answer: 403. Returns `{voted, helpful_count, points_awarded}` |
| `POST /api/community/answers/<id>/accept` | Post owner only; `{"accept": false}` removes acceptance. Own answer: 403. Replies cannot be accepted. Returns `{accepted, points_awarded}` |

### Reputation rules
| Event | Points |
|---|---|
| Your answer is accepted by the asker | +10 |
| Another farmer marks your answer helpful | +5 |
| Another farmer marks your reply helpful | +2 |
| Posting a question or an answer | 0 |

No points for: your own votes, contributions under 30 characters, more than 3 scoring events of one type between the same two farmers, votes beyond 40 points a day, votes from accounts younger than `REP_MIN_VOTER_AGE_HOURS`. Removing a vote or an acceptance reverses its points; hidden content stops counting.

Levels need points **and** accepted solutions **and** different farmers helped:

| Level | Points | Accepted | Farmers helped |
|---|---|---|---|
| Bronze, New Contributor | 0 | 0 | 0 |
| Silver, Active Helper | 50 | 1 | 1 |
| Gold, Experienced Helper | 200 | 5 | 3 |
| Platinum, Community Expert | 500 | 15 | 8 |

### Leaderboard
`GET /api/community/leaderboard?period=weekly|monthly|all_time` returns `{period, entries: [{rank, user_id, name, location, avatar, initials, points, accepted_solutions, helpful_votes, level, level_title}], me}`. Ranking is by points earned in the period, then accepted solutions.

### Reports and moderation
* `POST /api/community/report` `{"target_type": "post"|"answer", "target_id", "reason", "details"?}`. Reasons: inappropriate, misleading, spam, unsafe_advice, other. Reporting your own content: 400. Reporting the same item twice: 409.
* `POST /api/community/reports/<id>/resolve` (moderator) `{"action": "remove"|"dismiss"}`. Removing hides the content and takes its points away.

### Profiles and notifications
* `GET /api/community/farmers/<id>`: public profile data (name, location, experience, crops, expertise, reputation, level, counts).
* `POST /api/profile` (multipart): edits only the signed-in user: `name`, `village`, `district`, `state`, `experience_years`, `bio`, `crops` (comma-separated), `expertise` (category ids), `avatar` (image).
* `GET /api/notifications`: `{unread, items}`. `POST /api/notifications/read` marks all as read.

## Farming assistant
`POST /api/assistant/ask` `{"question"}` (8 to 1000 characters). With `AI_PROVIDER=none` (the default) it never invents an answer: `{available: false, answer: null, handoff: true, community: {similar_posts, ask_url}}`. With a provider configured, an answer is returned only when the model reports it is confident; otherwise the same community hand-off is returned.

## Media
`GET /media/<path>`: uploaded photos, signed-in members only. Files are re-encoded JPEGs with GPS and EXIF data removed, stored with random names.
