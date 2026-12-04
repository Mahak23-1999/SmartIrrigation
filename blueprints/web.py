"""HTML pages for the farm tools and public site."""
from flask import Blueprint, abort, current_app, redirect, render_template, request, send_from_directory, session, url_for

import recommender
from auth import current_user, login_required
from db import get_db
from models import community as cm
from services import crop_model
from services import irrigation as irr

bp = Blueprint("web", __name__)


def _photos():
    from app import crop_photos
    return crop_photos()


@bp.route("/")
def home():
    return render_template("home.html", page="home", stats=cm.community_stats(get_db()))


@bp.route("/about")
def about():
    return render_template("about.html", page="about")


@bp.route("/login")
def login():
    if current_user():
        return redirect(url_for("web.dashboard"))
    return render_template("login.html", page="login", next=request.args.get("next", ""))


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.home"))


@bp.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", page="dashboard")


@bp.route("/irrigation")
@login_required
def irrigation():
    return render_template("irrigation.html", page="irrigation")


def _tool_ctx():
    return dict(photos=_photos(), features=recommender.FEATURES, labels=recommender.FEATURE_LABELS,
                units=recommender.FEATURE_UNITS, limits=recommender.LIMITS, ml=crop_model.available(), model=crop_model.metrics())


@bp.route("/crop")
@login_required
def crop():
    return render_template("crop.html", page="crop", **_tool_ctx())


@bp.route("/report")
@login_required
def report():
    return render_template("report.html", page="report", **_tool_ctx())


@bp.route("/media/<path:filename>")
@login_required
def media(filename):
    """Uploaded photographs (members only). Files live on disk under UPLOAD_DIR, never in the database."""
    if not filename.lower().endswith(".jpg"):
        abort(404)
    resp = send_from_directory(current_app.config["UPLOAD_DIR"], filename, max_age=86400)
    resp.headers["Content-Disposition"] = "inline"
    return resp
