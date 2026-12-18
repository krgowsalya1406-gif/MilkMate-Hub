"""MySQL access for MilkMate.

Connection details come from environment variables (or a local .env file),
never from the code. See .env.example.
"""
import os
import re
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from flask import g

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _settings():
    name = os.getenv("DB_NAME", "milkmate")
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise RuntimeError("DB_NAME may only contain letters, digits and underscore.")
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "database": name,
    }


def connect(with_database=True):
    cfg = _settings()
    if not with_database:
        cfg.pop("database")
    return mysql.connector.connect(charset="utf8mb4", autocommit=False, **cfg)


def init_schema():
    """Create the database and all tables if they do not exist yet."""
    name = _settings()["database"]
    conn = connect(with_database=False)
    try:
        cur = conn.cursor()
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS `{name}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        cur.execute(f"USE `{name}`")
        sql = (BASE_DIR / "schema.sql").read_text(encoding="utf-8")
        # Drop comment lines, then run statement by statement.
        sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        for statement in sql.split(";"):
            if statement.strip():
                cur.execute(statement)
        conn.commit()
    finally:
        conn.close()


# ---- per-request helpers -------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def query_all(sql, params=()):
    cur = get_db().cursor(dictionary=True)
    try:
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        cur.close()


def query_one(sql, params=()):
    rows = query_all(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    """Run INSERT/UPDATE/DELETE, commit, return (last_insert_id, rows_affected)."""
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(sql, params)
        conn.commit()
        return cur.lastrowid, cur.rowcount
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
