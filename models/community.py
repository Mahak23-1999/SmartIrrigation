"""Community queries: categories, posts, images, answers, votes, accepted solutions, reports."""
from db import fmt_ts, now

SORTS = {
    "activity": "p.last_activity_at DESC, p.id DESC",
    "newest": "p.created_at DESC, p.id DESC",
    "helpful": "helpful_total DESC, p.last_activity_at DESC, p.id DESC",
    "unanswered": "p.created_at DESC, p.id DESC",
}
REPORT_REASONS = ["inappropriate", "misleading", "spam", "unsafe_advice", "other"]


def like(term):
    """Escape LIKE wildcards in user input (value is still passed as a bound parameter)."""
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def categories(db):
    return db.all("SELECT id, slug, name, icon FROM categories ORDER BY sort_order")


# ---------------------------------------------------------------- feed
POST_SELECT = (
    "SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.icon AS category_icon, "
    "u.name AS author_name, u.avatar_path AS author_avatar, COALESCE(r.level,'bronze') AS author_level, "
    "(SELECT COUNT(*) FROM answers a WHERE a.post_id=p.id AND a.parent_id IS NULL AND a.is_hidden=0 AND a.is_deleted=0) AS answer_count, "
    "(SELECT COUNT(*) FROM answer_votes v JOIN answers a2 ON a2.id=v.answer_id WHERE a2.post_id=p.id AND a2.is_hidden=0) AS helpful_total, "
    "(SELECT filename FROM post_images i WHERE i.post_id=p.id ORDER BY i.position LIMIT 1) AS cover_image, "
    "(SELECT COUNT(*) FROM post_images i WHERE i.post_id=p.id) AS image_count "
    "FROM posts p JOIN users u ON u.id=p.user_id JOIN categories c ON c.id=p.category_id "
    "LEFT JOIN farmer_reputation r ON r.user_id=p.user_id "
)


def _where(f):
    where, params = ["p.is_hidden=0", "p.deleted_at IS NULL"], []
    for term in (f.get("q") or "").split()[:6]:
        where.append("(p.title LIKE %s OR p.body LIKE %s OR p.crop LIKE %s)")
        params += [like(term)] * 3
    if f.get("crop"):
        where.append("p.crop = %s"); params.append(f["crop"])
    if f.get("category"):
        where.append("c.slug = %s"); params.append(f["category"])
    if f.get("state"):
        where.append("p.state = %s"); params.append(f["state"])
    if f.get("district"):
        where.append("p.district = %s"); params.append(f["district"])
    if f.get("status") == "solved":
        where.append("p.status = 'solved'")
    elif f.get("status") == "open":
        where.append("p.status = 'open'")
    if f.get("status") == "unanswered" or f.get("sort") == "unanswered":
        where.append("NOT EXISTS (SELECT 1 FROM answers a WHERE a.post_id=p.id AND a.is_hidden=0 AND a.is_deleted=0)")
    if f.get("user_id"):
        where.append("p.user_id = %s"); params.append(f["user_id"])
    return " AND ".join(where), params


def list_posts(db, f, page=1, per_page=10):
    where, params = _where(f)
    total = db.scalar("SELECT COUNT(*) FROM posts p JOIN categories c ON c.id=p.category_id WHERE " + where, params)
    order = SORTS.get(f.get("sort"), SORTS["activity"])
    rows = db.all(POST_SELECT + "WHERE " + where + " ORDER BY " + order + " LIMIT %s OFFSET %s",
                  params + [per_page, (page - 1) * per_page])
    return rows, total


def facets(db):
    return {
        "categories": db.all("SELECT c.slug, c.name, c.icon, COUNT(p.id) AS n FROM categories c LEFT JOIN posts p "
                             "ON p.category_id=c.id AND p.is_hidden=0 AND p.deleted_at IS NULL GROUP BY c.id ORDER BY c.sort_order"),
        "crops": [r["crop"] for r in db.all("SELECT crop, COUNT(*) n FROM posts WHERE is_hidden=0 AND deleted_at IS NULL "
                                            "GROUP BY crop ORDER BY n DESC, crop LIMIT 40")],
        "states": [r["state"] for r in db.all("SELECT DISTINCT state FROM posts WHERE state IS NOT NULL AND state<>'' "
                                              "AND is_hidden=0 AND deleted_at IS NULL ORDER BY state")],
        "districts": [r["district"] for r in db.all("SELECT DISTINCT district FROM posts WHERE district IS NOT NULL AND district<>'' "
                                                    "AND is_hidden=0 AND deleted_at IS NULL ORDER BY district LIMIT 200")],
    }


def community_stats(db):
    return {
        "farmers": db.scalar("SELECT COUNT(*) FROM users WHERE is_active=1"),
        "problems": db.scalar("SELECT COUNT(*) FROM posts WHERE is_hidden=0 AND deleted_at IS NULL"),
        "solved": db.scalar("SELECT COUNT(*) FROM posts WHERE status='solved' AND is_hidden=0 AND deleted_at IS NULL"),
    }


# ---------------------------------------------------------------- posts
def get_post(db, post_id):
    return db.one(POST_SELECT + "WHERE p.id=%s", (post_id,))


