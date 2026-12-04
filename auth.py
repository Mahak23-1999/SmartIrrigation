"""Authentication helpers: session user, decorators, same-origin check, login throttling."""
import secrets
import time
from functools import wraps
from urllib.parse import urlparse

from flask import g, jsonify, redirect, request, session, url_for

from db import get_db

_FAILED = {}                      # (ip, identifier) -> [timestamps]
_WINDOW, _MAX_FAILS = 600, 8


def current_user():
    """The logged-in user row (dict) or None. Cached per request. Disabled accounts are logged out."""
    if "current_user" in g:
        return g.current_user
    user = None
    uid = session.get("user_id")
    if uid:
        user = get_db().one("SELECT * FROM users WHERE id = %s", (uid,))
        if user is None or not user["is_active"]:
            session.clear()
            user = None
    g.current_user = user
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            if request.path.startswith("/api/"):
                return jsonify(error="Please log in first."), 401
            return redirect(url_for("web.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user()["role"] not in roles:
                if request.path.startswith("/api/"):
                    return jsonify(error="You do not have permission to do that."), 403
                return redirect(url_for("web.dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return deco


def device_key_required(view):
    from flask import current_app

    @wraps(view)
    def wrapped(*args, **kwargs):
        supplied = request.headers.get("X-Device-Key", "")
        if not secrets.compare_digest(supplied, current_app.config["DEVICE_KEY"]):
            return jsonify(error="Invalid or missing device key."), 401
        return view(*args, **kwargs)
    return wrapped


def same_origin_ok():
    """
    CSRF defence for cookie-authenticated API calls. Browsers always send Origin (or Referer) on
    cross-site POST/PUT/DELETE, so a mismatching one is rejected. Non-browser clients (ESP32, curl,
    tests) send neither header and are unaffected - they cannot be used for CSRF. Combined with
    SameSite=Lax cookies.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    if request.path in ("/api/sensor",):            # device endpoint, protected by the device key
        return True
    origin = request.headers.get("Origin") or request.headers.get("Referer")
    if not origin:
        return True
    return urlparse(origin).netloc == request.host


# ---- login throttling (in-memory; fine for a single-process deployment)
def throttled(identifier):
    key = (request.remote_addr, identifier)
    now = time.time()
    fails = [t for t in _FAILED.get(key, []) if now - t < _WINDOW]
    _FAILED[key] = fails
    return len(fails) >= _MAX_FAILS


def record_failure(identifier):
    _FAILED.setdefault((request.remote_addr, identifier), []).append(time.time())


def clear_failures(identifier):
    _FAILED.pop((request.remote_addr, identifier), None)


def reset_throttle():  # used by tests
    _FAILED.clear()
