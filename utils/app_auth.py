from __future__ import annotations

import os
import sqlite3
from functools import wraps
from pathlib import Path

from flask import g, jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from conf import BASE_DIR

DB_PATH = BASE_DIR / "db" / "database.db"
DEFAULT_ADMIN_USERNAME = os.environ.get("SAU_ADMIN_USER", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("SAU_ADMIN_PASSWORD", "admin123")
TOKEN_MAX_AGE = 60 * 60 * 24 * 7


def _secret_key() -> str:
    from conf import SECRET_KEY

    return SECRET_KEY


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(_secret_key(), salt="sau-auth-token")


def create_access_token(user_id: int, username: str) -> str:
    return _serializer().dumps({"user_id": user_id, "username": username})


def verify_access_token(token: str) -> dict | None:
    if not token:
        return None
    try:
        data = _serializer().loads(token, max_age=TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict) or "user_id" not in data:
        return None
    return data


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row[1] for row in rows}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def init_auth_schema() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sys_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        if not _table_exists(conn, "user_info"):
            conn.execute(
                """
                CREATE TABLE user_info (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    type INTEGER NOT NULL,
                    filePath TEXT NOT NULL,
                    userName TEXT NOT NULL,
                    status INTEGER DEFAULT 0,
                    owner_id INTEGER
                )
                """
            )
        else:
            user_info_cols = _table_columns(conn, "user_info")
            if "owner_id" not in user_info_cols:
                conn.execute("ALTER TABLE user_info ADD COLUMN owner_id INTEGER")
                conn.execute("UPDATE user_info SET owner_id = 1 WHERE owner_id IS NULL")

        user_info_cols = _table_columns(conn, "user_info")
        if "profile_dir" not in user_info_cols:
            conn.execute("ALTER TABLE user_info ADD COLUMN profile_dir TEXT")
        if "profile_bound_at" not in user_info_cols:
            conn.execute("ALTER TABLE user_info ADD COLUMN profile_bound_at TEXT")

        if not _table_exists(conn, "file_records"):
            conn.execute(
                """
                CREATE TABLE file_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    filesize REAL,
                    upload_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                    file_path TEXT,
                    owner_id INTEGER
                )
                """
            )
        else:
            file_cols = _table_columns(conn, "file_records")
            if "owner_id" not in file_cols:
                conn.execute("ALTER TABLE file_records ADD COLUMN owner_id INTEGER")
                conn.execute("UPDATE file_records SET owner_id = 1 WHERE owner_id IS NULL")

        admin = conn.execute(
            "SELECT id FROM sys_users WHERE username = ?",
            (DEFAULT_ADMIN_USERNAME,),
        ).fetchone()
        if not admin:
            conn.execute(
                "INSERT INTO sys_users (username, password_hash) VALUES (?, ?)",
                (
                    DEFAULT_ADMIN_USERNAME,
                    generate_password_hash(DEFAULT_ADMIN_PASSWORD),
                ),
            )
        conn.commit()


def get_user_by_username(username: str) -> sqlite3.Row | None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT * FROM sys_users WHERE username = ?",
            (username.strip(),),
        ).fetchone()


def create_user(username: str, password: str) -> int:
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            "INSERT INTO sys_users (username, password_hash) VALUES (?, ?)",
            (username.strip(), generate_password_hash(password)),
        )
        conn.commit()
        return int(cursor.lastrowid)


def authenticate_user(username: str, password: str) -> dict | None:
    user = get_user_by_username(username)
    if not user:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return {"id": user["id"], "username": user["username"]}


def extract_token_from_request() -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip() or None
    query_token = request.args.get("token")
    if query_token:
        return query_token.strip() or None
    return None


def resolve_current_user_id(*, required: bool = True) -> int | None:
    cached = getattr(g, "current_user_id", None)
    if cached is not None:
        return cached

    payload = verify_access_token(extract_token_from_request() or "")
    if not payload:
        if required:
            return None
        return None

    user_id = int(payload["user_id"])
    g.current_user_id = user_id
    g.current_username = payload.get("username", "")
    return user_id


def login_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        user_id = resolve_current_user_id(required=True)
        if user_id is None:
            return jsonify({"code": 401, "msg": "未登录或登录已过期", "data": None}), 401
        return view_func(*args, **kwargs)

    return wrapper


def verify_account_ownership(user_id: int, account_ref) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT id FROM user_info WHERE owner_id = ? AND (id = ? OR filePath = ?)",
            (user_id, str(account_ref), str(account_ref)),
        ).fetchone()
        return row is not None


def verify_accounts_belong_to_user(user_id: int, account_refs: list) -> bool:
    if not account_refs:
        return False
    with sqlite3.connect(DB_PATH) as conn:
        for account_ref in account_refs:
            row = conn.execute(
                "SELECT id FROM user_info WHERE owner_id = ? AND filePath = ?",
                (user_id, str(account_ref)),
            ).fetchone()
            if not row:
                return False
    return True


def verify_files_belong_to_user(user_id: int, filenames: list[str]) -> bool:
    if not filenames:
        return False
    with sqlite3.connect(DB_PATH) as conn:
        for name in filenames:
            basename = Path(str(name)).name
            row = conn.execute(
                "SELECT id FROM file_records WHERE owner_id = ? AND file_path = ?",
                (user_id, basename),
            ).fetchone()
            if not row:
                return False
    return True
