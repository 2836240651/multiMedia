"""Windows 自定义协议 automedia-agent:// 注册与解析。"""
from __future__ import annotations

import base64
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

PROTOCOL = "automedia-agent"


def _b64url_encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    pad = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(raw + pad).decode("utf-8")


def parse_open_url(url: str) -> tuple[str, str]:
    """支持:
    - automedia-agent://c/CODE/B64SERVER  （推荐，无 &，避免 cmd 拆参）
    - automedia-agent://pair?code=&server= （旧）
    - automedia-agent://start
    """
    raw = (url or "").strip().strip('"')
    if not raw:
        return "", ""

    if not raw.startswith(f"{PROTOCOL}://"):
        # 可能只传了连接码
        if raw.isdigit() and len(raw) == 6:
            return raw, ""
        return raw, ""

    parsed = urlparse(raw)
    netloc = (parsed.netloc or "").strip()
    path = (parsed.path or "").strip("/")
    host = netloc.lower().strip("/")

    if host == "start" or path.lower() == "start":
        return "", ""

    # automedia-agent://c/CODE/B64SERVER
    # urlparse: netloc=c, path=/CODE/B64  或 netloc='', path=c/CODE/B64
    parts: list[str] = []
    if netloc:
        parts.append(netloc)
    if path:
        parts.extend([p for p in path.split("/") if p])

    if parts and parts[0].lower() in ("c", "pair", "open"):
        parts = parts[1:]
    if len(parts) >= 2 and len(parts[0]) >= 4:
        code = parts[0].strip()
        server = _b64url_decode(parts[1])
        if code:
            return code, server

    qs = parse_qs(parsed.query)
    code = str((qs.get("code") or [""])[0]).strip()
    server = unquote(str((qs.get("server") or [""])[0])).strip()
    if code:
        return code, server

    # 兜底：整段里抠 code=
    if "code=" in raw:
        try:
            frag = raw.split("code=", 1)[1]
            code = frag.split("&", 1)[0].split("/", 1)[0].strip()
            server = ""
            if "server=" in raw:
                server = unquote(raw.split("server=", 1)[1].split("&", 1)[0].strip())
            return code, server
        except Exception:
            pass
    return "", ""


def build_start_url() -> str:
    return f"{PROTOCOL}://start"


def build_open_url(code: str, server: str) -> str:
    """生成无 & 的协议 URL，避免 Windows cmd 把参数拆开。"""
    enc = _b64url_encode(server or "")
    return f"{PROTOCOL}://c/{code}/{enc}"


def ensure_protocol_registered(root: Path) -> None:
    if sys.platform != "win32":
        return
    import winreg

    vbs = (root / "scripts" / "protocol-launch.vbs").resolve()
    if not vbs.exists():
        return
    # 用 wscript 接 %1，完整保留 URL（含特殊字符）
    command = f'wscript.exe "{vbs}" "%1"'
    base = rf"Software\Classes\{PROTOCOL}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as key:
        winreg.SetValueEx(key, None, 0, winreg.REG_SZ, "URL:AutoMedia Login Agent")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\shell\open\command") as key:
        winreg.SetValueEx(key, None, 0, winreg.REG_SZ, command)
