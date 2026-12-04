"""
Farmer reputation: an append-only ledger (reputation_events) is the single source of truth.

Points (see README "Reputation rules"):
  accepted_solution  +10  the question's author accepts your answer
  helpful_answer      +5  another farmer marks your answer helpful
  helpful_reply       +2  another farmer marks your reply (a contribution inside an answer thread) helpful
Posting questions earns nothing.

Fraud resistance
  * no self-vote and no self-accept (enforced by the API, and again here)
  * one vote per farmer per answer (UNIQUE key) and one ledger row per (type, answer, actor)
  * contributions under REP_MIN_BODY_CHARS earn no points
  * votes from accounts younger than REP_MIN_VOTER_AGE_HOURS earn no points (default 0 for demos; use 24 in production)
  * at most REP_PAIR_CAP scoring events of one type between the same two farmers
  * at most REP_DAILY_VOTE_POINT_CAP points per farmer per day from votes
  * un-voting / un-accepting deletes the ledger row, so vote-toggling cannot farm points
  * hidden (moderated) answers stop counting
Capped events are still recorded with points=0 and a note, so the farmer's own action stays consistent.
"""
from datetime import datetime, timedelta

from db import now

LEVELS = {
    "bronze":   {"label": "Bronze",   "title": "New Contributor",    "min_points": 0,   "min_accepted": 0,  "min_helped": 0},
    "silver":   {"label": "Silver",   "title": "Active Helper",      "min_points": 50,  "min_accepted": 1,  "min_helped": 1},
    "gold":     {"label": "Gold",     "title": "Experienced Helper", "min_points": 200, "min_accepted": 5,  "min_helped": 3},
    "platinum": {"label": "Platinum", "title": "Community Expert",   "min_points": 500, "min_accepted": 15, "min_helped": 8},
}
LEVEL_ORDER = ["bronze", "silver", "gold", "platinum"]


def level_for(points, accepted, helped):
    """Highest level whose points AND quality requirements (accepted solutions, distinct farmers helped) are met."""
    result = "bronze"
    for key in LEVEL_ORDER:
        r = LEVELS[key]
        if points >= r["min_points"] and accepted >= r["min_accepted"] and helped >= r["min_helped"]:
            result = key
    return result


def next_level(level):
    i = LEVEL_ORDER.index(level)
    return LEVEL_ORDER[i + 1] if i + 1 < len(LEVEL_ORDER) else None


