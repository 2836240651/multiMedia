"""本机助手发布：CDP 连接持久 Chrome，或回退为独立 Chromium + storage_state。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _sanitize_cookie(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    item = {
        k: v
        for k, v in raw.items()
        if k in {"name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite", "url"}
    }
    if "name" not in item or "value" not in item:
        return None

    ss = item.get("sameSite")
    if isinstance(ss, str):
        # storage_state 偶发 "lax"/"strict"/"none"
        mapped = {"lax": "Lax", "strict": "Strict", "none": "None"}
        item["sameSite"] = mapped.get(ss, mapped.get(ss.lower(), ss))
    if item.get("sameSite") not in (None, "Strict", "Lax", "None"):
        item.pop("sameSite", None)
    if item.get("sameSite") == "None":
        item["secure"] = True

    expires = item.get("expires")
    try:
        if expires is not None and float(expires) <= 0:
            item.pop("expires", None)
    except (TypeError, ValueError):
        item.pop("expires", None)

    # Playwright：url 与 domain 只能二选一；同时带两者会报
    # “Cookie should have either url or domain”，导致整批写入 0 条。
    domain = str(item.get("domain") or "").strip()
    if domain:
        item.pop("url", None)
        if not item.get("path"):
            item["path"] = "/"
    elif not item.get("url"):
        return None

    return item


async def inject_storage_state_cookies(context, account_file: str | Path) -> int:
    """把服务器下发的 storage_state cookie 注入上下文。"""
    path = Path(account_file)
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    cookies = data.get("cookies") if isinstance(data, dict) else None
    if not isinstance(cookies, list) or not cookies:
        return 0

    cleaned = []
    for c in cookies:
        item = _sanitize_cookie(c)
        if item:
            cleaned.append(item)
    if not cleaned:
        return 0

    try:
        await context.add_cookies(cleaned)
        return len(cleaned)
    except Exception as batch_exc:
        print(f"[inject] batch add_cookies failed: {batch_exc}", flush=True)
        ok = 0
        for item in cleaned:
            try:
                await context.add_cookies([item])
                ok += 1
            except Exception as one_exc:
                print(
                    f"[inject] cookie fail name={item.get('name')} "
                    f"domain={item.get('domain')} err={one_exc}",
                    flush=True,
                )
                continue
        return ok


async def inject_storage_state_origins(context, account_file: str | Path, page=None) -> int:
    """
    写入 storage_state.origins（localStorage）。
    TikTok Studio 依赖部分 localStorage；只注 cookie 时常见一进上传页就跳 /login。
    """
    path = Path(account_file)
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    origins = data.get("origins") if isinstance(data, dict) else None
    if not isinstance(origins, list) or not origins:
        return 0

    owned_page = False
    working = page
    written = 0
    try:
        for entry in origins:
            if not isinstance(entry, dict):
                continue
            origin = str(entry.get("origin") or "").strip()
            items = entry.get("localStorage") or []
            if not origin or not isinstance(items, list) or not items:
                continue
            payload = [
                {"name": str(i.get("name")), "value": str(i.get("value"))}
                for i in items
                if isinstance(i, dict) and i.get("name") is not None
            ]
            if not payload:
                continue
            if working is None:
                working = await context.new_page()
                owned_page = True
            try:
                await working.goto(origin, wait_until="domcontentloaded", timeout=90000)
                await working.evaluate(
                    """(rows) => {
                        for (const row of rows) {
                          try { localStorage.setItem(row.name, row.value); } catch (e) {}
                        }
                    }""",
                    payload,
                )
                written += len(payload)
            except Exception:
                continue
    finally:
        if owned_page and working is not None:
            try:
                await working.close()
            except Exception:
                pass
    return written


async def restore_storage_state(context, account_file: str | Path, page=None) -> dict[str, int]:
    """cookie + localStorage 一并恢复。"""
    n_cookie = await inject_storage_state_cookies(context, account_file)
    n_origin = await inject_storage_state_origins(context, account_file, page=page)
    return {"cookies": n_cookie, "localStorage": n_origin}


def build_seed_launch_kwargs(
    profile_dir: Path,
    *,
    args: list[str],
    proxy_opt: dict | None,
) -> dict:
    from utils.visible_chrome import resolve_chrome_executable

    kwargs: dict = {
        "user_data_dir": str(profile_dir),
        "headless": True,
        "args": args,
        "ignore_default_args": ["--enable-automation"],
    }
    exe = resolve_chrome_executable()
    if exe:
        kwargs["executable_path"] = exe
    else:
        kwargs["channel"] = "chrome"
    if proxy_opt:
        kwargs["proxy"] = proxy_opt
    return kwargs


async def seed_chrome_profile_with_cookies(
    profile_dir: Path,
    account_file: str | Path,
    seed_url: str,
    proxy_url: str | None = None,
    follow_system_proxy: bool = False,
    skip_navigation: bool = False,
) -> int:
    """
    用 Patchright + channel=chrome 打开同一 user-data-dir，写入 cookie 后关闭。
    随后再用 launch_visible_chrome 打开时，档案内已有登录态（比纯 CDP add_cookies 可靠）。
    注意：调用期间不可另开占用同一档案的 Chrome。
    若提供 proxy_url：用 Playwright 原生 proxy（支持 user:pass），勿塞进 --proxy-server。
    follow_system_proxy：无账号代理时跟随 Clash/系统代理（勿加 --no-proxy-server）。
    skip_navigation：只写 cookie、不访问外网（Clash 下 TikTok 易超时，应先弹有头 Chrome）。
    """
    import os

    from patchright.async_api import async_playwright
    from utils.local_auth_proxy import playwright_proxy_option

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    injected = 0
    if proxy_url:
        follow_system_proxy = False
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--proxy-bypass-list=<-loopback>",
        ]
    elif follow_system_proxy:
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
        ]
    else:
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-proxy-server",
        ]

    proxy_opt = playwright_proxy_option(proxy_url)
    launch_kwargs = build_seed_launch_kwargs(profile_dir, args=args, proxy_opt=proxy_opt)

    # 账号代理：清环境代理；跟随 Clash：保留
    env_backup = {}
    stripped = False
    if not follow_system_proxy:
        stripped = True
        for key in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        ):
            if key in os.environ:
                env_backup[key] = os.environ.pop(key)
        os.environ["NO_PROXY"] = "*"
        os.environ["no_proxy"] = "*"

    try:
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(**launch_kwargs)
            try:
                injected = await inject_storage_state_cookies(context, account_file)
                if skip_navigation:
                    # 快速落盘 cookie，外网暖机留给有头 Chrome（避免 TikTok/Clash 卡死不弹窗）
                    print(f"[seed] cookies-only injected={injected} skip_navigation=1", flush=True)
                else:
                    page = context.pages[0] if context.pages else await context.new_page()
                    try:
                        await page.goto(seed_url, wait_until="domcontentloaded", timeout=45000)
                        await page.wait_for_timeout(1000)
                        ls_n = await inject_storage_state_origins(context, account_file, page=page)
                        reinjected = await inject_storage_state_cookies(context, account_file)
                        if reinjected > injected:
                            injected = reinjected
                        else:
                            injected = max(injected, reinjected)
                        if "tiktok.com" in (seed_url or "").lower():
                            try:
                                await page.goto(
                                    "https://www.tiktok.com/tiktokstudio",
                                    wait_until="domcontentloaded",
                                    timeout=45000,
                                )
                                await page.wait_for_timeout(1500)
                                await inject_storage_state_cookies(context, account_file)
                                await inject_storage_state_origins(context, account_file, page=page)
                            except Exception:
                                pass
                        if ls_n:
                            print(f"[seed] localStorage items={ls_n}", flush=True)
                    except Exception as exc:
                        print(f"[seed] navigation warm failed: {exc}", flush=True)
            finally:
                await context.close()
    finally:
        if stripped:
            for key, val in env_backup.items():
                os.environ[key] = val

    return injected


async def attach_or_launch_context(
    playwright,
    *,
    account_file: str,
    headless: bool = True,
    cdp_url: str | None = None,
    launch_kwargs: dict[str, Any] | None = None,
    context_kwargs: dict[str, Any] | None = None,
    activate_url: str | None = None,
):
    """返回 (browser, context, using_cdp)。CDP 时复用档案并再次注入 cookie。"""
    using_cdp = bool(cdp_url)
    ctx_kw = dict(context_kwargs or {})
    if using_cdp:
        browser = await playwright.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else await browser.new_context(**ctx_kw)
        page = context.pages[0] if context.pages else await context.new_page()
        await restore_storage_state(context, account_file, page=page)
        if activate_url:
            try:
                await page.goto(activate_url, wait_until="domcontentloaded", timeout=90000)
            except Exception:
                pass
            url_now = (page.url or "").lower()
            if "login" in url_now or "signup" in url_now:
                # 再救一次：回到首页写 ls 后再进激活页
                try:
                    await restore_storage_state(context, account_file, page=page)
                    await page.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=90000)
                    await page.wait_for_timeout(1500)
                    await restore_storage_state(context, account_file, page=page)
                    await page.goto(activate_url, wait_until="domcontentloaded", timeout=90000)
                except Exception:
                    pass
        return browser, context, True

    kwargs = dict(launch_kwargs or {})
    kwargs.setdefault("headless", headless)
    kwargs.setdefault("channel", "chromium")
    browser = await playwright.chromium.launch(**kwargs)
    ctx_kw.setdefault("storage_state", str(account_file))
    context = await browser.new_context(**ctx_kw)
    return browser, context, False


async def cleanup_browser(browser, context, using_cdp: bool) -> None:
    if using_cdp:
        return
    try:
        await context.close()
    except Exception:
        pass
    try:
        await browser.close()
    except Exception:
        pass
