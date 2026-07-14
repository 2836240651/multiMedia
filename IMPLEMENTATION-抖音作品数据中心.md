# 抖音作品数据中心 Implementation Plan（完整实施包）

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans`，按 Task 逐步执行。Steps 使用 checkbox（`- [ ]`）跟踪。

**Goal:** 绑定抖音账号可手动同步「最近 20 条作品 + 完整基础指标」，在新导航「作品中心」展示。

**Architecture:** Playwright + Cookie 打开抖音创作者中心 → 拦截作品列表 API → 归一化 upsert SQLite；Flask 提供 sync/job/list；Vue 轮询任务并展示。

**Tech Stack:** Flask、SQLite、`patchright`、Vue3 + Element Plus、现有 `login_required`

**关联文档:**
- `PRD-抖音作品数据中心.md`
- `TECH-DESIGN-抖音作品数据中心.md`

## Global Constraints

- 仅抖音（`user_info.type = 3`）；手动同步；默认 `limit=20` 且服务端 cap≤20
- 不做评论详情、定时同步、其他平台
- 禁止提交真实 Cookie / 未脱敏平台响应
- 所有读写按 `owner_id` 隔离；同步与 upload 主路径分离
- 同步失败不删除该账号已有 `content_works`
- 指标未知用 `NULL`，确认 0 用 `0`
- API 响应形如现有后端：`{"code": 200|4xx|5xx, "msg": "...", "data": ...}`（前端 `request.js` 认 `code === 200`）
- DB：`utils/app_auth.DB_PATH` → `db/database.db`

---

## File Map

| 文件 | 职责 |
|------|------|
| `utils/content_schema.py` | 建表 |
| `myUtils/content_mapper_douyin.py` | JSON → 本地字段 |
| `myUtils/douyin_content_sync.py` | 浏览器同步 + upsert + 更新 job |
| `sau_backend.py` | 启动 init + 三个路由 |
| `tests/fixtures/douyin_content_list_sample.json` | 脱敏 fixture |
| `tests/test_content_mapper_douyin.py` | mapper 单测 |
| `tests/test_content_schema.py` | schema 冒烟 |
| `sau_frontend/src/api/content.js` | 前端 API |
| `sau_frontend/src/views/ContentWorks.vue` | 作品中心页 |
| `sau_frontend/src/router/index.js` | 路由 |
| `sau_frontend/src/App.vue` | 导航 |

---

### Task 1: Schema 初始化

**Files:**
- Create: `utils/content_schema.py`
- Create: `tests/test_content_schema.py`
- Modify: `sau_backend.py`（在 `init_auth_schema()` 旁调用）

**Interfaces:**
- Produces: `init_content_schema() -> None`

- [ ] **Step 1: 写失败测试**

创建 `tests/test_content_schema.py`：

```python
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import content_schema


class TestContentSchema(unittest.TestCase):
    def test_init_creates_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "database.db"
            with patch.object(content_schema, "DB_PATH", db):
                content_schema.init_content_schema()
            with sqlite3.connect(db) as conn:
                names = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
            self.assertIn("content_works", names)
            self.assertIn("content_sync_jobs", names)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测确认失败**

```bash
cd d:\multiPlaformUpLoad\social-auto-upload
.\.venv\Scripts\python.exe -m pytest tests/test_content_schema.py -v
```

Expected: `ModuleNotFoundError` 或 import 失败（文件尚不存在）

- [ ] **Step 3: 实现 schema**

创建 `utils/content_schema.py`：

```python
from __future__ import annotations

import sqlite3

from utils.app_auth import DB_PATH


def init_content_schema() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_works (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                account_id INTEGER NOT NULL,
                platform TEXT NOT NULL DEFAULT 'douyin',
                platform_item_id TEXT NOT NULL,
                title TEXT,
                cover_url TEXT,
                share_url TEXT,
                content_type TEXT,
                publish_time DATETIME,
                status_code TEXT,
                status_text TEXT,
                play_count INTEGER,
                like_count INTEGER,
                comment_count INTEGER,
                share_count INTEGER,
                collect_count INTEGER,
                raw_metrics_json TEXT,
                raw_item_json TEXT,
                last_synced_at DATETIME,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_id, platform, platform_item_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_works_owner_account
            ON content_works(owner_id, account_id, publish_time DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_works_owner_synced
            ON content_works(owner_id, last_synced_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_sync_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                account_id INTEGER NOT NULL,
                platform TEXT NOT NULL DEFAULT 'douyin',
                status TEXT NOT NULL,
                message TEXT,
                requested_limit INTEGER DEFAULT 20,
                fetched_count INTEGER DEFAULT 0,
                started_at DATETIME,
                finished_at DATETIME,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_sync_jobs_account
            ON content_sync_jobs(account_id, created_at DESC)
            """
        )
        conn.commit()
```

