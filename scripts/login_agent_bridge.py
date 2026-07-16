"""本机助手本地桥接：供网页通过 127.0.0.1 唤醒/配对。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlparse

LOCAL_AGENT_PORT = 18765
PairHandler = Callable[[str, str], dict]

_pair_handler: PairHandler | None = None
_paired_state = {"paired": False}

_SUCCESS_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>AutoMedia 助手</title>
<style>body{font-family:sans-serif;text-align:center;padding:48px 24px;background:#f6ffed}
h1{color:#389e0d;font-size:22px}p{color:#555;line-height:1.8}</style></head>
<body><h1>连接成功</h1><p>本机助手已连接，请回到网页添加抖音账号。<br>此窗口可关闭。</p>
<script>setTimeout(()=>window.close(),2500)</script></body></html>"""

_FAIL_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>AutoMedia 助手</title>
<style>body{font-family:sans-serif;text-align:center;padding:48px 24px;background:#fff2f0}
h1{color:#cf1322;font-size:22px}p{color:#555;line-height:1.8}</style></head>
<body><h1>连接失败</h1><p>{msg}<br>请先双击桌面的「AutoMedia抖音助手」。</p></body></html>"""


def set_pair_handler(handler: PairHandler) -> None:
    global _pair_handler
    _pair_handler = handler


def mark_paired() -> None:
    _paired_state["paired"] = True


class _BridgeHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _cors(self) -> None:
        # 允许生产站 https://automedia.yoto.work 探测本机助手
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _send_html(self, status: int, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _parse_pair_params(self) -> tuple[str, str]:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        code = str((qs.get("code") or [""])[0]).strip()
        server = str((qs.get("server") or [""])[0]).strip()
        return code, server

    def _do_pair(self) -> tuple[int, dict]:
        code, server = self._parse_pair_params()
        if not code or not server:
            return 400, {"ok": False, "msg": "缺少连接参数"}
        if _pair_handler is None:
            return 503, {"ok": False, "msg": "助手未就绪"}
        try:
            result = _pair_handler(code, server) or {}
            if result.get("paired"):
                mark_paired()
            return 200, {"ok": True, **result}
        except Exception as exc:
            return 500, {"ok": False, "msg": str(exc)}

    def do_GET(self) -> None:
        path = urlparse(self.path).path.rstrip("/")
        if path == "/health":
            self._send_json(
                200,
                {"ok": True, "running": True, "paired": bool(_paired_state["paired"])},
            )
            return
        if path == "/open":
            status, result = self._do_pair()
            if status == 200:
                self._send_html(200, _SUCCESS_HTML)
            else:
                self._send_html(status, _FAIL_HTML.format(msg=result.get("msg", "连接失败")))
            return
        self._send_json(404, {"ok": False, "msg": "not found"})

    def do_POST(self) -> None:
        if urlparse(self.path).path.rstrip("/") != "/pair":
            self._send_json(404, {"ok": False, "msg": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json(400, {"ok": False, "msg": "invalid json"})
            return

        code = str(body.get("code") or "").strip()
        server = str(body.get("server") or "").strip()
        if not code or not server:
            self._send_json(400, {"ok": False, "msg": "missing code or server"})
            return
        if _pair_handler is None:
            self._send_json(503, {"ok": False, "msg": "agent not ready"})
            return
        try:
            result = _pair_handler(code, server) or {}
            if result.get("paired"):
                mark_paired()
            self._send_json(200, {"ok": True, **result})
        except Exception as exc:
            self._send_json(500, {"ok": False, "msg": str(exc)})


def start_bridge_server() -> tuple[ThreadingHTTPServer | None, bool]:
    try:
        server = ThreadingHTTPServer(("127.0.0.1", LOCAL_AGENT_PORT), _BridgeHandler)
    except OSError:
        return None, False
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, True


def forward_pair_request(code: str, server: str, timeout: float = 3.0) -> bool:
    import urllib.request

    payload = json.dumps({"code": code, "server": server}).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{LOCAL_AGENT_PORT}/pair",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def local_agent_running(timeout: float = 1.0) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{LOCAL_AGENT_PORT}/health",
            timeout=timeout,
        ) as resp:
            return resp.status == 200
    except Exception:
        return False