def images_for(db, post_ids):
    if not post_ids:
        return {}
    marks = ",".join(["%s"] * len(post_ids))
    out = {}
    for r in db.all(f"SELECT * FROM post_images WHERE post_id IN ({marks}) ORDER BY position, id", list(post_ids)):
        out.setdefault(r["post_id"], []).append(r)
    return out


def create_post(db, user_id, d):
    ts = now()
    cur = db.execute(
        "INSERT INTO posts(user_id, category_id, title, body, crop, village, district, state, growth_stage, started_on, "
        "status, last_activity_at, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'open',%s,%s,%s)",
        (user_id, d["category_id"], d["title"], d["body"], d["crop"], d["village"], d["district"], d["state"],
         d["growth_stage"], d["started_on"], ts, ts, ts))
    return cur.lastrowid


def update_post(db, post_id, d):
    db.execute("UPDATE posts SET category_id=%s, title=%s, body=%s, crop=%s, village=%s, district=%s, state=%s, "
               "growth_stage=%s, started_on=%s, updated_at=%s, last_activity_at=%s WHERE id=%s",
               (d["category_id"], d["title"], d["body"], d["crop"], d["village"], d["district"], d["state"],
                d["growth_stage"], d["started_on"], now(), now(), post_id))


def add_image(db, post_id, filename, position):
    db.execute("INSERT INTO post_images(post_id, filename, position, created_at) VALUES (%s,%s,%s,%s)",
               (post_id, filename, position, now()))


def touch(db, post_id):
    db.execute("UPDATE posts SET last_activity_at=%s WHERE id=%s", (now(), post_id))


# ---------------------------------------------------------------- answers
def answers_for(db, post_id, viewer_id):
    rows = db.all(
        "SELECT a.*, u.name AS author_name, u.avatar_path AS author_avatar, u.district AS author_district, u.state AS author_state, "
        "COALESCE(r.level,'bronze') AS author_level, "
        "(SELECT COUNT(*) FROM answer_votes v WHERE v.answer_id=a.id) AS helpful_count, "
        "EXISTS(SELECT 1 FROM answer_votes v WHERE v.answer_id=a.id AND v.user_id=%s) AS viewer_voted, "
        "(SELECT 1 FROM accepted_solutions s WHERE s.answer_id=a.id) AS is_accepted, "
        "ru.name AS reply_to_name "
        "FROM answers a JOIN users u ON u.id=a.user_id LEFT JOIN farmer_reputation r ON r.user_id=a.user_id "
        "LEFT JOIN users ru ON ru.id=a.reply_to_user_id "
        "WHERE a.post_id=%s AND a.is_hidden=0 ORDER BY a.created_at, a.id", (viewer_id or 0, post_id))
    top = [a for a in rows if a["parent_id"] is None]
    for a in top:
        a["replies"] = [r for r in rows if r["parent_id"] == a["id"]]
    top.sort(key=lambda a: (not a["is_accepted"], -a["helpful_count"], a["created_at"]))
    return top


def get_answer(db, answer_id):
    return db.one("SELECT a.*, p.user_id AS post_owner_id, p.is_hidden AS post_hidden, p.deleted_at AS post_deleted "
                  "FROM answers a JOIN posts p ON p.id=a.post_id WHERE a.id=%s", (answer_id,))


def helpful_count(db, answer_id):
    return db.scalar("SELECT COUNT(*) FROM answer_votes WHERE answer_id=%s", (answer_id,))


def accepted_for(db, post_id):
    return db.one("SELECT * FROM accepted_solutions WHERE post_id=%s", (post_id,))


# ---------------------------------------------------------------- profile contributions
def user_answers(db, user_id, limit=20):
    rows = db.all(
        "SELECT a.id, a.post_id, a.body, a.created_at, a.parent_id, p.title AS post_title, "
        "(SELECT COUNT(*) FROM answer_votes v WHERE v.answer_id=a.id) AS helpful_count, "
        "(SELECT 1 FROM accepted_solutions s WHERE s.answer_id=a.id) AS is_accepted "
        "FROM answers a JOIN posts p ON p.id=a.post_id WHERE a.user_id=%s AND a.is_hidden=0 AND a.is_deleted=0 "
        "AND p.is_hidden=0 AND p.deleted_at IS NULL ORDER BY a.created_at DESC LIMIT %s", (user_id, limit))
    return rows


# ---------------------------------------------------------------- reports
def report_counts(db):
    return db.scalar("SELECT COUNT(*) FROM content_reports WHERE status='open'")


def open_reports(db):
    rows = db.all("SELECT r.*, u.name AS reporter_name FROM content_reports r JOIN users u ON u.id=r.reporter_id "
                  "WHERE r.status='open' ORDER BY r.created_at")
    for r in rows:
        if r["target_type"] == "post":
            t = db.one("SELECT p.id, p.title AS text, p.user_id, u.name AS author FROM posts p JOIN users u ON u.id=p.user_id WHERE p.id=%s", (r["target_id"],))
            r["post_id"] = r["target_id"]
        else:
            t = db.one("SELECT a.id, a.body AS text, a.user_id, a.post_id, u.name AS author FROM answers a JOIN users u ON u.id=a.user_id WHERE a.id=%s", (r["target_id"],))
            r["post_id"] = t["post_id"] if t else None
        r["target"] = t
        r["created_at"] = fmt_ts(r["created_at"])
    return rows