- [ ] **Step 4: 在后端启动时调用**

在 `sau_backend.py` 中：

```python
from utils.content_schema import init_content_schema
# 已有：init_auth_schema()
init_auth_schema()
init_content_schema()
```

- [ ] **Step 5: 跑测通过**

```bash
.\.venv\Scripts\python.exe -m pytest tests/test_content_schema.py -v
```

Expected: PASS

- [ ] **Step 6: Commit**（仅当用户要求提交时再执行）

```bash
git add utils/content_schema.py tests/test_content_schema.py sau_backend.py
git commit -m "feat: add content_works and content_sync_jobs schema"
```

---

### Task 2: Douyin Mapper + Fixture

**Files:**
- Create: `tests/fixtures/douyin_content_list_sample.json`
- Create: `myUtils/content_mapper_douyin.py`
- Create: `tests/test_content_mapper_douyin.py`

**Interfaces:**
- Produces:
  - `extract_items_from_payload(payload: Any) -> list[dict]`
  - `map_douyin_item(raw: dict) -> dict | None`  
    返回 dict 键：`platform_item_id, title, cover_url, share_url, content_type, publish_time, status_code, status_text, play_count, like_count, comment_count, share_count, collect_count, raw_metrics, raw_item`
  - `looks_like_works_list_url(url: str) -> bool`

- [ ] **Step 1: 创建脱敏 fixture**

`tests/fixtures/douyin_content_list_sample.json`：

```json
{
  "status_code": 0,
  "aweme_list": [
    {
      "aweme_id": "7123456789012345678",
      "desc": "示例作品标题A",
      "create_time": 1720000000,
      "share_url": "https://www.douyin.com/video/7123456789012345678",
      "video": {
        "cover": { "url_list": ["https://example.com/cover-a.jpg"] }
      },
      "statistics": {
        "play_count": 12000,
        "digg_count": 345,
        "comment_count": 12,
        "share_count": 8,
        "collect_count": 20
      },
      "status": { "private_status": 0, "audit_status": 1 }
    },
    {
      "aweme_id": "7123456789012345679",
      "desc": "示例作品标题B",
      "create_time": 1720001000,
      "share_url": "https://www.douyin.com/video/7123456789012345679",
      "video": {
        "cover": { "url_list": ["https://example.com/cover-b.jpg"] }
      },
      "statistics": {
        "play_count": 0,
        "digg_count": 0,
        "comment_count": 0,
        "share_count": 0,
        "collect_count": 0
      },
      "status": { "private_status": 1, "audit_status": 1 }
    }
  ]
}
```

说明：真实创作者中心字段可能不同；联调后只改 mapper 的取值路径与 fixture，不改表结构。

- [ ] **Step 2: 写失败测试**

`tests/test_content_mapper_douyin.py`：

```python
import json
import unittest
from pathlib import Path

from myUtils.content_mapper_douyin import (
    extract_items_from_payload,
    looks_like_works_list_url,
    map_douyin_item,
)


FIXTURE = Path(__file__).parent / "fixtures" / "douyin_content_list_sample.json"


class TestDouyinContentMapper(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_extract_two_items(self):
        items = extract_items_from_payload(self.payload)
        self.assertEqual(len(items), 2)

    def test_map_core_fields(self):
        item = extract_items_from_payload(self.payload)[0]
        mapped = map_douyin_item(item)
        self.assertIsNotNone(mapped)
        self.assertEqual(mapped["platform_item_id"], "7123456789012345678")
        self.assertEqual(mapped["title"], "示例作品标题A")
        self.assertEqual(mapped["play_count"], 12000)
        self.assertEqual(mapped["like_count"], 345)
        self.assertEqual(mapped["comment_count"], 12)
        self.assertEqual(mapped["share_count"], 8)
        self.assertEqual(mapped["collect_count"], 20)
        self.assertTrue(str(mapped["publish_time"]).startswith("2024-"))

    def test_url_matcher(self):
        self.assertTrue(
            looks_like_works_list_url(
                "https://creator.douyin.com/aweme/v1/creator/item/list/?count=20"
            )
        )
        self.assertFalse(
            looks_like_works_list_url("https://creator.douyin.com/static/app.js")
        )


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: 跑测确认失败**

```bash
.\.venv\Scripts\python.exe -m pytest tests/test_content_mapper_douyin.py -v
```

Expected: import 失败

- [ ] **Step 4: 实现 mapper**

创建 `myUtils/content_mapper_douyin.py`：

```python
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any


