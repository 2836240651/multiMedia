"""在 Windows / Linux(Xvfb) 上启动有头 Chromium，并通过 CDP 供 Patchright 连接。"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from conf import BASE_DIR, LOCAL_CHROME_PATH
from utils.browser_hook import find_patchright_chromium
from utils.xvfb_display import ensure_xvfb_display, xvfb_available


def _base_dir() -> Path:
    return Path(BASE_DIR)


def _configured_chrome_path() -> str:
    return (LOCAL_CHROME_PATH or "").strip()


def _system_chrome_path() -> str:
    if sys.platform == "win32":
        default = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        return str(default) if default.exists() else ""
    return ""


def _iter_portable_chrome_candidates(base: Path) -> list[Path]:
    root = base / "runtime" / "chrome"
    if not root.is_dir():
        return []
    return sorted(root.glob("**/chrome.exe"), key=lambda p: len(p.parts))


def resolve_chrome_executable() -> str:
    configured = _configured_chrome_path()
    base = _base_dir()
    if configured:
        p = Path(configured)
        if not p.is_absolute():
            p = base / p
        if p.exists():
            return str(p.resolve())
    for cand in _iter_portable_chrome_candidates(base):
        if cand.is_file():
            return str(cand.resolve())
    return _system_chrome_path()


def visible_chrome_available() -> bool:
    return bool(resolve_chrome_executable())


def server_headed_chromium_available() -> bool:
    """Docker/Linux：patchright Chromium + Xvfb。"""
    if sys.platform == "win32":
        return False
    return bool(find_patchright_chromium()) and (bool(os.environ.get("DISPLAY")) or xvfb_available())


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_cdp(port: int, timeout: float = 30.0) -> str:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/json/version"
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            import urllib.request

            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return f"http://127.0.0.1:{port}"
        except Exception as exc:
            last_error = exc
        time.sleep(0.5)
    raise RuntimeError(f"Chrome CDP 未就绪 (port={port}): {last_error}")


def wait_for_target_page(port: int, url_fragment: str, timeout: float = 30.0) -> None:
    """等待 Chrome 中出现目标页面，避免 CDP 连接时仍显示 about:blank。"""
    import urllib.request

    deadline = time.time() + timeout
    list_url = f"http://127.0.0.1:{port}/json/list"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(list_url, timeout=1) as response:
                targets = json.loads(response.read().decode("utf-8"))
                for target in targets:
                    target_url = target.get("url", "")
                    if url_fragment in target_url and target.get("type") == "page":
                        return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Chrome 未加载目标页面: {url_fragment}")


def build_chrome_launch_args(
    *,
    url: str,
    user_data_dir: Path,
    debug_port: int,
    chrome_path: str,
    proxy_server: str | None = None,
    proxy_url: str | None = None,
    follow_system_proxy: bool = False,
    extra_args: list[str] | None = None,
) -> list[str]:
    """
    组装 Chrome 启动参数。
    proxy_server: 已解析好的 --proxy-server 值（无账密，可为 127.0.0.1 桥）。
    proxy_url: 兼容旧调用；若未传 proxy_server，则尝试无账密直写（有账密不要走这条）。
    follow_system_proxy: True 时不强制 --no-proxy-server，跟随 Clash 系统代理/TUN（TikTok 无账号代理时）。
    """
    args = [
        chrome_path,
        f"--remote-debugging-port={debug_port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
    ]
    server = proxy_server
    if server is None and proxy_url:
        from utils.proxy_url import normalize_proxy_url
        from urllib.parse import urlparse

        # 兼容测试：无账密才允许直接写完整 URL；有账密必须由 launch 走本地桥
        normalized = normalize_proxy_url(proxy_url)
        p = urlparse(normalized)
        if normalized and not (p.username or p.password):
            server = normalized
        elif normalized:
            # 有账密却未经桥：仅写 host:port（通常连不上），测试不应再这样用
            scheme = p.scheme or "http"
            host = p.hostname or ""
            port = p.port or 80
            server = f"{scheme}://{host}:{port}"

    if server:
        args.append(f"--proxy-server={server}")
        # 强制走指定代理，降低系统/Clash「系统代理」干扰（TUN 仍可能劫持）
        args.append("--proxy-bypass-list=<-loopback>")
    elif follow_system_proxy:
        # 不写 --no-proxy-server：跟随系统代理 / Clash TUN
        pass
    else:
        args.append("--no-proxy-server")
    if extra_args:
        args.extend(extra_args)
    else:
        args.extend(["--new-window", "--start-maximized"])
    args.append(url)
    return args


def _chrome_env_without_system_proxy() -> dict:
    """避免 HTTP_PROXY/HTTPS_PROXY 把 Chrome 流量再送到 Clash。"""
    env = os.environ.copy()
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        env.pop(key, None)
    # 明确空串也有助于部分工具链
    env["NO_PROXY"] = "*"
    env["no_proxy"] = "*"
    return env


def launch_visible_chrome(
    url: str,
    user_data_dir: Path,
    port: int | None = None,
    proxy_url: str | None = None,
    follow_system_proxy: bool = False,
) -> tuple[str, int, subprocess.Popen | None, Callable[[], None]]:
    """
    启动可见 Chrome 并返回 (cdp_url, port, process, cleanup)。
    带账密的 proxy_url 会启动本地转发桥，Chrome 只连 127.0.0.1（Chrome 不支持 user:pass@）。
    follow_system_proxy=True 且无 proxy_url：跟随本机 Clash/系统代理（TikTok 简易模式）。
    """
    chrome_path = resolve_chrome_executable()
    if not chrome_path:
        raise FileNotFoundError("未找到可用的 Chrome 可执行文件")

    user_data_dir.mkdir(parents=True, exist_ok=True)
    debug_port = port or find_free_port()

    bridge = None
    proxy_server = None
    if proxy_url:
        from utils.local_auth_proxy import resolve_chrome_proxy
        from utils.proxy_url import redact_proxy_url

        proxy_server, bridge = resolve_chrome_proxy(proxy_url)
        follow_system_proxy = False
        print(
            f"[chrome] proxy upstream={redact_proxy_url(proxy_url)} "
            f"chrome_proxy={proxy_server}",
            flush=True,
        )
    elif follow_system_proxy:
        print("[chrome] follow system/Clash proxy (no --no-proxy-server)", flush=True)

    args = build_chrome_launch_args(
        url=url,
        user_data_dir=user_data_dir,
        debug_port=debug_port,
        chrome_path=chrome_path,
        proxy_server=proxy_server,
        follow_system_proxy=follow_system_proxy,
    )

    process: subprocess.Popen | None = None
    # 账号代理：清环境代理；跟随 Clash：保留系统/环境代理设置
    env = os.environ.copy() if follow_system_proxy and not proxy_url else _chrome_env_without_system_proxy()
    if sys.platform == "win32":
        process = subprocess.Popen(args, close_fds=False, env=env)
    else:
        process = subprocess.Popen(args, env=env)

    def cleanup() -> None:
        if process and process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:
                pass

    try:
        cdp_url = wait_for_cdp(debug_port)
        if url and url not in ("about:blank", ""):
            wait_for_target_page(debug_port, url.split("//", 1)[-1].split("/", 1)[0])
        return cdp_url, debug_port, process, cleanup
    except Exception:
        cleanup()
        raise


def launch_server_headed_chromium(
    url: str,
    user_data_dir: Path,
    port: int | None = None,
) -> tuple[str, int, subprocess.Popen | None]:
    """Linux Docker：Xvfb + patchright Chromium（有头模式，CDP 连接）。"""
    chromium_path = find_patchright_chromium()
    if not chromium_path:
        raise FileNotFoundError("未找到 patchright Chromium 可执行文件")

    display = ensure_xvfb_display()
    user_data_dir.mkdir(parents=True, exist_ok=True)
    debug_port = port or find_free_port()

    env = os.environ.copy()
    env["DISPLAY"] = display

    args = [
        chromium_path,
        f"--remote-debugging-port={debug_port}",
        f"--user-data-dir={user_data_dir}",
        "--no-sandbox",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
        "--no-proxy-server",
        "--disable-gpu",
        "--window-size=1920,1080",
        "--lang=zh-CN",
        url,
    ]

    process = subprocess.Popen(
        args,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cdp_url = wait_for_cdp(debug_port)
    if url and url not in ("about:blank", ""):
        wait_for_target_page(debug_port, url.split("//", 1)[-1].split("/", 1)[0])
    return cdp_url, debug_port, process
