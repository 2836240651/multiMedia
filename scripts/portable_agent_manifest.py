"""便携助手 zip 文件清单（单一来源）。"""
from __future__ import annotations

from pathlib import Path

PORTABLE_RELATIVE_PATHS: tuple[str, ...] = (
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
    "utils/stealth.min.js",
    "uploader/__init__.py",
    "uploader/base_video.py",
    "uploader/douyin_uploader/__init__.py",
    "uploader/douyin_uploader/main.py",
    "uploader/ks_uploader/__init__.py",
    "uploader/ks_uploader/main.py",
    "uploader/tencent_uploader/__init__.py",
    "uploader/tencent_uploader/main.py",
    "uploader/xiaohongshu_uploader/__init__.py",
    "uploader/xiaohongshu_uploader/main.py",
    "uploader/tk_uploader/__init__.py",
    "uploader/tk_uploader/main_chrome.py",
    "uploader/tk_uploader/tk_config.py",
)

PORTABLE_UTILS_GLOBS: tuple[str, ...] = ("utils/**/*.py",)


def iter_portable_files(app_root: Path) -> list[Path]:
    root = Path(app_root).resolve()
    seen: set[Path] = set()
    out: list[Path] = []

    def add(path: Path) -> None:
        resolved = path.resolve()
        if resolved in seen or not resolved.is_file():
            return
        seen.add(resolved)
        out.append(resolved)

    for rel in PORTABLE_RELATIVE_PATHS:
        add(root / rel.replace("/", "\\"))

    for pattern in PORTABLE_UTILS_GLOBS:
        for path in root.glob(pattern):
            if path.name == "__pycache__":
                continue
            add(path)

    return sorted(out, key=lambda p: p.as_posix())
