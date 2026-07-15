from __future__ import annotations
import re
from pathlib import Path
from conf import BASE_DIR

PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def profiles_root() -> Path:
    return Path(BASE_DIR) / "cookiesFile" / "chrome_profiles"


def sanitize_profile_dir(name: str) -> str:
    name = (name or "").strip()
    if not PROFILE_NAME_RE.fullmatch(name):
        raise ValueError(f"invalid profile_dir: {name!r}")
    return name


def default_profile_dirname(account_id: int) -> str:
    return f"acc_{int(account_id)}"


def resolve_profile_path(profile_dir: str) -> Path:
    safe = sanitize_profile_dir(profile_dir)
    root = profiles_root().resolve()
    path = (root / safe).resolve()
    if root not in path.parents and path != root:
        # path must be root/safe
        if path.parent != root:
            raise ValueError("profile path escapes root")
    return path


def ensure_profile_dir(profile_dir: str) -> Path:
    path = resolve_profile_path(profile_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def bind_profile_for_account(conn, account_id: int) -> str:
    row = conn.execute(
        "SELECT profile_dir FROM user_info WHERE id=?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"account not found: {account_id}")
    existing = row[0] if not isinstance(row, dict) else row["profile_dir"]
    if existing:
        return sanitize_profile_dir(str(existing))
    dirname = default_profile_dirname(account_id)
    ensure_profile_dir(dirname)
    from datetime import datetime, timezone
    conn.execute(
        "UPDATE user_info SET profile_dir=?, profile_bound_at=? WHERE id=?",
        (dirname, datetime.now(timezone.utc).isoformat(), account_id),
    )
    conn.commit()
    return dirname
