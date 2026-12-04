"""Farmers' Community: feed, posts, answers, helpful votes, accepted solutions, reports, leaderboard."""
import re
from datetime import date, datetime, timedelta

import pymysql
from flask import (Blueprint, abort, current_app, jsonify, redirect, render_template, request, session, url_for)

import auth
from auth import login_required, role_required
from db import fmt_ts, get_db, now
from models import community as cm
from models import notifications as notif
from models import reputation as rep
from models import users as um
from services import uploads

bp = Blueprint("community", __name__)

CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
CROP_SUGGESTIONS = ["Wheat", "Rice", "Maize", "Mustard", "Sugarcane", "Cotton", "Soybean", "Chickpea", "Pigeon pea", "Lentil",
                    "Groundnut", "Potato", "Onion", "Tomato", "Brinjal", "Cauliflower", "Cabbage", "Okra", "Chilli", "Garlic",
                    "Barley", "Bajra", "Jowar", "Sunflower", "Mango", "Banana", "Guava", "Papaya", "Turmeric", "Jute"]


# ------------------------------------------------------------------ helpers / filters
@bp.app_template_filter("timeago")
def timeago(value):
    if not isinstance(value, datetime):
        return ""
    s = (datetime.now() - value).total_seconds()
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    if s < 7 * 86400:
        return f"{int(s // 86400)} d ago"
    return value.strftime("%d %b %Y")


@bp.app_template_filter("excerpt")
def excerpt(text, n=190):
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def clean_text(value, max_len):
    return CTRL.sub("", str(value or "")).strip()[:max_len + 1]


def ok_user():
    return auth.current_user()


def initials(name):
    parts = [p for p in re.split(r"\s+", name or "") if p]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper() if parts else "?"


def request_data():
    """Form fields from multipart/form, or JSON body."""
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form


def clean_post(db, data):
    """Validate post fields. Returns (clean, errors)."""
    errors, c = {}, {}
    c["title"] = clean_text(data.get("title"), 160)
    if not 8 <= len(c["title"]) <= 160:
        errors["title"] = "Give the problem a clear title (8-160 characters)."
    c["body"] = clean_text(data.get("body"), 5000)
    if not 20 <= len(c["body"]) <= 5000:
        errors["body"] = "Describe the problem in detail (20-5000 characters): what you see, since when, what you tried."
    crop = " ".join(clean_text(data.get("crop"), 60).split())
    c["crop"] = " ".join(w.capitalize() for w in crop.split(" "))
    if not 2 <= len(c["crop"]) <= 60:
        errors["crop"] = "Enter the crop name."
    cat = db.one("SELECT id FROM categories WHERE slug=%s", (str(data.get("category", "")),))
    if not cat:
        errors["category"] = "Choose a category."
    c["category_id"] = cat["id"] if cat else None
    for key, label, required in (("state", "state", True), ("district", "district", True), ("village", "village", False)):
        v = " ".join(clean_text(data.get(key), 80).split())
        if len(v) > 80:
            errors[key] = f"The {label} name is too long."
        elif required and len(v) < 2:
            errors[key] = f"Enter the {label}."
        c[key] = v or None
    c["growth_stage"] = clean_text(data.get("growth_stage"), 60) or None
    if c["growth_stage"] and len(c["growth_stage"]) > 60:
        errors["growth_stage"] = "Keep the growth stage under 60 characters."
    c["started_on"] = None
    raw = str(data.get("started_on") or "").strip()
    if raw:
        try:
            d = date.fromisoformat(raw)
            if d > date.today() or d < date.today() - timedelta(days=1830):
                raise ValueError
            c["started_on"] = d
        except ValueError:
            errors["started_on"] = "Enter a valid date that is not in the future."
    return c, errors


def post_url(pid):
    return url_for("community.post_detail", post_id=pid)


