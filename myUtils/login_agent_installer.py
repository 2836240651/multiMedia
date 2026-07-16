"""打包本机登录助手安装 zip。"""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent

INSTALLER_PATHS = [
    "SETUP.bat",
    "AutoMedia抖音助手.bat",
    "scripts/install-login-agent.bat",
    "scripts/start-login-agent.bat",
    "scripts/resolve-python.bat",
    "scripts/setup-shortcuts.ps1",
    "scripts/run-agent-hidden.vbs",
    "scripts/protocol-launch.vbs",
    "scripts/login-agent-launcher.bat",
    "scripts/douyin_login_agent.py",
    "scripts/login_agent_bridge.py",
    "scripts/login_agent_protocol.py",
    "scripts/requirements-agent.txt",
    "conf.py",
    "uploader/__init__.py",
    "uploader/base_video.py",
    "uploader/douyin_uploader/__init__.py",
    "uploader/douyin_uploader/main.py",
]

TEXT_INSTALLER_SUFFIXES = {".bat", ".vbs", ".ps1", ".txt"}

README = """AutoMedia 本机浏览器助手（四平台）

【只需操作一次】
1. 解压本 zip
2. 双击 SETUP.bat（或 AutoMedia抖音助手.bat）
3. 回到网页点「连接助手」

支持：小红书 / 视频号 / 抖音 / 快手
一账号一 Chrome 档案；开机可自启。
网页添加账号或发文时优先使用本机 Chrome。
"""


def _read_download_url() -> str:
    try:
        import conf

        url = str(getattr(conf, "LOGIN_AGENT_DOWNLOAD_URL", "") or "").strip()
    except Exception:
        url = ""
    if not url:
        url = (os.environ.get("LOGIN_AGENT_DOWNLOAD_URL") or "").strip()
    return url


def _read_page_url() -> str | None:
    try:
        import conf

        url = str(getattr(conf, "LOGIN_AGENT_DOWNLOAD_PAGE_URL", "") or "").strip()
    except Exception:
        url = ""
    if not url:
        url = (os.environ.get("LOGIN_AGENT_DOWNLOAD_PAGE_URL") or "").strip()
    return url or None


def get_installer_info() -> dict[str, Any]:
    download_url = _read_download_url()
    return {
        "configured": bool(download_url),
        "download_url": download_url,
        "page_url": _read_page_url(),
    }


def _iter_utils_files() -> list[Path]:
    utils_dir = APP_ROOT / "utils"
    if not utils_dir.exists():
        return []
    return [p for p in utils_dir.rglob("*") if p.is_file()]


def _read_installer_bytes(src: Path) -> bytes:
    raw = src.read_bytes()
    if src.suffix.lower() not in TEXT_INSTALLER_SUFFIXES:
        return raw
    text = raw.decode("utf-8")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    return text.encode("utf-8")


def build_login_agent_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("automedia-login-agent/使用说明.txt", README.replace("\n", "\r\n"))

        for rel in INSTALLER_PATHS:
            src = APP_ROOT / rel
            if not src.exists():
                continue
            arc = f"automedia-login-agent/{rel.replace(chr(92), '/')}"
            zf.writestr(arc, _read_installer_bytes(src))

        for src in _iter_utils_files():
            rel = src.relative_to(APP_ROOT).as_posix()
            arc = f"automedia-login-agent/{rel}"
            zf.write(src, arc)

    return buffer.getvalue()