_URL_HINTS = (
    "item/list",
    "aweme/list",
    "content/item",
    "creator/item",
    "post/list",
    "works/list",
    "manage/list",
)


def looks_like_works_list_url(url: str) -> bool:
    u = (url or "").lower()
    if "creator.douyin.com" not in u and "douyin.com" not in u:
        return False
    if any(x in u for x in (".js", ".css", ".png", ".jpg", ".woff", "upload")):
        return False
    return any(h in u for h in _URL_HINTS)


def _dig(d: Any, *paths: str) -> Any:
    """支持 'a.b.c' 路径；多路径取第一个非 None。"""
    for path in paths:
        cur = d
        ok = True
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                ok = False
                break
            cur = cur[part]
        if ok and cur is not None:
            return cur
    return None


def _as_int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _normalize_publish_time(v: Any) -> str | None:
    if v is None or v == "":
        return None
    try:
        n = int(v)
        if n > 10_000_000_000:  # ms
            n = n // 1000
        return datetime.fromtimestamp(n, tz=timezone.utc).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    except (TypeError, ValueError, OSError):
        return str(v)


def _cover_url(raw: dict) -> str | None:
    url_list = _dig(raw, "video.cover.url_list", "cover.url_list", "cover_url_list")
    if isinstance(url_list, list) and url_list:
        return str(url_list[0])
    cover = _dig(raw, "cover", "cover_url", "video.cover_url")
    if isinstance(cover, str):
        return cover
    return None


def _status_fields(raw: dict) -> tuple[str | None, str | None]:
    private = _dig(raw, "status.private_status", "private_status", "visibility_type")
    audit = _dig(raw, "status.audit_status", "audit_status")
    code = None
    if private is not None or audit is not None:
        code = json.dumps({"private_status": private, "audit_status": audit}, ensure_ascii=False)
    text_parts = []
    if private in (1, "1", True):
        text_parts.append("私密")
    elif private in (0, "0", False):
        text_parts.append("公开")
    if audit is not None:
        text_parts.append(f"审核:{audit}")
    text = " / ".join(text_parts) if text_parts else None
    return code, text


