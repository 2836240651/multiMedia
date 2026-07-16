# -*- coding: utf-8 -*-
import re
from datetime import datetime
from pathlib import Path

from patchright.async_api import Playwright, async_playwright
import os
import asyncio

from conf import LOCAL_CHROME_PATH, LOCAL_CHROME_HEADLESS
from uploader.tk_uploader.tk_config import Tk_Locator
from utils.agent_browser import attach_or_launch_context, cleanup_browser
from utils.base_social_media import set_init_script
from utils.files_times import get_absolute_path
from utils.log import tiktok_logger


async def cookie_auth(account_file):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=LOCAL_CHROME_HEADLESS)
        context = await browser.new_context(storage_state=account_file)
        context = await set_init_script(context)
        # 创建一个新的页面
        page = await context.new_page()
        # 访问指定的 URL
        await page.goto("https://www.tiktok.com/tiktokstudio/upload?lang=en")
        await page.wait_for_load_state('networkidle')
        try:
            # 选择所有的 select 元素
            select_elements = await page.query_selector_all('select')
            for element in select_elements:
                class_name = await element.get_attribute('class')
                # 使用正则表达式匹配特定模式的 class 名称
                if re.match(r'tiktok-.*-SelectFormContainer.*', class_name):
                    tiktok_logger.error("[+] cookie expired")
                    return False
            tiktok_logger.success("[+] cookie valid")
            return True
        except:
            tiktok_logger.success("[+] cookie valid")
            return True


async def tiktok_setup(account_file, handle=False):
    account_file = get_absolute_path(account_file, "tk_uploader")
    if not os.path.exists(account_file) or not await cookie_auth(account_file):
        if not handle:
            return False
        tiktok_logger.info('[+] cookie file is not existed or expired. Now open the browser auto. Please login with your way(gmail phone, whatever, the cookie file will generated after login')
        await get_tiktok_cookie(account_file)
    return True


async def get_tiktok_cookie(account_file):
    async with async_playwright() as playwright:
        options = {
            'args': [
                '--lang en-GB',
            ],
            'headless': LOCAL_CHROME_HEADLESS,  # Set headless option here
        }
        # Make sure to run headed.
        browser = await playwright.chromium.launch(**options)
        # Setup context however you like.
        context = await browser.new_context()  # Pass any options
        context = await set_init_script(context)
        # Pause the page, and start recording manually.
        page = await context.new_page()
        await page.goto("https://www.tiktok.com/login?lang=en")
        await page.pause()
        # 点击调试器的继续，保存cookie
        await context.storage_state(path=account_file)


