"""本机登录助手：用连接码配对后，在 Windows Chrome 完成抖音登录。"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import socket
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from login_agent_bridge import (  # noqa: E402
    forward_pair_request,
    local_agent_running,
    mark_paired,
    set_pair_handler,
    start_bridge_server,
)
from login_agent_protocol import (  # noqa: E402
    ensure_protocol_registered,
    parse_open_url,
)
from uploader.douyin_uploader.main import douyin_cookie_gen  # noqa: E402
from utils.visible_chrome import launch_visible_chrome, visible_chrome_available  # noqa: E402

CONFIG_PATH = ROOT / ".login-agent.local.env"
DEFAULT_SERVER = os.environ.get("SAU_SERVER", "https://automedia.yoto.work/api")


def load_config() -> dict[str, str]:
    if not CONFIG_PATH.exists():
        return {}
    data: dict[str, str] = {}
    for line in CONFIG_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def save_config(server: str, token: str) -> None:
    CONFIG_PATH.write_text(
        f"SAU_SERVER={server}\nSAU_TOKEN={token}\n",
        encoding="utf-8",
    )


class AgentClient:
    def __init__(self, server_base: str, token: str):
        self.server_base = server_base.rstrip("/") + "/"
        self.token = token

    def _request(self, method: str, path: str, payload: dict | None = None, timeout: float = 60.0) -> dict:
        url = urljoin(self.server_base, path.lstrip("/"))
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body) if body else {}
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"网络错误: {exc}") from exc

    @classmethod
    def register_with_code(cls, server_base: str, code: str) -> "AgentClient":
        url = urljoin(server_base.rstrip("/") + "/", "login-agent/register")
        print(f"[助手] 配对请求: {url}", flush=True)
        payload = json.dumps(
            {
                "code": code.strip(),
                "hostname": socket.gethostname(),
                "platform": platform.system(),
            }
        ).encode("utf-8")
        req = Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=20) as resp:
                result = json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"连接失败: {detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"无法连接服务器 {url}: {exc}") from exc
        except TimeoutError as exc:
            raise RuntimeError(f"配对超时（20秒）: {url}") from exc
        if result.get("code") != 200:
            raise RuntimeError(result.get("msg") or "连接码无效")
        token = (result.get("data") or {}).get("token")
        if not token:
            raise RuntimeError("服务器未返回 token")
        save_config(server_base, token)
        return cls(server_base, token)

    def heartbeat(self) -> None:
        self._request(
            "POST",
            "login-agent/heartbeat",
            {
                "hostname": socket.gethostname(),
                "platform": platform.system(),
                "capabilities": ["login", "publish"],
            },
            timeout=15,
        )

    def poll_job(self, timeout: float = 25.0) -> dict | None:
        result = self._request(
            "GET",
            f"login-agent/poll?timeout={int(timeout)}",
            timeout=timeout + 5,
        )
        if result.get("code") != 200:
            raise RuntimeError(result.get("msg") or "poll failed")
        return (result.get("data") or {}).get("job")

    def push_event(self, job_id: str, event_type: str, data: str) -> None:
        self._request(
            "POST",
            f"login-agent/jobs/{job_id}/event",
            {"type": event_type, "data": data},
            timeout=30,
        )

    def complete_job(self, job_id: str, account_name: str, account_db_id, cookie_payload: dict) -> None:
        self._request(
            "POST",
            f"login-agent/jobs/{job_id}/complete",
            {
                "account_name": account_name,
                "account_db_id": account_db_id,
                "cookie": cookie_payload,
            },
            timeout=60,
        )

    def fail_job(self, job_id: str, message: str) -> None:
        self._request(
            "POST",
            f"login-agent/jobs/{job_id}/fail",
            {"message": message},
            timeout=30,
        )

    def complete_publish_job(self, job_id: str) -> None:
        self._request(
            "POST",
            f"login-agent/jobs/{job_id}/complete",
            {},
            timeout=30,
        )

    def download_job_file(self, job_id: str, name: str, dest: Path) -> None:
        url = urljoin(self.server_base, f"login-agent/jobs/{job_id}/files/{name}")
        req = Request(
            url,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "*/*"},
            method="GET",
        )
        with urlopen(req, timeout=300) as resp:
            dest.write_bytes(resp.read())

    def download_job_cookie(self, job_id: str, dest: Path) -> None:
        url = urljoin(self.server_base, f"login-agent/jobs/{job_id}/cookie")
        req = Request(
            url,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "*/*"},
            method="GET",
        )
        with urlopen(req, timeout=60) as resp:
            dest.write_bytes(resp.read())


LOGIN_URLS = {
    "douyin": "https://creator.douyin.com/",
    # 登录入口强制走 /login，避免复用档案里已登录态直接进首页
    "xiaohongshu": "https://creator.xiaohongshu.com/login",
    "tencent": "https://channels.weixin.qq.com",
    "kuaishou": "https://cp.kuaishou.com",
    "tiktok": "https://www.tiktok.com/login?lang=en",
}

# 登录前清理的域（避免档案里旧会话导致“免扫码自动登录”）
LOGIN_CLEAR_ORIGINS = {
    "xiaohongshu": [
        "https://creator.xiaohongshu.com",
        "https://www.xiaohongshu.com",
    ],
    "douyin": [
        "https://creator.douyin.com",
        "https://www.douyin.com",
    ],
    "tencent": [
        "https://channels.weixin.qq.com",
    ],
    "kuaishou": [
        "https://cp.kuaishou.com",
        "https://www.kuaishou.com",
    ],
    "tiktok": [
        "https://www.tiktok.com",
        "https://tiktok.com",
    ],
}

PUBLISH_START_URLS = {
    "douyin": "https://creator.douyin.com/creator-micro/content/upload",
    "xiaohongshu": "https://creator.xiaohongshu.com/publish/publish?from=homepage&target=video",
    "tencent": "https://channels.weixin.qq.com/platform/post/create",
    "kuaishou": "https://cp.kuaishou.com/article/publish/video",
    "tiktok": "https://www.tiktok.com/tiktokstudio/upload",
}

# 写入档案时先打开平台根域，避免未登录就撞 401 登录页
PUBLISH_SEED_URLS = {
    "douyin": "https://creator.douyin.com/",
    "xiaohongshu": "https://creator.xiaohongshu.com/",
    "tencent": "https://channels.weixin.qq.com/",
    "kuaishou": "https://cp.kuaishou.com/",
    "tiktok": "https://www.tiktok.com/",
}

_browser_lock = threading.Lock()

# 会话 cookie：仅出现这些才认为可能已登录（禁止用 cookie 数量瞎判）
_SESSION_COOKIE_NAMES = {
    "xiaohongshu": {"web_session", "x-user-id-creator.xiaohongshu.com", "customer-sso-sid", "access-token-creator.xiaohongshu.com"},
    "douyin": {"sessionid", "sid_tt", "uid_tt"},
    "tencent": {"sessionid", "pass_ticket", "wxuin"},
    "kuaishou": {"userId", "kuaishou.web.cp.api_st", "b-user-id"},
    "tiktok": {
        "sessionid",
        "sid_tt",
        "uid_tt",
        "ssid_ucp_v1",
        "sid_guard",
        "sessionid_ss",
        "uid_tt_ss",
        "sid_ucp_v1",
    },
}


async def _clear_site_session(context, page, origins: list[str], soft: bool = False) -> None:
    """清 cookie；soft=True 时不强制打开各源（TikTok+Clash 下避免连环失败导航）。"""
    try:
        await context.clear_cookies()
    except Exception:
        pass
    if soft:
        try:
            await context.clear_cookies()
        except Exception:
            pass
        return
    for origin in origins:
        try:
            await page.goto(origin, wait_until="domcontentloaded", timeout=30000)
            await page.evaluate(
                """() => {
                    try { localStorage.clear(); } catch (e) {}
                    try { sessionStorage.clear(); } catch (e) {}
                }"""
            )
        except Exception:
            continue
    try:
        await context.clear_cookies()
    except Exception:
        pass


async def _tiktok_warm_studio_and_save(context, page, account_file: Path) -> None:
    """登录后暖 Studio，补全创作者态 cookie，再写 storage_state。"""
    studio_urls = (
        "https://www.tiktok.com/tiktokstudio",
        "https://www.tiktok.com/tiktokstudio/upload",
    )
    for url in studio_urls:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=90000)
            await asyncio.sleep(2.5)
        except Exception:
            continue
    await context.storage_state(path=str(account_file))
    # 二次导出，减少写盘竞态
    await asyncio.sleep(0.8)
    await context.storage_state(path=str(account_file))


async def _verify_proxy_for_chrome_async(
    client: "AgentClient", job_id: str, proxy_url: str, cdp_url: str
) -> dict:
    from utils.proxy_probe import (
        assert_proxy_matches_chrome,
        probe_exit_ip_via_cdp,
        probe_exit_ip_via_proxy,
        summarize_exit,
    )

    client.push_event(job_id, "hint", "正在校验账号代理出口 IP（须与 Chrome 一致）…")
    try:
        expected = await asyncio.to_thread(probe_exit_ip_via_proxy, proxy_url)
    except Exception as exc:
        raise RuntimeError(
            f"账号代理不可达: {exc}。请检查代理 URL；Clash 可开着，但关闭其系统代理/TUN 或把 127.0.0.1 设直连后重试"
        ) from exc
    client.push_event(
        job_id,
        "hint",
        f"账号代理出口: {summarize_exit(expected)}。若与预期国家不符请换粘性住宅节点",
    )
    try:
        observed = await probe_exit_ip_via_cdp(cdp_url)
    except Exception as exc:
        # 部分住宅代理对探测站 HTTPS/导航不稳定；账号桥已通且 Chrome 已挂 --proxy-server 时不阻断登录
        client.push_event(
            job_id,
            "hint",
            f"Chrome 页内探测暂不可用（{exc}），账号代理已通，继续登录…",
        )
        return expected
    assert_proxy_matches_chrome(expected, observed)
    client.push_event(job_id, "hint", f"代理已闭环，Chrome 出口: {summarize_exit(observed)}")
    return observed


async def _login_via_cdp_generic(
    cdp_url: str,
    account_file: Path,
    start_url: str,
    platform: str,
    max_checks: int = 100,
    soft_clear: bool = False,
) -> dict:
    """非抖音平台：清空旧会话 → 打开登录页 → 等用户扫码后导出 storage_state。"""
    from patchright.async_api import async_playwright

    session_names = {n.lower() for n in _SESSION_COOKIE_NAMES.get(platform, set())}
    origins = LOGIN_CLEAR_ORIGINS.get(platform, [])

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = context.pages[0] if context.pages else await context.new_page()

        if origins:
            await _clear_site_session(context, page, origins, soft=soft_clear)

        try:
            await page.goto(start_url, wait_until="domcontentloaded", timeout=90000)
        except Exception:
            pass

        # 清空后若仍像已登录，再清一次并强制回到登录页
        url0 = (page.url or "").lower()
        if platform == "xiaohongshu" and "login" not in url0:
            await _clear_site_session(context, page, origins, soft=soft_clear)
            try:
                await page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
            except Exception:
                pass

        for i in range(max_checks):
            url = (page.url or "").lower()
            cookies = await context.cookies()
            names = {str(c.get("name", "")).lower() for c in cookies}

            if platform == "xiaohongshu":
                from uploader.xiaohongshu_uploader.main import _is_xhs_login_completed

                # 必须：已离开登录页 + 有会话 cookie（禁止 cookie 数量猜）
                if await _is_xhs_login_completed(page) and (names & session_names):
                    await asyncio.sleep(1.5)
                    await context.storage_state(path=str(account_file))
                    return {"success": True, "message": "登录成功"}
            else:
                on_login_page = ("login" in url) or ("passport" in url) or ("sso" in url)
                if platform == "tiktok":
                    # TikTok：离开 login + 有会话 cookie → 暖 Studio 再落盘
                    if (not on_login_page) and (names & session_names):
                        await asyncio.sleep(1.5)
                        try:
                            await _tiktok_warm_studio_and_save(context, page, account_file)
                        except Exception:
                            await context.storage_state(path=str(account_file))
                        return {"success": True, "message": "登录成功"}
                elif (not on_login_page) and (names & session_names):
                    await context.storage_state(path=str(account_file))
                    return {"success": True, "message": "登录成功"}

            await asyncio.sleep(3)

        return {"success": False, "message": "登录超时，请扫码后重试"}


async def run_login_job(client: AgentClient, job: dict) -> None:
    from utils.account_profile import ensure_profile_dir

    job_id = job["job_id"]
    account_name = job["account_name"]
    account_db_id = job.get("account_db_id")
    platform = str(job.get("platform") or "douyin").lower()
    profile_dirname = str(job.get("profile_dir") or "").strip()
    payload = dict(job.get("payload") or {})
    proxy_url = str(payload.get("proxy_url") or job.get("proxy_url") or "").strip()

    if platform not in LOGIN_URLS:
        client.fail_job(job_id, f"暂不支持: {platform}")
        return
    if not visible_chrome_available():
        client.fail_job(job_id, "本机未找到 Chrome")
        return
    if not profile_dirname:
        client.fail_job(job_id, "缺少 profile_dir")
        return

    if not _browser_lock.acquire(blocking=False):
        client.fail_job(job_id, "本机已有浏览器任务进行中，请稍后再试")
        return

    cookies_dir = ROOT / "cookiesFile"
    cookies_dir.mkdir(parents=True, exist_ok=True)
    account_file = cookies_dir / f"{uuid.uuid1()}.json"
    chrome_process = None
    chrome_cleanup = None
    try:
        try:
            chrome_profile = ensure_profile_dir(profile_dirname)
        except Exception as exc:
            client.fail_job(job_id, f"档案目录无效: {exc}")
            return

        start_url = LOGIN_URLS[platform]
        follow_system_proxy = False
        # TikTok 未填账号代理：强制走本机 Clash 混合端口（比“跟随系统代理”可靠）
        if platform == "tiktok" and not proxy_url:
            from utils.clash_local_proxy import resolve_clash_http_proxy

            clash_proxy = resolve_clash_http_proxy()
            if clash_proxy:
                proxy_url = clash_proxy
                client.push_event(job_id, "hint", f"已自动使用本机 Clash：{clash_proxy}")
            else:
                follow_system_proxy = True
                client.push_event(
                    job_id,
                    "hint",
                    "未检测到 Clash 本地端口（7897/7890…），将尝试跟随系统代理；请确认 Clash Verge 已开启",
                )
        try:
            proxy_hint = ""
            if proxy_url:
                from utils.proxy_url import redact_proxy_url

                proxy_hint = f"（代理 {redact_proxy_url(proxy_url)}）"
                # 账号池代理才做 TikTok CONNECT 预检；本机 Clash 跳过（由 Clash 出站）
                is_local_clash = "127.0.0.1" in proxy_url or "localhost" in proxy_url
                if platform == "tiktok" and not is_local_clash:
                    from utils.proxy_probe import preflight_https_connect

                    client.push_event(job_id, "hint", "预检账号代理能否访问 TikTok（CONNECT）…")
                    await asyncio.to_thread(preflight_https_connect, proxy_url, "www.tiktok.com", 443)
                    client.push_event(job_id, "hint", "TikTok HTTPS 隧道预检通过")
            elif follow_system_proxy:
                proxy_hint = "（跟随本机系统代理）"
            client.push_event(job_id, "hint", f"正在打开 Chrome（{platform}）{proxy_hint}…")
            # 先 about:blank，由登录流程清会话后再进登录页，避免旧登录态闪现
            cdp_url, _, chrome_process, chrome_cleanup = launch_visible_chrome(
                "about:blank",
                chrome_profile,
                proxy_url=proxy_url or None,
                follow_system_proxy=follow_system_proxy,
            )
            if proxy_url and "127.0.0.1" not in proxy_url and "localhost" not in proxy_url:
                try:
                    await _verify_proxy_for_chrome_async(client, job_id, proxy_url, cdp_url)
                except Exception as probe_exc:
                    client.fail_job(job_id, str(probe_exc))
                    return
            if platform == "tiktok":
                client.push_event(
                    job_id,
                    "hint",
                    "请在本机 Chrome 完成 TikTok 登录（扫码或账密）。当前走本机 Clash，登录成功后会自动同步。",
                )
            else:
                client.push_event(job_id, "hint", "请在 Chrome 窗口扫码并确认（不会复用旧登录）")
        except Exception as exc:
            client.fail_job(job_id, f"无法启动 Chrome: {exc}")
            return

        async def login_callback(payload: dict):
            event_type = (payload or {}).get("type", "qrcode")
            if event_type == "hint":
                client.push_event(job_id, "hint", payload.get("message", ""))
                return
            image_data_url = (payload or {}).get("image_data_url") or ""
            if image_data_url:
                client.push_event(job_id, "qrcode", image_data_url)

        try:
            if platform == "douyin":
                # 抖音：先清会话再走原 cookie_gen
                try:
                    from patchright.async_api import async_playwright as _ap

                    async with _ap() as _pw:
                        _browser = await _pw.chromium.connect_over_cdp(cdp_url)
                        _ctx = _browser.contexts[0] if _browser.contexts else await _browser.new_context()
                        _page = _ctx.pages[0] if _ctx.pages else await _ctx.new_page()
                        await _clear_site_session(_ctx, _page, LOGIN_CLEAR_ORIGINS.get("douyin", []))
                except Exception:
                    pass
                result = await douyin_cookie_gen(
                    str(account_file),
                    qrcode_callback=login_callback,
                    headless=False,
                    max_checks=100,
                    poll_interval=3,
                    cdp_url=cdp_url,
                )
            else:
                result = await _login_via_cdp_generic(
                    cdp_url,
                    account_file,
                    start_url,
                    platform=platform,
                    soft_clear=(platform == "tiktok"),
                )
        except Exception as exc:
            client.fail_job(job_id, str(exc))
            return

        if not result.get("success"):
            client.fail_job(job_id, result.get("message", "登录失败"))
            return

        if not account_file.exists() or account_file.stat().st_size < 10:
            client.fail_job(job_id, "未生成 cookie")
            return

        try:
            cookie_payload = json.loads(account_file.read_text(encoding="utf-8"))
            # TikTok：校验会话 cookie，避免“看起来登录了但只拿到空/垃圾 cookie”
            if platform == "tiktok":
                names = {
                    str(c.get("name", "")).lower()
                    for c in (cookie_payload.get("cookies") or [])
                    if isinstance(c, dict)
                }
                needed = {n.lower() for n in _SESSION_COOKIE_NAMES.get("tiktok", set())}
                if not (names & needed):
                    client.fail_job(
                        job_id,
                        "未检测到 TikTok 会话 cookie（sessionid/sid_tt 等），请确认已登录成功后再试",
                    )
                    return
            client.push_event(job_id, "hint", "登录成功，正在同步…")
            client.complete_job(job_id, account_name, account_db_id, cookie_payload)
            print(f"[助手] 完成: {platform} {account_name} profile={profile_dirname}", flush=True)
        except Exception as exc:
            client.fail_job(job_id, str(exc))
    finally:
        if chrome_cleanup:
            try:
                chrome_cleanup()
            except Exception:
                pass
        elif chrome_process and chrome_process.poll() is None:
            try:
                chrome_process.terminate()
            except Exception:
                pass
        try:
            _browser_lock.release()
        except Exception:
            pass


# 兼容旧名
async def run_douyin_job(client: AgentClient, job: dict) -> None:
    await run_login_job(client, job)


async def run_publish_job(client: AgentClient, job: dict) -> None:
    """本机发布：下载素材 → 打开绑定 Chrome 档案 → CDP 跑平台上传播放器。"""
    from utils.account_profile import ensure_profile_dir
    from utils.files_times import generate_schedule_time_next_day
    from uploader.douyin_uploader.main import DouYinVideo
    from uploader.ks_uploader.main import KSVideo
    from uploader.tencent_uploader.main import TencentVideo
    from uploader.xiaohongshu_uploader.main import XiaoHongShuVideo

    job_id = job["job_id"]
    platform = str(job.get("platform") or "").lower()
    profile_dirname = str(job.get("profile_dir") or "").strip()
    payload = dict(job.get("payload") or {})
    files = [Path(str(f)).name for f in (payload.get("files") or [])]
    title = str(payload.get("title") or "").strip()
    tags = payload.get("tags") or []
    if not files or not title:
        client.fail_job(job_id, "发布任务缺少文件或标题")
        return
    if platform not in PUBLISH_START_URLS:
        client.fail_job(job_id, f"暂不支持发布平台: {platform}")
        return
    if not profile_dirname:
        client.fail_job(job_id, "缺少 profile_dir")
        return
    if not visible_chrome_available():
        client.fail_job(job_id, "本机未找到 Chrome")
        return
    if not _browser_lock.acquire(blocking=False):
        client.fail_job(job_id, "本机已有浏览器任务进行中，请稍后再试")
        return

    work_dir = ROOT / "videoFile" / "_agent_jobs" / job_id
    cookies_dir = ROOT / "cookiesFile"
    cookies_dir.mkdir(parents=True, exist_ok=True)
    chrome_process = None
    chrome_cleanup = None
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        local_files: list[Path] = []
        for name in files:
            dest = work_dir / name
            client.push_event(job_id, "hint", f"下载视频 {name}…")
            client.download_job_file(job_id, name, dest)
            local_files.append(dest)

        cookie_name = Path(str(payload.get("cookie_file") or "")).name or f"{uuid.uuid1()}.json"
        account_file = cookies_dir / cookie_name
        try:
            client.download_job_cookie(job_id, account_file)
        except Exception as exc:
            client.fail_job(job_id, f"下载 cookie 失败: {exc}")
            return

        thumb_name = Path(str(payload.get("thumbnail") or "")).name
        thumbnail_path = ""
        if thumb_name:
            thumb_dest = work_dir / thumb_name
            try:
                client.download_job_file(job_id, thumb_name, thumb_dest)
                thumbnail_path = str(thumb_dest)
            except Exception:
                thumbnail_path = ""

        chrome_profile = ensure_profile_dir(profile_dirname)
        seed_url = PUBLISH_SEED_URLS.get(platform) or PUBLISH_START_URLS[platform]
        start_url = PUBLISH_START_URLS[platform]
        proxy_url = str(payload.get("proxy_url") or "").strip()
        follow_system_proxy = False
        if platform == "tiktok" and not proxy_url:
            from utils.clash_local_proxy import resolve_clash_http_proxy

            clash_proxy = resolve_clash_http_proxy()
            if clash_proxy:
                proxy_url = clash_proxy
                client.push_event(job_id, "hint", f"已自动使用本机 Clash：{clash_proxy}")
            else:
                follow_system_proxy = True
                client.push_event(job_id, "hint", "未检测到 Clash 本地端口，尝试跟随系统代理…")

        if proxy_url and platform == "tiktok" and "127.0.0.1" not in proxy_url and "localhost" not in proxy_url:
            from utils.proxy_probe import preflight_https_connect

            client.push_event(job_id, "hint", "预检账号代理能否访问 TikTok…")
            try:
                await asyncio.to_thread(preflight_https_connect, proxy_url, "www.tiktok.com", 443)
            except Exception as exc:
                client.fail_job(job_id, str(exc))
                return

        # TikTok + 本机 Clash：不要无头 seed（易 SSL/关窗卡住、也不弹 Chrome），
        # 直接开有头 Chrome，用 CDP 注入 cookie+localStorage。
        is_local_clash = bool(proxy_url) and (
            "127.0.0.1" in proxy_url or "localhost" in proxy_url
        )
        skip_headless_seed = platform == "tiktok" and (is_local_clash or follow_system_proxy)

        if skip_headless_seed:
            client.push_event(job_id, "hint", "跳过无头预写，直接打开 Chrome…")
        else:
            client.push_event(job_id, "hint", "正在写入本机登录态…")
            from utils.agent_browser import seed_chrome_profile_with_cookies

            try:
                injected = await seed_chrome_profile_with_cookies(
                    chrome_profile,
                    account_file,
                    seed_url,
                    proxy_url=proxy_url or None,
                    follow_system_proxy=follow_system_proxy,
                    skip_navigation=False,
                )
                client.push_event(job_id, "hint", f"已写入 {injected} 条 cookie，打开 Chrome…")
                if platform == "tiktok" and injected <= 0:
                    client.fail_job(
                        job_id,
                        "TikTok cookie 写入档案失败（0 条）。请重新添加账户登录后再发布，并确认助手已更新。",
                    )
                    return
            except Exception as exc:
                if platform == "tiktok":
                    client.fail_job(job_id, f"写入登录态失败: {exc}")
                    return
                client.push_event(job_id, "hint", f"写入登录态告警: {exc}，仍尝试打开 Chrome…")

        if proxy_url:
            from utils.proxy_url import redact_proxy_url

            client.push_event(
                job_id, "hint", f"打开 Chrome 发布（{platform}，代理 {redact_proxy_url(proxy_url)}）…"
            )
        elif follow_system_proxy:
            client.push_event(job_id, "hint", f"打开 Chrome 发布（{platform}，跟随系统代理）…")
        else:
            client.push_event(job_id, "hint", f"打开 Chrome 发布（{platform}）…")
        # 有外部账号代理时先 blank；本机 Clash 也先 blank，再 CDP 注 cookie+localStorage 后进 Studio
        start_nav = "about:blank" if platform == "tiktok" else start_url
        if proxy_url and "127.0.0.1" not in proxy_url and "localhost" not in proxy_url:
            start_nav = "about:blank"
        cdp_url, _, chrome_process, chrome_cleanup = launch_visible_chrome(
            start_nav,
            chrome_profile,
            proxy_url=proxy_url or None,
            follow_system_proxy=follow_system_proxy,
        )
        if proxy_url and "127.0.0.1" not in proxy_url and "localhost" not in proxy_url:
            try:
                await _verify_proxy_for_chrome_async(client, job_id, proxy_url, cdp_url)
            except Exception as probe_exc:
                client.fail_job(job_id, str(probe_exc))
                return

        # TikTok：CDP 恢复 cookie + localStorage，确认未落在登录页
        if platform == "tiktok":
            try:
                from patchright.async_api import async_playwright as _ap
                from utils.agent_browser import restore_storage_state

                async with _ap() as _pw:
                    _browser = await _pw.chromium.connect_over_cdp(cdp_url)
                    _ctx = _browser.contexts[0] if _browser.contexts else await _browser.new_context()
                    _page = _ctx.pages[0] if _ctx.pages else await _ctx.new_page()
                    # 先注 cookie，再打开首页写 localStorage，再进 Studio
                    restored = await restore_storage_state(_ctx, account_file, page=_page)
                    cookie_n = int(restored.get("cookies") or 0)
                    client.push_event(
                        job_id,
                        "hint",
                        f"正在同步登录态 cookie={cookie_n} …",
                    )
                    if cookie_n <= 0:
                        client.fail_job(
                            job_id,
                            "TikTok cookie 注入失败（0 条）。请重新登录该账号后再发，并确认助手已更新。",
                        )
                        return
                    warm_ok = False
                    for warm in (
                        "https://www.tiktok.com/",
                        start_url,
                    ):
                        try:
                            await _page.goto(warm, wait_until="domcontentloaded", timeout=45000)
                            restored = await restore_storage_state(_ctx, account_file, page=_page)
                            await _page.wait_for_timeout(1500)
                            warm_ok = True
                        except Exception as warm_exc:
                            client.push_event(
                                job_id, "hint", f"打开 {warm} 较慢/失败: {warm_exc}，继续尝试…"
                            )
                    url_now = (_page.url or "").lower()
                    client.push_event(
                        job_id,
                        "hint",
                        f"登录态恢复完成 cookie={restored.get('cookies', 0)} "
                        f"localStorage={restored.get('localStorage', 0)}，当前页: {url_now[:80]}",
                    )
                    if (not warm_ok) or ("login" in url_now) or ("signup" in url_now):
                        client.fail_job(
                            job_id,
                            "无法进入已登录的 Studio。请确认 Clash 节点能打开 TikTok，并重新登录该账号后再发。",
                        )
                        return
            except Exception as exc:
                client.push_event(job_id, "hint", f"CDP 恢复登录态告警: {exc}")
        elif proxy_url:
            # 其它平台：校验完代理后再导航到发布页
            try:
                from patchright.async_api import async_playwright as _ap

                async with _ap() as _pw:
                    _browser = await _pw.chromium.connect_over_cdp(cdp_url)
                    _ctx = _browser.contexts[0] if _browser.contexts else await _browser.new_context()
                    _page = _ctx.pages[0] if _ctx.pages else await _ctx.new_page()
                    await _page.goto(start_url, wait_until="domcontentloaded", timeout=90000)
            except Exception as exc:
                client.push_event(job_id, "hint", f"导航发布页告警: {exc}")

        enable_timer = bool(payload.get("enableTimer"))
        # TikTok P1：仅立即发布
        if platform == "tiktok":
            enable_timer = False
        videos_per_day = int(payload.get("videos_per_day") or 1)
        daily_times = payload.get("daily_times")
        start_days = int(payload.get("start_days") or 0)
        if enable_timer:
            publish_datetimes = generate_schedule_time_next_day(
                len(local_files), videos_per_day, daily_times, start_days
            )
        else:
            publish_datetimes = [0 for _ in local_files]

        category = payload.get("category")
        product_link = str(payload.get("productLink") or "")
        product_title = str(payload.get("productTitle") or "")
        is_draft = bool(payload.get("is_draft"))

        for index, file_path in enumerate(local_files):
            client.push_event(job_id, "hint", f"正在发布 {file_path.name}…")
            if platform == "douyin":
                app = DouYinVideo(
                    title,
                    str(file_path),
                    tags,
                    publish_datetimes[index],
                    account_file,
                    thumbnail_path,
                    product_link,
                    product_title,
                )
                app.cdp_url = cdp_url
                app.headless = False
                await app.douyin_upload_video()
            elif platform == "xiaohongshu":
                pd = publish_datetimes[index] if isinstance(publish_datetimes, list) else publish_datetimes
                app = XiaoHongShuVideo(title, file_path, tags, pd, account_file)
                app.cdp_url = cdp_url
                app.headless = False
                await app.main()
            elif platform == "tencent":
                app = TencentVideo(
                    title,
                    str(file_path),
                    tags,
                    publish_datetimes[index],
                    account_file,
                    category,
                    is_draft,
                )
                app.cdp_url = cdp_url
                app.headless = False
                await app.main()
            elif platform == "kuaishou":
                app = KSVideo(title, str(file_path), tags, publish_datetimes[index], account_file)
                app.cdp_url = cdp_url
                app.headless = False
                await app.main()
            elif platform == "tiktok":
                from uploader.tk_uploader.main_chrome import TiktokVideo

                app = TiktokVideo(
                    title,
                    str(file_path),
                    tags,
                    0,  # P1 立即发布
                    account_file,
                    None,  # P1 无封面
                )
                app.cdp_url = cdp_url
                app.headless = False
                await app.main()
            else:
                client.fail_job(job_id, f"暂不支持发布平台: {platform}")
                return
        client.push_event(job_id, "hint", "发布完成，同步状态…")
        client.complete_publish_job(job_id)
        print(f"[助手] 发布完成: {platform} profile={profile_dirname}", flush=True)
    except Exception as exc:
        client.fail_job(job_id, str(exc))
    finally:
        if chrome_cleanup:
            try:
                chrome_cleanup()
            except Exception:
                pass
        elif chrome_process and chrome_process.poll() is None:
            try:
                chrome_process.terminate()
            except Exception:
                pass
        try:
            _browser_lock.release()
        except Exception:
            pass


_runtime_client: AgentClient | None = None


def normalize_server_url(server: str) -> str:
    """修复 cmd 把 %3A/%2F 吃掉后的畸形地址，如 httpsAFFautomedia...Fapi"""
    s = (server or "").strip()
    if not s:
        return DEFAULT_SERVER
    if s.startswith("httpsAFF"):
        s = "https://" + s[len("httpsAFF") :]
    elif s.startswith("httpAFF"):
        s = "http://" + s[len("httpAFF") :]
    # automedia.yoto.workFapi -> automedia.yoto.work/api
    if "Fapi" in s and "://" in s:
        host_part, _, tail = s.partition("://")
        if "F" in tail and "/" not in tail:
            s = host_part + "://" + tail.replace("F", "/")
    if not (s.startswith("http://") or s.startswith("https://")):
        print(f"[助手] 服务器地址无效，改用默认: {s}", flush=True)
        return DEFAULT_SERVER
    return s.rstrip("/")


def read_open_url(args: argparse.Namespace) -> str:
    if getattr(args, "open_file", ""):
        path = Path(args.open_file)
        if path.exists():
            return path.read_text(encoding="utf-8").strip().strip('"')
    return (args.open or "").strip().strip('"')


def pair_with_code(code: str, server: str) -> dict:
    global _runtime_client
    code = (code or "").strip()
    server = normalize_server_url(server)
    if not code:
        raise RuntimeError("缺少连接码")
    print(f"[助手] 正在配对… server={server}", flush=True)
    _runtime_client = AgentClient.register_with_code(server, code)
    mark_paired()
    print(f"[助手] 配对成功", flush=True)
    return {"paired": True, "server": server}


def resolve_client(args: argparse.Namespace) -> AgentClient | None:
    server = args.server or DEFAULT_SERVER
    code = (args.code or "").strip()

    open_url = read_open_url(args)
    if open_url:
        open_code, open_server = parse_open_url(open_url)
        code = open_code or code
        if open_server:
            server = open_server

    if code:
        pair_with_code(code, server)
        return _runtime_client

    cfg = load_config()
    token = args.token or cfg.get("SAU_TOKEN") or os.environ.get("SAU_TOKEN", "")
    server = normalize_server_url(args.server or cfg.get("SAU_SERVER") or server)
    if not token:
        return None
    return AgentClient(server, token)


def try_delegate_pair(code: str, server: str) -> bool:
    if not code:
        return False
    if local_agent_running():
        return forward_pair_request(code, server)
    return False


def main() -> int:
    global _runtime_client
    parser = argparse.ArgumentParser(description="AutoMedia 本机登录助手")
    parser.add_argument("code", nargs="?", default="", help="6 位连接码")
    parser.add_argument("--open", default="", help="网页唤起协议 URL")
    parser.add_argument("--open-file", default="", help="从文件读取协议 URL（避免 cmd 吃掉 %）")
    parser.add_argument("--server", default="", help="API 地址")
    parser.add_argument("--token", default="", help="高级：直接使用 token")
    args = parser.parse_args()

    if sys.platform != "win32":
        print("仅支持 Windows。", file=sys.stderr)
        return 1
    if not visible_chrome_available():
        print("未找到 Chrome，请先安装 Google Chrome。", file=sys.stderr)
        return 1

    ensure_protocol_registered(ROOT)

    code = (args.code or "").strip()
    server = args.server or DEFAULT_SERVER
    open_url = read_open_url(args)
    if open_url:
        open_code, open_server = parse_open_url(open_url)
        code = open_code or code
        if open_server:
            server = open_server
    server = normalize_server_url(server)

    if code and try_delegate_pair(code, server):
        print("[助手] 已通知正在运行的助手完成配对", flush=True)
        return 0

    if open_url and not code and local_agent_running():
        print("[助手] 已在运行", flush=True)
        return 0

    _, is_primary = start_bridge_server()
    if not is_primary and code:
        if forward_pair_request(code, server):
            print("[助手] 已通知正在运行的助手完成配对", flush=True)
            return 0
        print("[助手] 已有实例在运行，但配对失败", file=sys.stderr)
        return 1

    set_pair_handler(pair_with_code)

    client = resolve_client(args)
    if client is None:
        cfg = load_config()
        token = cfg.get("SAU_TOKEN", "")
        if token:
            client = AgentClient(cfg.get("SAU_SERVER") or DEFAULT_SERVER, token)

    if client is None:
        print("[助手] 后台运行中，请在网页点击「连接助手」", flush=True)
        while _runtime_client is None:
            time.sleep(0.5)
        client = _runtime_client
    else:
        _runtime_client = client

    print(f"[助手] 已连接 {client.server_base}", flush=True)
    print("[助手] 等待任务… 网页添加账号或发布时会自动弹出 Chrome", flush=True)

    while True:
        try:
            client = _runtime_client or client
            client.heartbeat()
            job = client.poll_job(timeout=25.0)
            if not job:
                continue
            print(f"[助手] 收到任务: kind={job.get('kind')} platform={job.get('platform')} account={job.get('account_name')}", flush=True)
            kind = str(job.get("kind") or "login").lower()
            if kind == "login":
                asyncio.run(run_login_job(client, job))
            elif kind == "publish":
                asyncio.run(run_publish_job(client, job))
            else:
                client.fail_job(job["job_id"], f"暂不支持任务类型: {kind}")
                continue
        except KeyboardInterrupt:
            print("\n[助手] 已退出", flush=True)
            return 0
        except Exception as exc:
            print(f"[助手] {exc}", flush=True)
            try:
                time.sleep(3)
            except KeyboardInterrupt:
                return 0


if __name__ == "__main__":
    raise SystemExit(main())