def extract_items_from_payload(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []
    for key in (
        "aweme_list",
        "item_list",
        "list",
        "works",
        "post_list",
        "data",
    ):
        val = payload.get(key)
        if isinstance(val, list) and val and isinstance(val[0], dict):
            # data 可能是 { list: [...] }
            if key == "data" and "aweme_id" not in val[0] and "item_id" not in val[0]:
                nested = extract_items_from_payload(val[0] if len(val) == 1 else {"list": val})
                if nested:
                    return nested
                continue
            return [x for x in val if isinstance(x, dict)]
        if isinstance(val, dict):
            nested = extract_items_from_payload(val)
            if nested:
                return nested
    return []


def map_douyin_item(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    item_id = _dig(raw, "aweme_id", "item_id", "id", "itemId")
    if item_id is None:
        return None
    stats = raw.get("statistics") if isinstance(raw.get("statistics"), dict) else {}
    play = _as_int(_dig(raw, "statistics.play_count", "play_count", "view_count") or stats.get("play_count"))
    like = _as_int(_dig(raw, "statistics.digg_count", "digg_count", "like_count") or stats.get("digg_count"))
    comment = _as_int(_dig(raw, "statistics.comment_count", "comment_count") or stats.get("comment_count"))
    share = _as_int(_dig(raw, "statistics.share_count", "share_count", "forward_count") or stats.get("share_count"))
    collect = _as_int(_dig(raw, "statistics.collect_count", "collect_count", "favorite_count") or stats.get("collect_count"))
    status_code, status_text = _status_fields(raw)
    known = {
        "play_count",
        "digg_count",
        "like_count",
        "comment_count",
        "share_count",
        "collect_count",
        "favorite_count",
        "forward_count",
        "view_count",
    }
    extra = {k: v for k, v in {**(stats or {}), **{kk: raw.get(kk) for kk in known if kk in raw}}.items() if k not in {
        "play_count", "digg_count", "comment_count", "share_count", "collect_count"
    }}
    return {
        "platform_item_id": str(item_id),
        "title": _dig(raw, "desc", "title", "content_title") or "",
        "cover_url": _cover_url(raw),
        "share_url": _dig(raw, "share_url", "share_info.share_url"),
        "content_type": _dig(raw, "aweme_type", "media_type", "content_type") or "video",
        "publish_time": _normalize_publish_time(_dig(raw, "create_time", "publish_time", "createTime")),
        "status_code": status_code,
        "status_text": status_text,
        "play_count": play,
        "like_count": like,
        "comment_count": comment,
        "share_count": share,
        "collect_count": collect,
        "raw_metrics": extra,
        "raw_item": raw,
    }
```

- [ ] **Step 5: 跑测通过**

```bash
.\.venv\Scripts\python.exe -m pytest tests/test_content_mapper_douyin.py -v
```

Expected: PASS

- [ ] **Step 6: Commit**（用户要求时）

```bash
git add myUtils/content_mapper_douyin.py tests/fixtures/douyin_content_list_sample.json tests/test_content_mapper_douyin.py
git commit -m "feat: add douyin content list mapper and fixtures"
```

---

### Task 3: Syncer（浏览器拦截 + upsert）

**Files:**
- Create: `myUtils/douyin_content_sync.py`

**Interfaces:**
- Consumes: `map_douyin_item`, `extract_items_from_payload`, `looks_like_works_list_url`, `DB_PATH`
- Produces: `run_douyin_content_sync(job_id: int) -> None`（同步函数，供线程调用；内部读 job 行拿 account/owner/limit）

- [ ] **Step 1: 实现 syncer 骨架（含 upsert / job 状态）**

创建 `myUtils/douyin_content_sync.py`（核心逻辑如下，可按项目习惯微调 import）：

```python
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
_sync_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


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


async def _capture_works(cookie_path: str, limit: int) -> list[dict]:
    from patchright.async_api import async_playwright

    headless_env = os.environ.get("SAU_CONTENT_SYNC_HEADLESS", "1").lower()
    headless = headless_env not in ("0", "false", "no")
    captured: list[dict] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless, channel="chromium")
        context = await browser.new_context(storage_state=cookie_path)
        page = await context.new_page()

        async def on_response(resp):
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
        await context.close()
        await browser.close()

    if "/login" in final_url and "creator.douyin.com" in final_url:
        raise RuntimeError("COOKIE_EXPIRED")

    # 按 platform_item_id 去重，保序
    seen = set()
    unique = []
    for m in captured:
        pid = m["platform_item_id"]
        if pid in seen:
            continue
        seen.add(pid)
        unique.append(m)
        if len(unique) >= limit:
            break
    return unique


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
            mapped_list = asyncio.run(_capture_works(cookie_path, limit))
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
            with sqlite3.connect(DB_PATH) as conn:
                _update_job(
                    conn,
                    job_id,
                    status="failed",
                    message="未能获取作品列表，平台页面可能已变更或账号暂无作品",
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
```

注意：若联调发现「无作品」也被判 failed，可将 `mapped_list == []` 且未跳转 login 的情况改为 `success` + `fetched_count=0`（产品空态友好）。建议：能判定「接口命中但 list 空」→ success；「未命中任何 API」→ failed。实现时可在 `_capture_works` 返回 `(items, hit_api: bool)`。

- [ ] **Step 2: 本地手工冒烟（有 Cookie 时）**

在 Python REPL / 临时脚本创建 job 后调用 `run_douyin_content_sync(job_id)`。不要把抓到的原始响应提交进 git。若 URL 匹配不准，扩展 `_URL_HINTS` 并更新 fixture。

- [ ] **Step 3: Commit**（用户要求时）

```bash
git add myUtils/douyin_content_sync.py
git commit -m "feat: add douyin creator-center content syncer"
```

---

### Task 4: Backend API

**Files:**
- Modify: `sau_backend.py`

**Interfaces:**
- Consumes: `run_douyin_content_sync`, `DB_PATH`, `login_required`, `resolve_current_user_id`
- Produces routes:
  - `POST /content/sync`
  - `GET /content/sync/<int:job_id>`
  - `GET /content/works`

- [ ] **Step 1: 增加 import 与常量**

```python
import json
from myUtils.douyin_content_sync import DOUYIN_TYPE, run_douyin_content_sync
```

（若 `DOUYIN_TYPE` 未导出，则在路由内写 `3`。）

- [ ] **Step 2: 实现 `POST /content/sync`**

```python
@app.route("/content/sync", methods=["POST"])
@login_required
def content_sync():
    data = request.get_json() or {}
    account_id = data.get("account_id")
    limit = int(data.get("limit") or 20)
    limit = max(1, min(limit, 20))
    if not account_id:
        return jsonify({"code": 400, "msg": "account_id 必填", "data": None}), 400

    owner_id = resolve_current_user_id()
    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        conn.row_factory = sqlite3.Row
        acc = conn.execute(
            "SELECT * FROM user_info WHERE id=? AND owner_id=?",
            (account_id, owner_id),
        ).fetchone()
        if not acc:
            return jsonify({"code": 404, "msg": "账号不存在", "data": None}), 404
        if int(acc["type"]) != 3:
            return jsonify({"code": 400, "msg": "仅支持抖音账号", "data": None}), 400
        running = conn.execute(
            """
            SELECT id FROM content_sync_jobs
            WHERE account_id=? AND status IN ('pending','running')
            ORDER BY id DESC LIMIT 1
            """,
            (account_id,),
        ).fetchone()
        if running:
            return jsonify({
                "code": 409,
                "msg": "该账号已有同步任务进行中",
                "data": {"job_id": running["id"]},
            }), 409
        cur = conn.execute(
            """
            INSERT INTO content_sync_jobs
            (owner_id, account_id, platform, status, requested_limit, created_at)
            VALUES (?, ?, 'douyin', 'pending', ?, datetime('now','localtime'))
            """,
            (owner_id, account_id, limit),
        )
        job_id = cur.lastrowid
        conn.commit()

    threading.Thread(target=run_douyin_content_sync, args=(job_id,), daemon=True).start()
    return jsonify({
        "code": 200,
        "msg": "同步任务已创建",
        "data": {"job_id": job_id, "status": "pending"},
    }), 200
```

- [ ] **Step 3: 实现 `GET /content/sync/<job_id>`**

```python
@app.route("/content/sync/<int:job_id>", methods=["GET"])
@login_required
def content_sync_job(job_id: int):
    owner_id = resolve_current_user_id()
    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        conn.row_factory = sqlite3.Row
        job = conn.execute(
            "SELECT * FROM content_sync_jobs WHERE id=? AND owner_id=?",
            (job_id, owner_id),
        ).fetchone()
        if not job:
            return jsonify({"code": 404, "msg": "任务不存在", "data": None}), 404
        data = dict(job)
    return jsonify({"code": 200, "msg": "success", "data": data}), 200
```

- [ ] **Step 4: 实现 `GET /content/works`**

```python
@app.route("/content/works", methods=["GET"])
@login_required
def content_works_list():
    owner_id = resolve_current_user_id()
    account_id = request.args.get("account_id", type=int)
    page = max(1, request.args.get("page", default=1, type=int))
    page_size = min(50, max(1, request.args.get("page_size", default=20, type=int)))
    offset = (page - 1) * page_size

    where = ["owner_id=?", "platform='douyin'"]
    params: list = [owner_id]
    if account_id:
        where.append("account_id=?")
        params.append(account_id)
    where_sql = " AND ".join(where)

    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        conn.row_factory = sqlite3.Row
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM content_works WHERE {where_sql}", params
        ).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT w.*, u.userName AS account_name
            FROM content_works w
            LEFT JOIN user_info u ON u.id = w.account_id
            WHERE {where_sql.replace('owner_id=', 'w.owner_id=').replace('account_id=', 'w.account_id=').replace("platform=", "w.platform=")}
            ORDER BY w.publish_time DESC, w.id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        ).fetchall()
        # 若上面 replace 易错，改用显式 SQL：
        # WHERE w.owner_id=? AND w.platform='douyin' [AND w.account_id=?]

    items = []
    for r in rows:
        d = dict(r)
        for key in ("raw_metrics_json", "raw_item_json"):
            if d.get(key):
                try:
                    d[key.replace("_json", "")] = json.loads(d[key])
                except Exception:
                    d[key.replace("_json", "")] = {}
        items.append(d)

    return jsonify({
        "code": 200,
        "msg": "success",
        "data": {"list": items, "total": total, "page": page, "page_size": page_size},
    }), 200
