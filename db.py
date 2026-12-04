"""
MySQL access layer (PyMySQL). All queries use parameterised statements (%s placeholders):
user input is never formatted into SQL strings.

    db = get_db()
    row = db.execute("SELECT * FROM users WHERE id = %s", (uid,)).fetchone()
    db.commit()
"""
from datetime import datetime
from pathlib import Path

import pymysql
from flask import current_app, g
from pymysql.cursors import DictCursor

from config import BASE_DIR, Config

SCHEMA_FILE = BASE_DIR / "sql" / "schema.sql"


class Database:
    """Thin wrapper so call sites read like `db.execute(...).fetchone()`."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(sql, params)
        return cur

    def one(self, sql, params=()):
        return self.execute(sql, params).fetchone()

    def all(self, sql, params=()):
        return list(self.execute(sql, params).fetchall())

    def scalar(self, sql, params=()):
        row = self.execute(sql, params).fetchone()
        return next(iter(row.values())) if row else None

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        try:
            self.conn.close()
        except Exception:  # pragma: no cover
            pass


def connect(database=True):
    cfg = current_app.config if current_app else Config.__dict__
    kwargs = dict(
        host=cfg["MYSQL_HOST"], port=int(cfg["MYSQL_PORT"]),
        user=cfg["MYSQL_USER"], password=cfg["MYSQL_PASSWORD"],
        charset="utf8mb4", cursorclass=DictCursor, autocommit=False, connect_timeout=5,
    )
    if database:
        kwargs["database"] = cfg["MYSQL_DATABASE"]
    return Database(pymysql.connect(**kwargs))


def connect_with(app):
    """Connection for background threads (no request context)."""
    with app.app_context():
        return connect()


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        if exc is not None:
            db.rollback()
        db.close()


def _statements(sql_text):
    lines = [ln for ln in sql_text.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def init_db(app):
    """Create tables (idempotent) and seed defaults. Raises a readable error if MySQL is unreachable."""
    with app.app_context():
        try:
            db = connect()
        except pymysql.MySQLError as exc:
            raise SystemExit(
                "\nCould not connect to MySQL: %s\n"
                "  * Is the MySQL server running?\n"
                "  * Did you create the database and user (sql/create_database.sql)?\n"
                "  * Do MYSQL_HOST / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DATABASE in your .env match?\n" % (exc,)
            )
        try:
            for stmt in _statements(SCHEMA_FILE.read_text(encoding="utf-8")):
                db.execute(stmt)
            db.commit()
        finally:
            db.close()


def now():
    """Naive local timestamp used for every DATETIME column (matches the original project)."""
    return datetime.now().replace(microsecond=0)


def fmt_ts(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value) if value is not None else None
