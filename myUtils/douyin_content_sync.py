from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from conf import BASE_DIR
from myUtils.content_mapper_douyin import (
    extract_items_from_payload,
    looks_like_works_list_url,
    map_douyin_item,
)
from utils.app_auth import DB_PATH

DOUYIN_TYPE = 3
MANAGE_URL = "https://creator.douyin.com/creator-micro/content/manage"
# Creator-center login wall may keep manage URL while showing scan/login UI.
LOGIN_WALL_MARKERS = (
    "扫码登录",
    "登录创作者中心",
    "手机号登录",
    "请使用抖音APP扫码",
)
# Clear works-list keys: empty list still counts as a real API hit.
_WORKS_LIST_KEYS = (
    "aweme_list",
    "item_list",
    "post_list",
    "works",
    "list",
)
_sync_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _looks_like_login_wall(url: str, page_text: str = "", page_title: str = "") -> bool:
    """True when manage flow lands on login URL or in-page login wall."""
    url_l = (url or "").lower()
    if "creator.douyin.com" in url_l and "/login" in url_l:
        return True
    haystack = f"{page_title or ''}\n{page_text or ''}"
    return any(marker in haystack for marker in LOGIN_WALL_MARKERS)


def _payload_has_works_list_key(payload: Any) -> bool:
    """True if payload exposes a dedicated works-list key (possibly empty)."""
    if isinstance(payload, list):
        return True
    if not isinstance(payload, dict):
        return False
    for key in _WORKS_LIST_KEYS:
        if key in payload and isinstance(payload[key], list):
            return True
    data = payload.get("data")
    if isinstance(data, (dict, list)):
        return _payload_has_works_list_key(data)
    return False


def _should_count_as_api_hit(payload: Any, extracted_items: list) -> bool:
    """Avoid treating unrelated whitelist JSON as empty-success."""
    if extracted_items:
        return True
    return _payload_has_works_list_key(payload)


def _account_lock(account_id: int) -> threading.Lock:
    with _locks_guard:
        if account_id not in _sync_locks:
            _sync_locks[account_id] = threading.Lock()
        return _sync_locks[account_id]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _update_job(conn: sqlite3.Connection, job_id: int, **fields: Any) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    conn.execute(
        f"UPDATE content_sync_jobs SET {cols} WHERE id=?",
        (*fields.values(), job_id),
    )


def _upsert_works(conn: sqlite3.Connection, owner_id: int, account_id: int, mapped: dict) -> None:
    now = _now()
    conn.execute(
        """
        INSERT INTO content_works (
            owner_id, account_id, platform, platform_item_id,
            title, cover_url, share_url, content_type, publish_time,
            status_code, status_text,
            play_count, like_count, comment_count, share_count, collect_count,
            raw_metrics_json, raw_item_json, last_synced_at, updated_at
        ) VALUES (?, ?, 'douyin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(account_id, platform, platform_item_id) DO UPDATE SET
            title=excluded.title,
            cover_url=excluded.cover_url,
            share_url=excluded.share_url,
            content_type=excluded.content_type,
            publish_time=excluded.publish_time,
            status_code=excluded.status_code,
            status_text=excluded.status_text,
            play_count=excluded.play_count,
            like_count=excluded.like_count,
            comment_count=excluded.comment_count,
            share_count=excluded.share_count,
            collect_count=excluded.collect_count,
            raw_metrics_json=excluded.raw_metrics_json,
            raw_item_json=excluded.raw_item_json,
            last_synced_at=excluded.last_synced_at,
            updated_at=excluded.updated_at
        """,
        (
            owner_id,
            account_id,
            mapped["platform_item_id"],
            mapped.get("title"),
            mapped.get("cover_url"),
            mapped.get("share_url"),
            str(mapped.get("content_type") or "video"),
            mapped.get("publish_time"),
            mapped.get("status_code"),
            mapped.get("status_text"),
            mapped.get("play_count"),
            mapped.get("like_count"),
            mapped.get("comment_count"),
            mapped.get("share_count"),
            mapped.get("collect_count"),
            json.dumps(mapped.get("raw_metrics") or {}, ensure_ascii=False),
            json.dumps(mapped.get("raw_item") or {}, ensure_ascii=False),
            now,
            now,
        ),
    )


def _dedupe_limit(mapped_list: list[dict], limit: int) -> list[dict]:
    """Deduplicate by platform_item_id (preserve order) and cap at limit."""
    seen: set[str] = set()
    unique: list[dict] = []
    for m in mapped_list:
        pid = m["platform_item_id"]
        if pid in seen:
            continue
        seen.add(pid)
        unique.append(m)
        if len(unique) >= limit:
            break
    return unique