class TiktokVideo(object):
    def __init__(self, title, file_path, tags, publish_date, account_file, thumbnail_path=None):
        self.title = title
        self.file_path = file_path
        self.tags = tags
        self.publish_date = publish_date
        self.thumbnail_path = thumbnail_path
        self.account_file = str(account_file)
        self.local_executable_path = LOCAL_CHROME_PATH
        self.headless = LOCAL_CHROME_HEADLESS
        self.locator_base = None
        self.cdp_url = None

    async def set_schedule_time(self, page, publish_date):
        schedule_input_element = self.locator_base.get_by_label('Schedule')
        await schedule_input_element.wait_for(state='visible')  # 确保按钮可见

        await schedule_input_element.click(force=True)
        if await self.locator_base.locator('div.TUXButton-content >> text=Allow').count():
            await self.locator_base.locator('div.TUXButton-content >> text=Allow').click()

        scheduled_picker = self.locator_base.locator('div.scheduled-picker')
        await scheduled_picker.locator('div.TUXInputBox').nth(1).click()

        calendar_month = await self.locator_base.locator(
            'div.calendar-wrapper span.month-title').inner_text()

        n_calendar_month = datetime.strptime(calendar_month, '%B').month

        schedule_month = publish_date.month

        if n_calendar_month != schedule_month:
            if n_calendar_month < schedule_month:
                arrow = self.locator_base.locator('div.calendar-wrapper span.arrow').nth(-1)
            else:
                arrow = self.locator_base.locator('div.calendar-wrapper span.arrow').nth(0)
            await arrow.click()

        # day set
        valid_days_locator = self.locator_base.locator(
            'div.calendar-wrapper span.day.valid')
        valid_days = await valid_days_locator.count()
        for i in range(valid_days):
            day_element = valid_days_locator.nth(i)
            text = await day_element.inner_text()
            if text.strip() == str(publish_date.day):
                await day_element.click()
                break
        # time set
        await scheduled_picker.locator('div.TUXInputBox').nth(0).click()

        hour_str = publish_date.strftime("%H")
        correct_minute = int(publish_date.minute / 5)
        minute_str = f"{correct_minute:02d}"

        hour_selector = f"span.tiktok-timepicker-left:has-text('{hour_str}')"
        minute_selector = f"span.tiktok-timepicker-right:has-text('{minute_str}')"

        # pick hour first
        await page.wait_for_timeout(1000)  # 等待500毫秒
        await self.locator_base.locator(hour_selector).click()
        # click time button again
        await page.wait_for_timeout(1000)  # 等待500毫秒
        # pick minutes after
        await self.locator_base.locator(minute_selector).click()

        # click title to remove the focus.
        # await self.locator_base.locator("h1:has-text('Upload video')").click()

    async def handle_upload_error(self, page):
        tiktok_logger.info("video upload error retrying.")
        await self._pick_video_file(page)

    async def _idle_select_visible(self, page) -> bool:
        """仍停在「选择视频」空态。"""
        for name in ("选择视频", "Select video", "选择文件", "Select file"):
            btn = page.get_by_role("button", name=name)
            try:
                if await btn.count() and await btn.first.is_visible():
                    return True
            except Exception:
                continue
        return False

    async def _upload_progress_visible(self, page) -> bool:
        markers = [
            'div.public-DraftEditor-content',
            'div[contenteditable="true"]',
            '[data-e2e="caption_container"]',
            'button[data-e2e="post_video_button"]',
            'div.button-group >> text=Post',
            'div.button-group >> text=发布',
            'text=编辑封面',
            'text=Edit cover',
            'text=描述',
            'text=Caption',
        ]
        for sel in markers:
            try:
                loc = page.locator(sel).first
                if await loc.count() and await loc.is_visible():
                    return True
            except Exception:
                continue
        return False

    async def _verify_upload_accepted(self, page, timeout_ms: int = 12000) -> bool:
        import time

        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            progress = await self._upload_progress_visible(page)
            idle = await self._idle_select_visible(page)
            if progress or not idle:
                return True
            await page.wait_for_timeout(400)
        return False

    async def _wait_upload_ui(self, page, timeout: int = 45000) -> None:
        """Studio 上传区：等中文/英文选文件按钮或 file input。"""
        import time

        deadline = time.monotonic() + timeout / 1000
        last_err = None
        while time.monotonic() < deadline:
            try:
                if await self._idle_select_visible(page):
                    tiktok_logger.info("Upload UI ready (select button).")
                    return
                file_n = await page.locator('input[type="file"]').count()
                if file_n:
                    tiktok_logger.info(f"Upload UI ready (file inputs={file_n}).")
                    return
            except Exception as exc:
                last_err = exc
            await page.wait_for_timeout(400)
        raise RuntimeError(
            f"TikTok 上传页已打开但找不到选文件控件（当前 URL: {page.url}）。"
            f"详情: {last_err or await self._upload_ui_snapshot(page)}"
        )

    async def _set_file_on_scope(self, scope, label: str, page) -> bool:
        """尝试该作用域内每一个 file input，成功后校验 UI 是否离开空态。"""
        loc = scope.locator('input[type="file"]')
        try:
            n = await loc.count()
        except Exception as exc:
            tiktok_logger.warning(f"  [-] count file inputs via {label} failed: {exc}")
            return False
        for i in range(n):
            item = loc.nth(i)
            try:
                accept = (await item.get_attribute("accept")) or ""
                await item.set_input_files(self.file_path)
                tiktok_logger.info(
                    f"  [-] set_input_files via {label}#{i} accept={accept!r}"
                )
                if await self._verify_upload_accepted(page):
                    tiktok_logger.info(f"  [-] upload accepted via {label}#{i}")
                    return True
                tiktok_logger.warning(
                    f"  [-] {label}#{i} set files but UI still on select screen"
                )
            except Exception as exc:
                tiktok_logger.warning(f"  [-] set_input_files via {label}#{i} failed: {exc}")
        return False

    async def _click_select_and_choose(self, page) -> bool:
        """点「选择视频」走 Playwright file chooser（中文 Studio 主路径）。"""
        names = ("选择视频", "Select video", "选择文件", "Select file")
        for name in names:
            btn = page.get_by_role("button", name=name)
            try:
                if await btn.count() == 0:
                    continue
                target = btn.first
                if not await target.is_visible():
                    continue
                tiktok_logger.info(f"  [-] clicking select button: {name}")
                async with page.expect_file_chooser(timeout=12000) as fc_info:
                    await target.click(timeout=8000)
                file_chooser = await fc_info.value
                await file_chooser.set_files(self.file_path)
                if await self._verify_upload_accepted(page, timeout_ms=20000):
                    tiktok_logger.info(f"  [-] video accepted after clicking {name}")
                    return True
                tiktok_logger.warning(
                    f"  [-] clicked {name} + set files, but UI still idle"
                )
            except Exception as exc:
                tiktok_logger.warning(f"  [-] file chooser via button {name!r} failed: {exc}")
        return False

    async def _pick_video_file(self, page) -> None:
        """中文 Studio 优先点「选择视频」；set_input_files 须校验 UI 真正离开空态。"""
        if not Path(self.file_path).is_file():
            raise FileNotFoundError(f"视频文件不存在: {self.file_path}")

        snap = await self._upload_ui_snapshot(page)
        tiktok_logger.info(f"  [-] upload UI before pick: {snap}")

        # 1) 点选按钮 + file chooser（截图场景主路径）
        if await self._click_select_and_choose(page):
            return

        # 2) 逐个 file input 注入并校验
        if await self._set_file_on_scope(page, "page", page):
            return
        for frame in page.frames:
            if frame == page.main_frame:
                continue
            try:
                if await self._set_file_on_scope(frame, f"frame:{frame.url[:48]}", page):
                    return
            except Exception:
                continue
        if self.locator_base is not None and self.locator_base is not page:
            if await self._set_file_on_scope(self.locator_base, "locator_base", page):
                return

        # 3) 再试一次点选（可能首次 React 未挂好）
        await page.wait_for_timeout(1500)
        if await self._click_select_and_choose(page):
            return

        raise RuntimeError(
            "无法把视频真正送进 Studio（页面仍停在「选择视频」）。"
            f" 页面摘要: {await self._upload_ui_snapshot(page)}"
        )

    async def _upload_ui_snapshot(self, page) -> str:
        try:
            info = await page.evaluate(
                """() => ({
                  url: location.href,
                  files: [...document.querySelectorAll('input[type=file]')].map(i => ({
                    accept: i.accept || '',
                    id: i.id || '',
                    cls: (i.className || '').toString().slice(0, 60),
                  })),
                  buttons: [...document.querySelectorAll('button')]
                    .slice(0, 40)
                    .map(b => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim().slice(0, 48))
                    .filter(Boolean),
                  iframes: document.querySelectorAll('iframe').length,
                })"""
            )
            return str(info)[:800]
        except Exception as exc:
            return f"(snapshot failed: {exc})"

    async def upload(self, playwright: Playwright) -> None:
        account_path = Path(self.account_file)
        if not account_path.is_file():
            raise FileNotFoundError(f"TikTok cookie 不存在: {self.account_file}")

        if self.local_executable_path:
            launch_kwargs = {
                "headless": self.headless,
                "executable_path": self.local_executable_path,
            }
        else:
            launch_kwargs = {
                "headless": self.headless,
                "channel": "chromium",
            }

        browser, context, using_cdp = await attach_or_launch_context(
            playwright,
            account_file=str(account_path),
            headless=self.headless,
            cdp_url=getattr(self, "cdp_url", None),
            launch_kwargs=launch_kwargs,
            activate_url="https://www.tiktok.com/tiktokstudio/upload" if getattr(self, "cdp_url", None) else None,
        )
        if not using_cdp:
            context = await set_init_script(context)

        try:
            page = context.pages[0] if (using_cdp and context.pages) else await context.new_page()

            if not using_cdp:
                # change language to eng first（本机 CDP 档案通常已是英文/已登录，跳过）
                await self.change_language(page)

            await page.goto("https://www.tiktok.com/tiktokstudio/upload")
            tiktok_logger.info(f'[+]Uploading-------{self.title}.mp4')

            cur = (page.url or "").lower()
            if "login" in cur or "signup" in cur:
                raise RuntimeError(
                    "TikTok 打开上传页仍在登录页。请在账号管理重新扫码登录该账号后再发布"
                    "（并保持与登录时相同的 Clash 节点）。"
                )

            try:
                await page.wait_for_url(
                    re.compile(r".*tiktok\.com/tiktokstudio/upload.*"),
                    timeout=20000,
                )
            except Exception:
                cur2 = (page.url or "").lower()
                if "login" in cur2 or "signup" in cur2:
                    raise RuntimeError(
                        "TikTok 会话无效，已跳到登录页。请重新登录该账号后再发布。"
                    )
                raise RuntimeError(f"未能进入上传页，当前 URL: {page.url}")

            await self._wait_upload_ui(page)
            await self.choose_base_locator(page)
            await self._pick_video_file(page)

            await self.add_title_tags(page)
            # detect upload status
            await self.detect_upload_status(page)
            if self.thumbnail_path:
                tiktok_logger.info(f'[+] Uploading thumbnail file {self.title}.png')
                await self.upload_thumbnails(page)

            # P1 产品路径默认立即发布；publish_date==0 跳过定时
            if self.publish_date not in (0, None, False) and self.publish_date != 0:
                await self.set_schedule_time(page, self.publish_date)

            await self.click_publish(page)
            tiktok_logger.success(f"video_id: {await self.get_last_video_id(page)}")

            try:
                await context.storage_state(path=str(account_path))
                tiktok_logger.info('  [-] update cookie！')
            except Exception as exc:
                tiktok_logger.warning(f"  [-] cookie sync skipped: {exc}")
            await asyncio.sleep(2)
        finally:
            await cleanup_browser(browser, context, using_cdp)

    async def add_title_tags(self, page):
        editors = [
            'div.public-DraftEditor-content',
            'div[contenteditable="true"]',
            '[data-e2e="caption_container"] div[contenteditable="true"]',
            'div[role="textbox"]',
        ]
        editor_locator = None
        for sel in editors:
            loc = self.locator_base.locator(sel).first
            try:
                if await loc.count() and await loc.is_visible():
                    editor_locator = loc
                    break
            except Exception:
                continue
        if editor_locator is None:
            tiktok_logger.warning("  [-] caption editor not found; skip title/tags")
            return

        await editor_locator.click()

        await page.keyboard.press("End")

        await page.keyboard.press("Control+A")

        await page.keyboard.press("Delete")

        await page.keyboard.press("End")

        await page.wait_for_timeout(1000)  # 等待1秒

        await page.keyboard.insert_text(self.title)
        await page.wait_for_timeout(1000)  # 等待1秒
        await page.keyboard.press("End")

        await page.keyboard.press("Enter")

        # tag part
        for index, tag in enumerate(self.tags, start=1):
            tiktok_logger.info("Setting the %s tag" % index)
            await page.keyboard.press("End")
            await page.wait_for_timeout(1000)  # 等待1秒
            await page.keyboard.insert_text("#" + tag + " ")
            await page.keyboard.press("Space")
            await page.wait_for_timeout(1000)  # 等待1秒

            await page.keyboard.press("Backspace")
            await page.keyboard.press("End")

    async def upload_thumbnails(self, page):
        await self.locator_base.locator(".cover-container").click()
        await self.locator_base.locator(".cover-edit-container >> text=Upload cover").click()
        async with page.expect_file_chooser() as fc_info:
            await self.locator_base.locator(".upload-image-upload-area").click()
            file_chooser = await fc_info.value
            await file_chooser.set_files(self.thumbnail_path)
        await self.locator_base.locator('div.cover-edit-panel:not(.hide-panel)').get_by_role(
            "button", name="Confirm").click()
        await page.wait_for_timeout(3000)  # wait 3s, fix it later

    async def change_language(self, page):
        # set the language to english
        await page.goto("https://www.tiktok.com")
        await page.wait_for_load_state('domcontentloaded')
        await page.wait_for_selector('[data-e2e="nav-more-menu"]')
        # 已经设置为英文, 省略这个步骤
        if await page.locator('[data-e2e="nav-more-menu"]').text_content() == "More":
            return

        await page.locator('[data-e2e="nav-more-menu"]').click()
        await page.locator('[data-e2e="language-select"]').click()
        await page.locator('#creator-tools-selection-menu-header >> text=English (US)').click()

    async def click_publish(self, page):
        import time

        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                for sel in (
                    'button[data-e2e="post_video_button"]',
                    'div.button-group button:has-text("Post")',
                    'div.button-group button:has-text("发布")',
                    'button:has-text("Post")',
                    'button:has-text("发布")',
                    'div.button-group button',
                ):
                    publish_button = self.locator_base.locator(sel).first
                    if await publish_button.count() == 0:
                        continue
                    disabled = await publish_button.get_attribute("disabled")
                    aria = await publish_button.get_attribute("aria-disabled")
                    if disabled is not None or aria == "true":
                        continue
                    await publish_button.click()
                    break

                await page.wait_for_url(
                    re.compile(r".*tiktok\.com/tiktokstudio/content.*"),
                    timeout=5000,
                )
                tiktok_logger.success("  [-] video published success")
                return
            except Exception as e:
                tiktok_logger.info(f"  [-] video publishing… ({e})")
                await asyncio.sleep(0.8)
        raise RuntimeError("点击发布后超时，未进入内容页。请检查 Chrome 中是否弹出确认框或风控提示。")

    async def get_last_video_id(self, page):
        try:
            await page.wait_for_selector(
                'div[data-tt="components_PostTable_Container"], a[href*="/video/"]',
                timeout=15000,
            )
        except Exception:
            return None
        video_list_locator = self.locator_base.locator(
            'div[data-tt="components_PostTable_Container"] '
            'div[data-tt="components_PostInfoCell_Container"] a'
        )
        if await video_list_locator.count():
            first_video_obj = await video_list_locator.nth(0).get_attribute('href')
            video_id = re.search(r'video/(\d+)', first_video_obj).group(1) if first_video_obj else None
            return video_id
        return None


    async def detect_upload_status(self, page):
        import time

        deadline = time.monotonic() + 300
        retried_pick = False
        while time.monotonic() < deadline:
            try:
                # 仍停在「选择视频」= 文件根本没进上传管线，立即重试/失败
                if await self._idle_select_visible(page):
                    if not retried_pick:
                        tiktok_logger.warning(
                            "  [-] still on select-video screen; re-picking file…"
                        )
                        retried_pick = True
                        await self._pick_video_file(page)
                        continue
                    raise RuntimeError(
                        "视频未能进入上传流程，页面仍显示「选择视频」。"
                        f" {await self._upload_ui_snapshot(page)}"
                    )

                post_btns = [
                    'button[data-e2e="post_video_button"]',
                    'div.button-group > button >> text=Post',
                    'div.button-group > button >> text=发布',
                    'button:has-text("Post")',
                    'button:has-text("发布")',
                ]
                ready = False
                for sel in post_btns:
                    loc = self.locator_base.locator(sel).first
                    if await loc.count() == 0:
                        continue
                    disabled = await loc.get_attribute("disabled")
                    aria = await loc.get_attribute("aria-disabled")
                    if disabled is None and aria != "true":
                        ready = True
                        break
                if ready:
                    tiktok_logger.info("  [-]video uploaded.")
                    return
                tiktok_logger.info("  [-] video uploading...")
                await asyncio.sleep(2)
                if await self.locator_base.locator(
                        'button[aria-label="Select file"], button:has-text("Select file"), button:has-text("选择文件")'
                ).count():
                    tiktok_logger.info("  [-] found some error while uploading now retry...")
                    await self.handle_upload_error(page)
            except RuntimeError:
                raise
            except Exception:
                tiktok_logger.info("  [-] video uploading...")
                await asyncio.sleep(2)
        raise RuntimeError("等待视频上传处理超时（Post 按钮一直不可用）。")

    async def choose_base_locator(self, page):
        if await page.locator('iframe[data-tt="Upload_index_iframe"]').count():
            self.locator_base = page.frame_locator(Tk_Locator.tk_iframe)
            return
        n = await page.locator("iframe").count()
        for i in range(n):
            fl = page.frame_locator("iframe").nth(i)
            try:
                if await fl.locator('input[type="file"]').count():
                    self.locator_base = fl
                    return
            except Exception:
                continue
        # 新版 Studio 多数不再套 Upload_index iframe
        self.locator_base = page

    async def main(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)
