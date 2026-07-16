"""服务器侧：接收本机助手回传的 cookie 并写入账号库。"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from conf import BASE_DIR
from myUtils.login import save_or_update_account


def persist_douyin_cookie_from_agent(
    *,
    owner_id: int,
    account_name: str,
    account_db_id,
    cookie_payload: dict,
) -> str:
    cookie_name = f"{uuid.uuid1()}.json"
    cookie_path = Path(BASE_DIR / "cookiesFile" / cookie_name)
    cookie_path.parent.mkdir(parents=True, exist_ok=True)
    cookie_path.write_text(json.dumps(cookie_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if cookie_path.stat().st_size < 10:
        raise ValueError("cookie 文件为空")

    ok = save_or_update_account(
        platform_type=3,
        cookie_filename=cookie_name,
        account_name=account_name,
        owner_id=owner_id,
        account_db_id=account_db_id,
    )
    if ok is None and account_db_id:
        raise ValueError("账号不存在或无权更新")
    return cookie_name


def persist_cookie_from_agent(
    *,
    platform_type: int,
    owner_id: int,
    account_name: str,
    account_db_id,
    cookie_payload: dict,
) -> str:
    """通用：本机助手回传任意平台 cookie。"""
    cookie_name = f"{uuid.uuid1()}.json"
    cookie_path = Path(BASE_DIR / "cookiesFile" / cookie_name)
    cookie_path.parent.mkdir(parents=True, exist_ok=True)
    cookie_path.write_text(json.dumps(cookie_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if cookie_path.stat().st_size < 10:
        raise ValueError("cookie 文件为空")

    ok = save_or_update_account(
        platform_type=int(platform_type),
        cookie_filename=cookie_name,
        account_name=account_name,
        owner_id=owner_id,
        account_db_id=account_db_id,
    )
    if ok is None and account_db_id:
        raise ValueError("账号不存在或无权更新")
    return cookie_name