# ---------------------------------------------------------------- awarding
def _insert(db, user_id, actor_id, etype, points, note, post_id, answer_id):
    db.execute(
        "INSERT IGNORE INTO reputation_events(user_id, actor_id, event_type, points, note, post_id, answer_id, created_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (user_id, actor_id, etype, points, note, post_id, answer_id, now()))


def _pair_count(db, user_id, actor_id, etype):
    return db.scalar("SELECT COUNT(*) FROM reputation_events WHERE user_id=%s AND actor_id=%s AND event_type=%s AND points>0",
                     (user_id, actor_id, etype))


def award_accept(db, cfg, answer, post_id, actor_id):
    """Answer author gets points when the post author accepts. Returns points awarded."""
    if answer["user_id"] == actor_id:
        return 0
    points, note = cfg["REP_ACCEPTED_POINTS"], None
    if len(answer["body"].strip()) < cfg["REP_MIN_BODY_CHARS"]:
        points, note = 0, "too_short"
    elif _pair_count(db, answer["user_id"], actor_id, "accepted_solution") >= cfg["REP_PAIR_CAP"]:
        points, note = 0, "pair_cap"
    _insert(db, answer["user_id"], actor_id, "accepted_solution", points, note, post_id, answer["id"])
    return points


def award_vote(db, cfg, answer, post_id, voter):
    """Author of the answer/reply gets points for a helpful vote. Returns points awarded."""
    if answer["user_id"] == voter["id"]:
        return 0
    is_reply = answer["parent_id"] is not None
    etype = "helpful_reply" if is_reply else "helpful_answer"
    points = cfg["REP_HELPFUL_REPLY_POINTS"] if is_reply else cfg["REP_HELPFUL_ANSWER_POINTS"]
    note = None
    min_age = cfg["REP_MIN_VOTER_AGE_HOURS"]
    if len(answer["body"].strip()) < cfg["REP_MIN_BODY_CHARS"]:
        points, note = 0, "too_short"
    elif min_age and voter["created_at"] > now() - timedelta(hours=min_age):
        points, note = 0, "new_account"
    elif _pair_count(db, answer["user_id"], voter["id"], etype) >= cfg["REP_PAIR_CAP"]:
        points, note = 0, "pair_cap"
    else:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        day_total = db.scalar("SELECT COALESCE(SUM(points),0) FROM reputation_events WHERE user_id=%s "
                              "AND event_type IN ('helpful_answer','helpful_reply') AND created_at >= %s",
                              (answer["user_id"], today))
        if day_total + points > cfg["REP_DAILY_VOTE_POINT_CAP"]:
            points, note = 0, "daily_cap"
    _insert(db, answer["user_id"], voter["id"], etype, points, note, post_id, answer["id"])
    return points


def void_vote(db, answer_id, voter_id):
    db.execute("DELETE FROM reputation_events WHERE answer_id=%s AND actor_id=%s AND event_type IN ('helpful_answer','helpful_reply')",
               (answer_id, voter_id))


def void_accept(db, answer_id):
    db.execute("DELETE FROM reputation_events WHERE answer_id=%s AND event_type='accepted_solution'", (answer_id,))


# ---------------------------------------------------------------- derived totals
def refresh_user(db, user_id):
    total = db.scalar("SELECT COALESCE(SUM(e.points),0) FROM reputation_events e JOIN answers a ON a.id=e.answer_id "
                      "WHERE e.user_id=%s AND a.is_hidden=0", (user_id,))
    accepted = db.scalar("SELECT COUNT(*) FROM accepted_solutions s JOIN answers a ON a.id=s.answer_id "
                         "WHERE a.user_id=%s AND a.is_hidden=0", (user_id,))
    helped = db.scalar("SELECT COUNT(DISTINCT s.accepted_by) FROM accepted_solutions s JOIN answers a ON a.id=s.answer_id "
                       "WHERE a.user_id=%s AND a.is_hidden=0", (user_id,))
    helpful = db.scalar("SELECT COUNT(DISTINCT v.answer_id) FROM answer_votes v JOIN answers a ON a.id=v.answer_id "
                        "WHERE a.user_id=%s AND a.is_hidden=0", (user_id,))
    answered = db.scalar("SELECT COUNT(DISTINCT a.post_id) FROM answers a JOIN posts p ON p.id=a.post_id "
                         "WHERE a.user_id=%s AND a.parent_id IS NULL AND a.is_hidden=0 AND a.is_deleted=0 AND p.user_id<>a.user_id",
                         (user_id,))
    lvl = level_for(int(total), int(accepted), int(helped))
    db.execute(
        "INSERT INTO farmer_reputation(user_id,total_points,accepted_count,helpful_count,answers_count,farmers_helped,level,updated_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE total_points=VALUES(total_points), "
        "accepted_count=VALUES(accepted_count), helpful_count=VALUES(helpful_count), answers_count=VALUES(answers_count), "
        "farmers_helped=VALUES(farmers_helped), level=VALUES(level), updated_at=VALUES(updated_at)",
        (user_id, total, accepted, helpful, answered, helped, lvl, now()))


def get_reputation(db, user_id):
    row = db.one("SELECT * FROM farmer_reputation WHERE user_id=%s", (user_id,))
    return row or {"user_id": user_id, "total_points": 0, "accepted_count": 0, "helpful_count": 0,
                   "answers_count": 0, "farmers_helped": 0, "level": "bronze"}


# ---------------------------------------------------------------- leaderboards
def period_bounds(period, ref=None):
    ref = ref or datetime.now()
    if period == "weekly":
        start = (ref - timedelta(days=ref.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        iso = start.isocalendar()
        return start, f"{iso[0]}-W{iso[1]:02d}"
    if period == "monthly":
        return ref.replace(day=1, hour=0, minute=0, second=0, microsecond=0), ref.strftime("%Y-%m")
    return datetime(1970, 1, 1), "all"


def _compute(db, start):
    return db.all(
        "SELECT u.id AS user_id, p.pts AS points, COALESCE(ac.cnt,0) AS accepted, COALESCE(h.cnt,0) AS helpful "
        "FROM users u "
        "JOIN (SELECT e.user_id, SUM(e.points) pts FROM reputation_events e JOIN answers a ON a.id=e.answer_id "
        "      WHERE a.is_hidden=0 AND e.created_at >= %s GROUP BY e.user_id) p ON p.user_id=u.id "
        "LEFT JOIN (SELECT a.user_id, COUNT(*) cnt FROM accepted_solutions s JOIN answers a ON a.id=s.answer_id "
        "      WHERE a.is_hidden=0 AND s.accepted_at >= %s GROUP BY a.user_id) ac ON ac.user_id=u.id "
        "LEFT JOIN (SELECT a.user_id, COUNT(DISTINCT v.answer_id) cnt FROM answer_votes v JOIN answers a ON a.id=v.answer_id "
        "      WHERE a.is_hidden=0 AND v.created_at >= %s GROUP BY a.user_id) h ON h.user_id=u.id "
        "WHERE u.is_active=1 AND p.pts > 0 "
        "ORDER BY points DESC, accepted DESC, helpful DESC, u.id ASC", (start, start, start))


def rebuild_period(db, period):
    start, key = period_bounds(period)
    rows = _compute(db, start)
    db.execute("DELETE FROM leaderboard_records WHERE period_type=%s AND period_key=%s", (period, key))
    ts = now()
    for i, r in enumerate(rows, 1):
        db.execute("INSERT INTO leaderboard_records(period_type,period_key,user_id,rank_pos,points,accepted_count,helpful_count,generated_at) "
                   "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", (period, key, r["user_id"], i, r["points"], r["accepted"], r["helpful"], ts))
    return len(rows)


def rebuild_all(db):
    for p in ("weekly", "monthly", "all_time"):
        rebuild_period(db, p)


def refresh_users_and_boards(db, user_ids):
    for uid in {u for u in user_ids if u}:
        refresh_user(db, uid)
    rebuild_all(db)


def get_leaderboard(db, period, limit=50, viewer_id=None):
    if period not in ("weekly", "monthly", "all_time"):
        period = "weekly"
    _, key = period_bounds(period)
    have = db.scalar("SELECT COUNT(*) FROM leaderboard_records WHERE period_type=%s AND period_key=%s", (period, key))
    if not have:
        rebuild_period(db, period)
        db.commit()
    sql = ("SELECT l.rank_pos, l.points, l.accepted_count, l.helpful_count, u.id AS user_id, u.name, u.village, u.district, u.state, "
           "u.avatar_path, COALESCE(r.level,'bronze') AS level FROM leaderboard_records l JOIN users u ON u.id=l.user_id "
           "LEFT JOIN farmer_reputation r ON r.user_id=u.id WHERE l.period_type=%s AND l.period_key=%s ")
    rows = db.all(sql + "ORDER BY l.rank_pos LIMIT %s", (period, key, limit))
    me = None
    if viewer_id:
        me = db.one(sql + "AND l.user_id=%s", (period, key, viewer_id))
    return {"period": period, "period_key": key, "entries": rows, "me": me}
