"""
Central configuration. Every secret / credential comes from environment variables
(optionally loaded from a local .env file - see .env.example). Nothing sensitive is hard-coded.
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)

try:  # python-dotenv is optional; environment variables work without it
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:  # pragma: no cover
    pass


def _env(name, default=None):
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name, default):
    try:
        return int(_env(name, default))
    except (TypeError, ValueError):
        return default


def load_or_create_secret(filename, env_name, nbytes=32):
    """Environment variable first, else instance/<filename>, else generate and save one."""
    value = _env(env_name)
    if value:
        return value
    path = INSTANCE_DIR / filename
    if path.exists():
        return path.read_text().strip()
    value = secrets.token_hex(nbytes)
    path.write_text(value)
    return value


class Config:
    SECRET_KEY = load_or_create_secret("secret_key.txt", "SECRET_KEY")
    DEVICE_KEY = load_or_create_secret("device_key.txt", "DEVICE_KEY", 16)

    # --- MySQL (primary database)
    MYSQL_HOST = _env("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = _env_int("MYSQL_PORT", 3306)
    MYSQL_USER = _env("MYSQL_USER", "smart_irrigation")
    MYSQL_PASSWORD = _env("MYSQL_PASSWORD", "")
    MYSQL_DATABASE = _env("MYSQL_DATABASE", "smart_irrigation")

    # --- uploads (stored on disk, never as database blobs)
    UPLOAD_DIR = Path(_env("UPLOAD_DIR", str(INSTANCE_DIR / "uploads")))
    MAX_IMAGE_BYTES = _env_int("MAX_IMAGE_MB", 5) * 1024 * 1024
    MAX_POST_IMAGES = 4
    MAX_CONTENT_LENGTH = 26 * 1024 * 1024        # multipart ceiling (4 images + form fields)
    MAX_JSON_BYTES = 256 * 1024

    # --- sessions
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env("SESSION_COOKIE_SECURE", "0") == "1"

    # --- device / irrigation
    LIVE_WINDOW_SECONDS = 120
    ADC_MAX = 4095

    # --- weather (OpenWeatherMap). Leave the key empty to disable the module.
    OPENWEATHER_API_KEY = _env("OPENWEATHER_API_KEY", "")
    WEATHER_LOCATION = _env("WEATHER_LOCATION", "")          # e.g. "Agra,IN"; can also be set in the UI
    WEATHER_CACHE_SECONDS = _env_int("WEATHER_CACHE_SECONDS", 600)

    # --- AI assistant provider: none (default) | anthropic
    AI_PROVIDER = _env("AI_PROVIDER", "none").lower()
    AI_API_KEY = _env("AI_API_KEY", "")
    AI_MODEL = _env("AI_MODEL", "claude-sonnet-5-5")

    # --- reputation rules (see services/reputation_rules.py and README)
    REP_ACCEPTED_POINTS = 10
    REP_HELPFUL_ANSWER_POINTS = 5
    REP_HELPFUL_REPLY_POINTS = 2
    REP_MIN_BODY_CHARS = 30              # shorter contributions earn no points
    REP_MIN_VOTER_AGE_HOURS = _env_int("REP_MIN_VOTER_AGE_HOURS", 0)
    REP_PAIR_CAP = 3                     # max scoring events between the same two farmers per event type
    REP_DAILY_VOTE_POINT_CAP = 40        # max points one farmer can earn from votes per day

    # --- rate limits (per user, per hour)
    RATE_POSTS_PER_HOUR = 10
    RATE_ANSWERS_PER_HOUR = 40

    TESSERACT_CMD = _env("TESSERACT_CMD", "")                # path to tesseract.exe on Windows if not on PATH