```

实现时请用**显式 WHERE**（不要依赖脆弱的 replace）：

```sql
WHERE w.owner_id = ?
  AND w.platform = 'douyin'
  AND (? IS NULL OR w.account_id = ?)
```

（SQLite 无绑定 IS NULL 技巧时，用 Python 拼两种 SQL。）

- [ ] **Step 5: 冒烟**

1. 登录拿 token  
2. `POST /content/sync` → job_id  
3. 轮询 `GET /content/sync/<id>`  
4. `GET /content/works`

- [ ] **Step 6: Commit**（用户要求时）

```bash
git add sau_backend.py
git commit -m "feat: add content sync and works list APIs"
```

---

### Task 5: Frontend 作品中心

**Files:**
- Create: `sau_frontend/src/api/content.js`
- Create: `sau_frontend/src/views/ContentWorks.vue`
- Modify: `sau_frontend/src/router/index.js`
- Modify: `sau_frontend/src/App.vue`

**Interfaces:**
- Consumes: `http`（`code===200`）、`accountApi.getAccounts()`、account `type===3` 为抖音

- [ ] **Step 1: API 封装**

`sau_frontend/src/api/content.js`：

```javascript
import { http } from '@/utils/request'

export const contentApi = {
  sync(accountId, limit = 20) {
    return http.post('/content/sync', { account_id: accountId, limit })
  },
  getJob(jobId) {
    return http.get(`/content/sync/${jobId}`)
  },
  listWorks(params = {}) {
    return http.get('/content/works', params)
  }
}
```

- [ ] **Step 2: 路由注册**

在 `sau_frontend/src/router/index.js`：

```javascript
import ContentWorks from '../views/ContentWorks.vue'
// routes 中，publish-center 后增加：
{
  path: '/content-works',
  name: 'ContentWorks',
  component: ContentWorks
},
```

- [ ] **Step 3: 导航增加入口**

在 `sau_frontend/src/App.vue` 的 `el-menu` 中，发布中心后增加：

```vue
<el-menu-item index="/content-works">
  <el-icon><DataBoard /></el-icon>
  <span>作品中心</span>
