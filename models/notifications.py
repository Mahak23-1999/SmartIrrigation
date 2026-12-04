"""Notifications (in-app). Never notifies a user about their own action."""
from db import fmt_ts, now


def notify(db, user_id, ntype, message, actor_id=None, post_id=None, answer_id=None):
    if user_id is None or user_id == actor_id:
        return
    db.execute("INSERT INTO notifications(user_id, actor_id, type, post_id, answer_id, message, is_read, created_at) "
               "VALUES (%s,%s,%s,%s,%s,%s,0,%s)", (user_id, actor_id, ntype, post_id, answer_id, message[:255], now()))


def unread_count(db, user_id):
    return db.scalar("SELECT COUNT(*) FROM notifications WHERE user_id=%s AND is_read=0", (user_id,)) or 0


def list_for(db, user_id, limit=50):
    rows = db.all("SELECT * FROM notifications WHERE user_id=%s ORDER BY id DESC LIMIT %s", (user_id, limit))
    for r in rows:
        r["created_at"] = fmt_ts(r["created_at"])
    return rows


def mark_read(db, user_id, ids=None):
    if ids:
        marks = ",".join(["%s"] * len(ids))
        db.execute(f"UPDATE notifications SET is_read=1 WHERE user_id=%s AND id IN ({marks})", (user_id, *ids))
    else:
        db.execute("UPDATE notifications SET is_read=1 WHERE user_id=%s", (user_id,))