def _empty_capture_outcome(hit_api: bool) -> tuple[str, str | None]:
    """
    When capture returns zero items:
    - API hit with empty list → success (account may have no works)
    - no API hit → failed (selector/page likely changed)
    """
    if hit_api:
        return "success", None
    return (
        "failed",
        "未能获取作品列表，平台页面可能已变更或账号暂无作品",
    )


async def _capture_works(cookie_path: str, limit: int) -> tuple[list[dict], bool]:
    from patchright.async_api import async_playwright

    headless_env = os.environ.get("SAU_CONTENT_SYNC_HEADLESS", "1").lower()
    headless = headless_env not in ("0", "false", "no")
    captured: list[dict] = []
    hit_api = False

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless, channel="chromium")
        context = await browser.new_context(storage_state=cookie_path)
        page = await context.new_page()

        async def on_response(resp):
            nonlocal hit_api
            try:
                url = resp.url
                if not looks_like_works_list_url(url):
                    return
                if resp.status != 200:
                    return
                ctype = (resp.headers.get("content-type") or "").lower()
                if "json" not in ctype and "javascript" not in ctype:
                    return
                data = await resp.json()
                items = extract_items_from_payload(data)
                if _should_count_as_api_hit(data, items):
                    hit_api = True
                for it in items:
                    mapped = map_douyin_item(it)
                    if mapped:
                        captured.append(mapped)
            except Exception:
                return

        page.on("response", on_response)
        await page.goto(MANAGE_URL, wait_until="domcontentloaded", timeout=90000)
        await page.wait_for_timeout(5000)
        # 若未命中，尝试滑动/点击「作品」Tab；保持简单：再等一轮 network idle
        try:
            await page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        await page.wait_for_timeout(3000)

        final_url = page.url or ""
        page_title = ""
        page_text = ""
        try:
            page_title = await page.title()
        except Exception:
            pass
        try:
            page_text = await page.inner_text("body")
        except Exception:
            pass
        login_wall = _looks_like_login_wall(final_url, page_text[:8000], page_title)
        await context.close()
        await browser.close()

    if login_wall:
        raise RuntimeError("COOKIE_EXPIRED")

    return _dedupe_limit(captured, limit), hit_api


def run_douyin_content_sync(job_id: int) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        job = conn.execute("SELECT * FROM content_sync_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return
        account_id = int(job["account_id"])
        owner_id = int(job["owner_id"])
        limit = int(job["requested_limit"] or 20)

    lock = _account_lock(account_id)
    if not lock.acquire(blocking=False):
        with sqlite3.connect(DB_PATH) as conn:
            _update_job(
                conn,
                job_id,
                status="failed",
                message="该账号已有同步任务进行中",
                finished_at=_now(),
            )
            conn.commit()
        return

    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            _update_job(conn, job_id, status="running", started_at=_now(), message=None)
            account = conn.execute(
                "SELECT * FROM user_info WHERE id=? AND owner_id=?",
                (account_id, owner_id),
            ).fetchone()
            conn.commit()
            if not account:
                _update_job(conn, job_id, status="failed", message="账号不存在", finished_at=_now())
                conn.commit()
                return
            if int(account["type"]) != DOUYIN_TYPE:
                _update_job(conn, job_id, status="failed", message="仅支持抖音账号", finished_at=_now())
                conn.commit()
                return
            cookie_path = str(account["filePath"])
            if not Path(cookie_path).exists():
                # 兼容相对路径
                alt = BASE_DIR / cookie_path
                if alt.exists():
                    cookie_path = str(alt)
                else:
                    _update_job(conn, job_id, status="failed", message="Cookie 文件不存在", finished_at=_now())
                    conn.commit()
                    return

        try:
            mapped_list, hit_api = asyncio.run(_capture_works(cookie_path, limit))
        except RuntimeError as exc:
            msg = "账号登录已失效，请到账号管理重新扫码" if str(exc) == "COOKIE_EXPIRED" else str(exc)
            with sqlite3.connect(DB_PATH) as conn:
                _update_job(conn, job_id, status="failed", message=msg, finished_at=_now())
                conn.commit()
            return
        except Exception as exc:
            with sqlite3.connect(DB_PATH) as conn:
                _update_job(
                    conn,
                    job_id,
                    status="failed",
                    message=f"同步失败: {exc}",
                    finished_at=_now(),
                )
                conn.commit()
            return

        if not mapped_list:
            status, message = _empty_capture_outcome(hit_api)
            with sqlite3.connect(DB_PATH) as conn:
                _update_job(
                    conn,
                    job_id,
                    status=status,
                    message=message,
                    fetched_count=0,
                    finished_at=_now(),
                )
                conn.commit()
            return

        with sqlite3.connect(DB_PATH) as conn:
            for m in mapped_list:
                _upsert_works(conn, owner_id, account_id, m)
            _update_job(
                conn,
                job_id,
                status="success",
                message=None,
                fetched_count=len(mapped_list),
                finished_at=_now(),
            )
            conn.commit()
    finally:
        lock.release()