</el-menu-item>
```

并在 icons import 中加入 `DataBoard`（或 `List` / `Document`，以 Element Plus 实际导出为准）。

- [ ] **Step 4: 实现页面 `ContentWorks.vue`**

关键行为（完整 SFC 实现时遵循现有 `PublishCenter.vue` / `AccountManagement.vue` 风格）：

1. `onMounted`：`accountApi.getAccounts()` → 过滤 `type === 3`
2. Select 绑定 `selectedAccountId`；可选「全部」仅用于列表筛选（同步必须选具体账号）
3. 「同步作品」：`contentApi.sync` → 每 2s `getJob`，直到 `success|failed` 或 120s 超时
4. 表格列：封面、标题、账号、发布时间、播放、点赞、评论、转发、收藏、状态、同步时间、操作（打开 share_url）
5. 行点击或「详情」：Drawer 展示 `raw_metrics` 键值表
6. 数字空值显示 `-`

表格数据来自 `contentApi.listWorks({ account_id, page, page_size: 20 })`。

- [ ] **Step 5: 手工验收**

对照 PRD §7：正常同步、重复同步 upsert、Cookie 失效、账号筛选。

- [ ] **Step 6: Commit**（用户要求时）

```bash
git add sau_frontend/src/api/content.js sau_frontend/src/views/ContentWorks.vue sau_frontend/src/router/index.js sau_frontend/src/App.vue
git commit -m "feat: add Content Works center for douyin metrics"
```

---

### Task 6: 联调收尾

- [x] **Step 1:** 用真实抖音 Cookie 跑通一次；记录命中的 API URL 模式（见下：Cookie 已失效，**未实机验证**完整同步）
- [x] **Step 2:** 回写本文件底部「释放说明」；`TECH-DESIGN` §5.2 **未改**（无有效列表 API 实捕获字段）
- [x] **Step 3:** 跑全部相关单测（含 `test_douyin_content_sync.py`）

```bash
.\.venv\Scripts\python.exe -m pytest tests/test_content_schema.py tests/test_content_mapper_douyin.py tests/test_douyin_content_sync.py -v
```

- [x] **Step 4:** 勾选下方验收清单（能用代码/单测确认的已勾；依赖有效 Cookie 的项标明未实机）

---

## 释放说明（完成后填写）

| 项 | 值 |
|----|----|
| 命中的列表 API URL 模式 | **未实机验证**。尝试：account_id=2（type=3），cookie=`cookiesFile/07ee6202-….json`。`cookie_auth`=False；打开 `creator-micro/content/manage` 页面正文为「扫码登录」墙，未命中 `looks_like_works_list_url` 任一列表 API。可见非列表响应（登录态失效语境）：`/aweme/v1/creator/pc/user/info/`、`/goofy/.../prefetch/creator_content/manage/prefetch.json`、`/passport/web/get_qrcode/` 等。预期匹配器仍为实现常量：含 `item/list`、`aweme/list`、`content/item`、`creator/item`、`post/list`、`works/list`、`manage/list`。 |
| 主要字段路径（id/title/stats） | **未从实捕获校准**；当前以 fixture/`map_douyin_item` 为准：`aweme_id`→id，`desc`→title，`statistics.play_count` / `digg_count` / `comment_count` / `share_count` / `collect_count`，封面 `video.cover.url_list[0]`，时间 `create_time`。TECH-DESIGN §5.2 保持预期别名，待有效 Cookie 后再回写实测路径。 |
| 已知缺字段 | 实机未拿到列表体；实现侧仍依赖启发式 URL + JSON 结构。若创作者中心改用非白名单 URL（如仅 prefetch/其他路径），需扩 matcher。 |
| 「无作品」判定策略 | `hit_api=True` 且空列表 → `success` + `fetched_count=0`；`hit_api=False` → `failed`（文案：未能获取作品列表…）。Cookie 跳转含 `/login` → `failed`（账号登录已失效…）。**注意：** 本次失效表现为页内扫码墙、URL 仍为 manage，**不会**走 `/login` 分支，实际会落到「未命中 API」的 failed——实机复登文案路径待有效失效用例再验。 |
| 手工验收结果 | **未实机验证完整同步/展示。** 单测 8 passed（schema/mapper/sync helpers）。代码核对：导航「作品中心」、type=3 账号筛选、`canSync` 禁用「全部」、upsert 唯一键、owner_id 过滤、Drawer `raw_metrics`。 |

---

## 验收清单（必须全过）

- [ ] Cookie 有效时可同步并展示 ≤20 条核心指标（**未实机验证**：现有 type=3 Cookie 已失效）
- [x] 重复同步不产生重复 `(account_id, platform, platform_item_id)`（代码 `ON CONFLICT` + `test_dedupe_limit`）
- [ ] Cookie 失效：job=failed，提示复登，旧数据保留（代码有 `COOKIE_EXPIRED` 分支与「不删旧数据」；**本次失效未命中 `/login` URL，复登文案路径未实机验证**）
- [x] 跨用户不可见 works / jobs（API 均带 `owner_id = g.user_id` 过滤）
- [x] 导航可进「作品中心」；未选具体账号不能同步（`App.vue` 菜单 + `ContentWorks.vue` `canSync`）
- [x] Drawer 能看到 `raw_metrics` 扩展字段（完整数据版）（`ContentWorks.vue` `rawMetricEntries`）

---

## Spec 覆盖自检

| PRD/设计要点 | 对应 Task |
|--------------|-----------|
| 手动同步最近 20 条 | Task 3–5 |
| 仅抖音 type=3 | Task 3–4 |
| 作品中心独立页 | Task 5 |
| 完整数据版（主列+raw） | Task 2–5 |
| owner 隔离 / 409 并发 | Task 4 |
| Cookie 失效文案 | Task 3–5 |
| 表结构 | Task 1 |
| 拦截 API 而非纯 DOM | Task 3 |
