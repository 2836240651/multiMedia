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


def _first_non_none(*values: Any) -> Any:
    """Return the first value that is not None (0 / False / '' are kept)."""
    for v in values:
        if v is not None:
            return v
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
    play = _as_int(
        _first_non_none(
            _dig(raw, "statistics.play_count", "play_count", "view_count"),
            stats.get("play_count"),
        )
    )
    like = _as_int(
        _first_non_none(
            _dig(raw, "statistics.digg_count", "digg_count", "like_count"),
            stats.get("digg_count"),
        )
    )
    comment = _as_int(
        _first_non_none(
            _dig(raw, "statistics.comment_count", "comment_count"),
            stats.get("comment_count"),
        )
    )
    share = _as_int(
        _first_non_none(
            _dig(raw, "statistics.share_count", "share_count", "forward_count"),
            stats.get("share_count"),
        )
    )
    collect = _as_int(
        _first_non_none(
            _dig(raw, "statistics.collect_count", "collect_count", "favorite_count"),
            stats.get("collect_count"),
        )
    )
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