def serialise_post(p, images=None):
    return {
        "id": p["id"], "title": p["title"], "excerpt": excerpt(p["body"]), "crop": p["crop"], "status": p["status"],
        "category": {"slug": p["category_slug"], "name": p["category_name"]},
        "author": {"id": p["user_id"], "name": p["author_name"], "level": p["author_level"]},
        "location": um.short_location(p), "answer_count": p["answer_count"], "helpful_total": p["helpful_total"],
        "image_count": p["image_count"], "created_at": fmt_ts(p["created_at"]), "last_activity_at": fmt_ts(p["last_activity_at"]),
        "url": post_url(p["id"]),
        "cover": url_for("web.media", filename=p["cover_image"]) if p.get("cover_image") else None,
    }


def feed_filters():
    a = request.args
    f = {k: a.get(k, "").strip()[:80] for k in ("q", "crop", "category", "state", "district", "status", "sort")}
    if f["sort"] not in cm.SORTS:
        f["sort"] = "activity"
    if f["status"] not in ("open", "solved", "unanswered"):
        f["status"] = ""
    try:
        page = max(1, int(a.get("page", 1)))
    except ValueError:
        page = 1
    return f, page


# ------------------------------------------------------------------ pages
@bp.get("/community")
@login_required
def feed():
    db = get_db()
    f, page = feed_filters()
    per_page = 10
    posts, total = cm.list_posts(db, f, page, per_page)
    covers = {}
    helpers = rep.get_leaderboard(db, "weekly", limit=5)
    if not helpers["entries"]:
        helpers = rep.get_leaderboard(db, "all_time", limit=5)
    active_filters = {k: v for k, v in f.items() if v and not (k == "sort" and v == "activity")}
    return render_template("community/feed.html", page="community", posts=posts, total=total, f=f, page_no=page,
                           pages=max(1, -(-total // per_page)), facets=cm.facets(db), stats=cm.community_stats(db),
                           helpers=helpers, active_filters=active_filters, covers=covers,
                           needs_location=not ok_user().get("state"))


@bp.get("/community/new")
@login_required
def new_post():
    user = ok_user()
    prefill = {"title": clean_text(request.args.get("title"), 160), "body": clean_text(request.args.get("body"), 5000),
               "crop": clean_text(request.args.get("crop"), 60), "state": user.get("state") or "",
               "district": user.get("district") or "", "village": user.get("village") or ""}
    return render_template("community/compose.html", page="community", post=prefill, editing=False, images=[],
                           categories=cm.categories(get_db()), crops=CROP_SUGGESTIONS, today=date.today().isoformat())


@bp.get("/community/post/<int:post_id>")
@login_required
def post_detail(post_id):
    db, user = get_db(), ok_user()
    post = cm.get_post(db, post_id)
    if not post or post["deleted_at"] or (post["is_hidden"] and user["role"] not in ("admin", "moderator")):
        abort(404)
    seen = session.get("seen_posts", [])
    if post_id not in seen and post["user_id"] != user["id"]:
        db.execute("UPDATE posts SET view_count = view_count + 1 WHERE id=%s", (post_id,))
        db.commit()
        post["view_count"] += 1
        session["seen_posts"] = (seen + [post_id])[-100:]
    answers = cm.answers_for(db, post_id, user["id"])
    ps = um.get_user(db, post["user_id"])
    return render_template("community/post.html", page="community", post=post, images=cm.images_for(db, [post_id]).get(post_id, []),
                           answers=answers, answer_total=sum(1 + len(a["replies"]) for a in answers),
                           is_owner=post["user_id"] == user["id"], can_moderate=user["role"] in ("admin", "moderator"),
                           reasons=cm.REPORT_REASONS, author_loc=um.location_text(ps) if ps else "")


@bp.get("/community/post/<int:post_id>/edit")
@login_required
def edit_post(post_id):
    db, user = get_db(), ok_user()
    post = cm.get_post(db, post_id)
    if not post or post["deleted_at"]:
        abort(404)
    if post["user_id"] != user["id"]:
        abort(403)
    post["category"] = post["category_slug"]
    post["started_on"] = post["started_on"].isoformat() if post["started_on"] else ""
    return render_template("community/compose.html", page="community", post=post, editing=True,
                           images=cm.images_for(db, [post_id]).get(post_id, []), categories=cm.categories(db),
                           crops=CROP_SUGGESTIONS, today=date.today().isoformat())


@bp.get("/community/leaderboard")
@login_required
def leaderboard_page():
    db, user = get_db(), ok_user()
    period = request.args.get("period", "weekly")
    board = rep.get_leaderboard(db, period, limit=50, viewer_id=user["id"])
    return render_template("community/leaderboard.html", page="leaderboard", board=board, period=board["period"],
                           rules={"accept": current_app.config["REP_ACCEPTED_POINTS"], "answer": current_app.config["REP_HELPFUL_ANSWER_POINTS"],
                                  "reply": current_app.config["REP_HELPFUL_REPLY_POINTS"], "min_chars": current_app.config["REP_MIN_BODY_CHARS"]},
                           level_order=rep.LEVEL_ORDER, initials=initials)


@bp.get("/community/moderation")
@role_required("admin", "moderator")
def moderation():
    return render_template("community/moderation.html", page="moderation", reports=cm.open_reports(get_db()))


# ------------------------------------------------------------------ API: feed / similar / leaderboard
@bp.get("/api/community/posts")
@login_required
def api_posts():
    f, page = feed_filters()
    posts, total = cm.list_posts(get_db(), f, page, 10)
    return jsonify(posts=[serialise_post(p) for p in posts], total=total, page=page, pages=max(1, -(-total // 10)))


@bp.get("/api/community/similar")
@login_required
def api_similar():
    q = clean_text(request.args.get("q"), 120)
    if len(q) < 4:
        return jsonify(posts=[])
    posts, _ = cm.list_posts(get_db(), {"q": q, "sort": "helpful"}, 1, 5)
    return jsonify(posts=[serialise_post(p) for p in posts])


@bp.get("/api/community/leaderboard")
@login_required
def api_leaderboard():
    b = rep.get_leaderboard(get_db(), request.args.get("period", "weekly"), limit=min(int(request.args.get("limit", 50) or 50), 100),
                            viewer_id=ok_user()["id"])
    ser = lambda r: {"rank": r["rank_pos"], "user_id": r["user_id"], "name": r["name"], "location": um.short_location(r),
                     "points": r["points"], "accepted_solutions": r["accepted_count"], "helpful_answers": r["helpful_count"],
                     "level": r["level"], "level_title": rep.LEVELS[r["level"]]["title"]}
    return jsonify(period=b["period"], period_key=b["period_key"], entries=[ser(r) for r in b["entries"]], me=ser(b["me"]) if b["me"] else None)


# ------------------------------------------------------------------ API: posts
def _rate_limited(db, table, user_id, limit):
    n = db.scalar(f"SELECT COUNT(*) FROM {table} WHERE user_id=%s AND created_at >= %s", (user_id, now() - timedelta(hours=1)))
    return n >= limit


def _save_images(files, existing, errors):
    """Validate and store uploaded images. Returns saved relpaths; on error cleans up and records errors['images']."""
    files = [f for f in files if f and f.filename]
    if existing + len(files) > current_app.config["MAX_POST_IMAGES"]:
        errors["images"] = f"At most {current_app.config['MAX_POST_IMAGES']} photographs per post."
        return []
    saved = []
    try:
        for f in files:
            saved.append(uploads.save_image(f, "posts"))
    except uploads.UploadError as exc:
        for s in saved:
            uploads.delete_file(s)
        errors["images"] = f"{f.filename}: {exc}"
        return []
    return saved


@bp.post("/api/community/posts")
@login_required
def api_create_post():
    db, user = get_db(), ok_user()
    if _rate_limited(db, "posts", user["id"], current_app.config["RATE_POSTS_PER_HOUR"]):
        return jsonify(error="You have posted several problems in the last hour. Please wait a little before posting again."), 429
    clean, errors = clean_post(db, request_data())
    saved = _save_images(request.files.getlist("images"), 0, errors) if not errors.get("images") else []
    if errors:
        for s in saved:
            uploads.delete_file(s)
        return jsonify(error="Please fix the highlighted fields.", fields=errors), 400
    pid = cm.create_post(db, user["id"], clean)
    for i, s in enumerate(saved):
        cm.add_image(db, pid, s, i)
    db.commit()
    return jsonify(ok=True, id=pid, url=post_url(pid))


@bp.route("/api/community/posts/<int:post_id>", methods=["PUT", "POST"])
@login_required
def api_edit_post(post_id):
    db, user = get_db(), ok_user()
    post = db.one("SELECT * FROM posts WHERE id=%s AND deleted_at IS NULL", (post_id,))
    if not post:
        return jsonify(error="Post not found."), 404
    if post["user_id"] != user["id"]:
        return jsonify(error="You can only edit your own posts."), 403
    data = request_data()
    clean, errors = clean_post(db, data)
    imgs = db.all("SELECT * FROM post_images WHERE post_id=%s", (post_id,))
    remove_ids = {int(x) for x in (data.getlist("remove_images") if hasattr(data, "getlist") else data.get("remove_images", [])) if str(x).isdigit()}
    removing = [i for i in imgs if i["id"] in remove_ids]
    saved = []
    if not errors.get("images"):
        saved = _save_images(request.files.getlist("images"), len(imgs) - len(removing), errors)
    if errors:
        for s in saved:
            uploads.delete_file(s)
        return jsonify(error="Please fix the highlighted fields.", fields=errors), 400
    cm.update_post(db, post_id, clean)
    for i in removing:
        db.execute("DELETE FROM post_images WHERE id=%s", (i["id"],))
    pos = db.scalar("SELECT COALESCE(MAX(position)+1,0) FROM post_images WHERE post_id=%s", (post_id,))
    for k, s in enumerate(saved):
        cm.add_image(db, post_id, s, pos + k)
    db.commit()
    for i in removing:
        uploads.delete_file(i["filename"])
    return jsonify(ok=True, id=post_id, url=post_url(post_id))


@bp.delete("/api/community/posts/<int:post_id>")
@login_required
def api_delete_post(post_id):
    db, user = get_db(), ok_user()
    post = db.one("SELECT * FROM posts WHERE id=%s AND deleted_at IS NULL", (post_id,))
    if not post:
        return jsonify(error="Post not found."), 404
    if post["user_id"] != user["id"] and user["role"] not in ("admin", "moderator"):
        return jsonify(error="You can only delete your own posts."), 403
    others = db.scalar("SELECT COUNT(*) FROM answers WHERE post_id=%s AND user_id<>%s", (post_id, post["user_id"]))
    if others:
        # Other farmers' answers (and the reputation they earned) are kept: the post is withdrawn from view instead of erased.
        db.execute("UPDATE posts SET deleted_at=%s WHERE id=%s", (now(), post_id))
        db.commit()
        return jsonify(ok=True, soft=True, redirect=url_for("community.feed"))
    files = [i["filename"] for i in db.all("SELECT filename FROM post_images WHERE post_id=%s", (post_id,))]
    db.execute("DELETE FROM posts WHERE id=%s", (post_id,))
    db.commit()
    for f in files:
        uploads.delete_file(f)
    return jsonify(ok=True, soft=False, redirect=url_for("community.feed"))


# ------------------------------------------------------------------ API: answers & replies
def _visible_answer(db, answer_id):
    a = cm.get_answer(db, answer_id)
    if not a or a["is_hidden"] or a["post_hidden"] or a["post_deleted"]:
        return None
    return a


@bp.post("/api/community/posts/<int:post_id>/answers")
@login_required
def api_add_answer(post_id):
    db, user = get_db(), ok_user()
    post = db.one("SELECT * FROM posts WHERE id=%s AND is_hidden=0 AND deleted_at IS NULL", (post_id,))
    if not post:
        return jsonify(error="Post not found."), 404
    data = request.get_json(silent=True) or {}
    body = clean_text(data.get("body"), 5000)
    parent_id, reply_to = None, None
    if data.get("parent_id"):
        try:
            parent = cm.get_answer(db, int(data["parent_id"]))
        except (TypeError, ValueError):
            parent = None
        if not parent or parent["post_id"] != post_id or parent["is_hidden"]:
            return jsonify(error="The answer you are replying to no longer exists."), 404
        parent_id = parent["parent_id"] or parent["id"]          # threads are one level deep
        reply_to = parent["user_id"]
        if not 2 <= len(body) <= 2000:
            return jsonify(error="Write a reply (2-2000 characters).", fields={"body": "Write a reply (2-2000 characters)."}), 400
    elif not 20 <= len(body) <= 5000:
        return jsonify(error="Share your experience in at least 20 characters.", fields={"body": "Share your experience in at least 20 characters."}), 400
    if _rate_limited(db, "answers", user["id"], current_app.config["RATE_ANSWERS_PER_HOUR"]):
        return jsonify(error="You are posting very quickly. Please wait a little."), 429
    ts = now()
    cur = db.execute("INSERT INTO answers(post_id, user_id, parent_id, reply_to_user_id, body, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                     (post_id, user["id"], parent_id, reply_to, body, ts, ts))
    aid = cur.lastrowid
    cm.touch(db, post_id)
    if parent_id is None:
        notif.notify(db, post["user_id"], "answer", f"{user['name']} answered your problem: {post['title'][:80]}", user["id"], post_id, aid)
    else:
        notif.notify(db, reply_to, "reply", f"{user['name']} replied to your contribution on: {post['title'][:80]}", user["id"], post_id, aid)
        if post["user_id"] != reply_to:
            notif.notify(db, post["user_id"], "reply", f"{user['name']} replied in the discussion on: {post['title'][:80]}", user["id"], post_id, aid)
    rep.refresh_user(db, user["id"])
    db.commit()
    return jsonify(ok=True, id=aid, url=post_url(post_id) + f"#a{aid}")


@bp.route("/api/community/answers/<int:answer_id>", methods=["PUT"])
@login_required
def api_edit_answer(answer_id):
    db, user = get_db(), ok_user()
    a = _visible_answer(db, answer_id)
    if not a:
        return jsonify(error="Not found."), 404
    if a["user_id"] != user["id"]:
        return jsonify(error="You can only edit your own answers."), 403
    if a["is_deleted"]:
        return jsonify(error="This answer was removed."), 409
    body = clean_text((request.get_json(silent=True) or {}).get("body"), 5000)
    lo = 2 if a["parent_id"] else 20
    if not lo <= len(body) <= 5000:
        return jsonify(error=f"Write at least {lo} characters."), 400
    db.execute("UPDATE answers SET body=%s, updated_at=%s WHERE id=%s", (body, now(), answer_id))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/api/community/answers/<int:answer_id>")
@login_required
def api_delete_answer(answer_id):
    db, user = get_db(), ok_user()
    a = cm.get_answer(db, answer_id)
    if not a:
        return jsonify(error="Not found."), 404
    if a["user_id"] != user["id"] and user["role"] not in ("admin", "moderator"):
        return jsonify(error="You can only delete your own answers."), 403
    if cm.accepted_for(db, a["post_id"]) and cm.accepted_for(db, a["post_id"])["answer_id"] == answer_id:
        return jsonify(error="This answer is the accepted solution. The person who asked must remove the acceptance first."), 409
    busy = db.scalar("SELECT (SELECT COUNT(*) FROM answers WHERE parent_id=%s AND user_id<>%s) + (SELECT COUNT(*) FROM answer_votes WHERE answer_id=%s)",
                     (answer_id, a["user_id"], answer_id))
    if busy:
        db.execute("UPDATE answers SET is_deleted=1, body='This contribution was removed by its author.', updated_at=%s WHERE id=%s", (now(), answer_id))
    else:
        db.execute("DELETE FROM answers WHERE id=%s", (answer_id,))
    rep.refresh_users_and_boards(db, [a["user_id"]])
    db.commit()
    return jsonify(ok=True, soft=bool(busy))


@bp.post("/api/community/answers/<int:answer_id>/helpful")
@login_required
def api_helpful(answer_id):
    """Toggle a helpful vote. No self-voting; one vote per farmer; un-voting reverses the points."""
    db, user = get_db(), ok_user()
    a = _visible_answer(db, answer_id)
    if not a:
        return jsonify(error="Not found."), 404
    if a["user_id"] == user["id"]:
        return jsonify(error="You cannot mark your own contribution as helpful."), 403
    if a["is_deleted"]:
        return jsonify(error="This contribution was removed."), 409
    existing = db.one("SELECT id FROM answer_votes WHERE answer_id=%s AND user_id=%s", (answer_id, user["id"]))
    points = 0
    if existing:
        db.execute("DELETE FROM answer_votes WHERE id=%s", (existing["id"],))
        rep.void_vote(db, answer_id, user["id"])
        voted = False
    else:
        try:
            db.execute("INSERT INTO answer_votes(answer_id, user_id, created_at) VALUES (%s,%s,%s)", (answer_id, user["id"], now()))
        except pymysql.err.IntegrityError:
            db.rollback()
            return jsonify(ok=True, voted=True, helpful_count=cm.helpful_count(db, answer_id), points_awarded=0)
        points = rep.award_vote(db, current_app.config, a, a["post_id"], user)
        notif.notify(db, a["user_id"], "helpful", f"{user['name']} found your contribution helpful", user["id"], a["post_id"], answer_id)
        voted = True
    rep.refresh_users_and_boards(db, [a["user_id"]])
    db.commit()
    return jsonify(ok=True, voted=voted, helpful_count=cm.helpful_count(db, answer_id), points_awarded=points)


@bp.post("/api/community/answers/<int:answer_id>/accept")
@login_required
def api_accept(answer_id):
    """Only the person who asked can accept (or un-accept) an answer. Own answers cannot be accepted."""
    db, user = get_db(), ok_user()
    a = _visible_answer(db, answer_id)
    if not a:
        return jsonify(error="Not found."), 404
    if a["post_owner_id"] != user["id"]:
        return jsonify(error="Only the farmer who posted the problem can accept a solution."), 403
    if a["parent_id"] is not None:
        return jsonify(error="Only a main answer can be accepted, not a reply."), 400
    if a["user_id"] == user["id"]:
        return jsonify(error="You cannot accept your own answer."), 403
    if a["is_deleted"]:
        return jsonify(error="This answer was removed."), 409
    want = (request.get_json(silent=True) or {}).get("accept", True) is not False
    affected = [a["user_id"]]
    current = cm.accepted_for(db, a["post_id"])
    points = 0
    if want:
        if current and current["answer_id"] != answer_id:
            old = cm.get_answer(db, current["answer_id"])
            rep.void_accept(db, current["answer_id"])
            db.execute("DELETE FROM accepted_solutions WHERE id=%s", (current["id"],))
            affected.append(old["user_id"])
            current = None
        if not current:
            db.execute("INSERT INTO accepted_solutions(post_id, answer_id, accepted_by, accepted_at) VALUES (%s,%s,%s,%s)",
                       (a["post_id"], answer_id, user["id"], now()))
            points = rep.award_accept(db, current_app.config, a, a["post_id"], user["id"])
            notif.notify(db, a["user_id"], "accepted", f"{user['name']} accepted your answer as the solution", user["id"], a["post_id"], answer_id)
        db.execute("UPDATE posts SET status='solved' WHERE id=%s", (a["post_id"],))
    else:
        if current and current["answer_id"] == answer_id:
            rep.void_accept(db, answer_id)
            db.execute("DELETE FROM accepted_solutions WHERE id=%s", (current["id"],))
        db.execute("UPDATE posts SET status='open' WHERE id=%s", (a["post_id"],))
    cm.touch(db, a["post_id"])
    rep.refresh_users_and_boards(db, affected)
    db.commit()
    return jsonify(ok=True, accepted=want, points_awarded=points)


# ------------------------------------------------------------------ API: reports & moderation
@bp.post("/api/community/report")
@login_required
def api_report():
    db, user = get_db(), ok_user()
    d = request.get_json(silent=True) or {}
    ttype, reason = d.get("target_type"), d.get("reason")
    if ttype not in ("post", "answer") or reason not in cm.REPORT_REASONS:
        return jsonify(error="Choose what is wrong with this content."), 400
    try:
        tid = int(d.get("target_id"))
    except (TypeError, ValueError):
        return jsonify(error="Invalid target."), 400
    owner = db.scalar("SELECT user_id FROM posts WHERE id=%s", (tid,)) if ttype == "post" else db.scalar("SELECT user_id FROM answers WHERE id=%s", (tid,))
    if owner is None:
        return jsonify(error="Content not found."), 404
    if owner == user["id"]:
        return jsonify(error="You cannot report your own content."), 400
    try:
        db.execute("INSERT INTO content_reports(reporter_id, target_type, target_id, reason, details, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                   (user["id"], ttype, tid, reason, clean_text(d.get("details"), 500) or None, now()))
        db.commit()
    except pymysql.err.IntegrityError:
        db.rollback()
        return jsonify(error="You have already reported this."), 409
    return jsonify(ok=True, message="Thank you. A moderator will review this.")


@bp.post("/api/community/reports/<int:report_id>/resolve")
@role_required("admin", "moderator")
def api_resolve_report(report_id):
    db, user = get_db(), ok_user()
    r = db.one("SELECT * FROM content_reports WHERE id=%s AND status='open'", (report_id,))
    if not r:
        return jsonify(error="Report not found or already handled."), 404
    action = (request.get_json(silent=True) or {}).get("action")
    if action not in ("dismiss", "remove"):
        return jsonify(error="action must be 'dismiss' or 'remove'."), 400
    status = "dismissed" if action == "dismiss" else "removed"
    affected = []
    if action == "remove":
        if r["target_type"] == "post":
            owner = db.scalar("SELECT user_id FROM posts WHERE id=%s", (r["target_id"],))
            db.execute("UPDATE posts SET is_hidden=1 WHERE id=%s", (r["target_id"],))
            affected = [x["user_id"] for x in db.all("SELECT DISTINCT user_id FROM answers WHERE post_id=%s", (r["target_id"],))]
        else:
            owner = db.scalar("SELECT user_id FROM answers WHERE id=%s", (r["target_id"],))
            db.execute("UPDATE answers SET is_hidden=1 WHERE id=%s", (r["target_id"],))
            affected = [owner]
        notif.notify(db, owner, "moderation", "A moderator removed one of your contributions for breaking community guidelines.", user["id"])
        db.execute("UPDATE content_reports SET status='removed', reviewed_by=%s, reviewed_at=%s WHERE target_type=%s AND target_id=%s AND status='open'",
                   (user["id"], now(), r["target_type"], r["target_id"]))
        rep.refresh_users_and_boards(db, affected)
    else:
        db.execute("UPDATE content_reports SET status=%s, reviewed_by=%s, reviewed_at=%s WHERE id=%s", (status, user["id"], now(), report_id))
    db.commit()
    return jsonify(ok=True, status=status)
