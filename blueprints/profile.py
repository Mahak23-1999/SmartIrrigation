"""Farmer profiles (public view for members, edit for the owner only) and notifications."""
from flask import Blueprint, abort, jsonify, redirect, render_template, request, url_for

import auth
from auth import login_required
from blueprints.community import CROP_SUGGESTIONS, clean_text
from db import get_db
from models import community as cm
from models import notifications as notif
from models import reputation as rep
from models import users as um
from services import uploads

bp = Blueprint("profile", __name__)


@bp.get("/profile")
@login_required
def my_profile():
    return redirect(url_for("profile.farmer", user_id=auth.current_user()["id"]))


@bp.get("/community/farmers/<int:user_id>")
@login_required
def farmer(user_id):
    db, me = get_db(), auth.current_user()
    u = um.get_user(db, user_id)
    if not u:
        abort(404)
    r = rep.get_reputation(db, user_id)
    lvl = rep.LEVELS[r["level"]]
    nxt = rep.next_level(r["level"])
    posts, _ = cm.list_posts(db, {"user_id": user_id, "sort": "newest"}, 1, 10)
    return render_template("community/profile.html", page="profile" if user_id == me["id"] else "community", u=u, rep=r, level=lvl,
                           next_level=rep.LEVELS[nxt] if nxt else None, crops=um.get_crops(db, user_id),
                           expertise=um.get_expertise(db, user_id), answers=cm.user_answers(db, user_id), posts=posts,
                           is_me=user_id == me["id"], location=um.location_text(u))


@bp.get("/api/community/farmers/<int:user_id>")
@login_required
def api_farmer(user_id):
    db = get_db()
    u = um.get_user(db, user_id)
    if not u:
        return jsonify(error="Farmer not found."), 404
    r = rep.get_reputation(db, user_id)
    return jsonify(id=u["id"], name=u["name"], location=um.location_text(u), experience_years=u["experience_years"], bio=u["bio"],
                   crops=um.get_crops(db, user_id), expertise=[e["name"] for e in um.get_expertise(db, user_id)],
                   reputation={"points": r["total_points"], "level": r["level"], "level_title": rep.LEVELS[r["level"]]["title"],
                               "accepted_solutions": r["accepted_count"], "helpful_answers": r["helpful_count"],
                               "questions_answered": r["answers_count"], "farmers_helped": r["farmers_helped"]})


@bp.get("/profile/edit")
@login_required
def edit_profile():
    db, me = get_db(), auth.current_user()
    return render_template("community/profile_edit.html", page="profile", u=me, crops=um.get_crops(db, me["id"]),
                           expertise_ids={e["id"] for e in um.get_expertise(db, me["id"])}, categories=cm.categories(db),
                           crop_suggestions=CROP_SUGGESTIONS)


@bp.post("/api/profile")
@login_required
def api_update_profile():
    """Only the signed-in farmer can change their own profile (the id always comes from the session)."""
    db, me = get_db(), auth.current_user()
    form = request.form
    errors, f = {}, {}
    f["name"] = " ".join(clean_text(form.get("name"), 60).split())
    if not 2 <= len(f["name"]) <= 60:
        errors["name"] = "Enter your name (2-60 characters)."
    for k in ("village", "district", "state"):
        v = " ".join(clean_text(form.get(k), 80).split())
        if len(v) > 80:
            errors[k] = "Too long."
        f[k] = v or None
    exp = (form.get("experience_years") or "").strip()
    f["experience_years"] = None
    if exp:
        if not exp.isdigit() or not 0 <= int(exp) <= 80:
            errors["experience_years"] = "Enter years of farming experience (0-80)."
        else:
            f["experience_years"] = int(exp)
    f["bio"] = clean_text(form.get("bio"), 600) or None
    if f["bio"] and len(f["bio"]) > 600:
        errors["bio"] = "Keep the introduction under 600 characters."
    crops = []
    for c in clean_text(form.get("crops"), 400).split(","):
        c = " ".join(w.capitalize() for w in c.split())
        if 2 <= len(c) <= 60 and c not in crops:
            crops.append(c)
    crops = crops[:15]
    valid_ids = {c["id"] for c in cm.categories(db)}
    expertise = [int(x) for x in form.getlist("expertise") if x.isdigit() and int(x) in valid_ids]
    new_avatar = None
    file = request.files.get("avatar")
    if file and file.filename and not errors:
        try:
            new_avatar = uploads.save_image(file, "avatars")
        except uploads.UploadError as exc:
            errors["avatar"] = str(exc)
    if errors:
        return jsonify(error="Please fix the highlighted fields.", fields=errors), 400
    um.update_profile(db, me["id"], f, crops, expertise)
    old = um.set_avatar(db, me["id"], new_avatar) if new_avatar else None
    if form.get("remove_avatar") == "1" and not new_avatar:
        old = um.set_avatar(db, me["id"], None)
    db.commit()
    if old:
        uploads.delete_file(old)
    return jsonify(ok=True, redirect=url_for("profile.farmer", user_id=me["id"]))


# ------------------------------------------------------------------ notifications
@bp.get("/notifications")
@login_required
def notifications_page():
    db, me = get_db(), auth.current_user()
    items = notif.list_for(db, me["id"])
    return render_template("community/notifications.html", page="notifications", items=items)


@bp.get("/api/notifications")
@login_required
def api_notifications():
    db, me = get_db(), auth.current_user()
    return jsonify(unread=notif.unread_count(db, me["id"]), items=notif.list_for(db, me["id"], 30))


@bp.post("/api/notifications/read")
@login_required
def api_notifications_read():
    db, me = get_db(), auth.current_user()
    ids = [int(i) for i in ((request.get_json(silent=True) or {}).get("ids") or []) if str(i).isdigit()]
    notif.mark_read(db, me["id"], ids or None)
    db.commit()
    return jsonify(ok=True, unread=notif.unread_count(db, me["id"]))
