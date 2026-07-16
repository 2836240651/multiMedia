# 本机登录助手便携包 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 运营机无系统 Python/可不依赖系统 Chrome 时，解压 GitHub 上的完整便携 zip → 双击 SETUP 即可用；网页「下载助手」跳转可配置的 GitHub latest（或固定）资源。

**Architecture:** 发布机构建 `artifacts/automedia-login-agent.zip`（嵌入式 Python + Chrome for Testing + 助手脚本）；上传 GitHub Releases。业务后端只暴露 `LOGIN_AGENT_DOWNLOAD_URL` 经 `/login-agent/installer-info` 返回；前端跳转下载。运行时 `resolve-python` / `visible_chrome` / seed 优先包内 runtime。

**Tech Stack:** Flask、Vue、Windows bat/vbs、Python embeddable、Chrome for Testing、pytest、GitHub Releases。

## Global Constraints

- Spec: `docs/superpowers/specs/2026-07-16-login-agent-portable-design.md`
- Windows only；不经 Flask 推送数百 MB zip
- 下载：可配置 `LOGIN_AGENT_DOWNLOAD_URL`；**推荐**指向 GitHub `releases/latest/download/automedia-login-agent.zip`；空字符串=未配置（503）
- 便携包有 `runtime/python/` 时禁止回落系统 Python
- 包内 Chrome = Chrome for Testing；`LOCAL_CHROME_PATH` 相对包根可解析，禁止写死开发机盘符
- 禁止把生产带密钥的 `conf.py` 原样打进包
- 旧脚本-only zip 停发为默认下载；`build_login_agent_zip()` 仅调试保留
- 公开 Release asset；私有仓 token 方案本阶段非目标
- 用户未明确要求时不要 push；commit 仅在执行计划且用户允许时按步骤做

## File Map

| File | Role |
|------|------|
| `conf.example.py` | 增加 `LOGIN_AGENT_DOWNLOAD_URL`（及可选 page URL） |
| `myUtils/login_agent_installer.py` | `get_installer_info()`；保留调试用 `build_login_agent_zip` |
| `sau_backend.py` | `GET /login-agent/installer-info`；旧 installer 返回 JSON 指引或 410 |
| `sau_frontend/.../AccountManagement.vue` | 跳转 GitHub，禁止整包 blob |
| `scripts/resolve-python.bat` | runtime 优先 / 有 runtime 缺文件则硬失败 |
| `SETUP.bat` / `AutoMedia抖音助手.bat` | 零 pip；失败文案 |
| `utils/visible_chrome.py` | 包内 chrome 解析 |
| `utils/agent_browser.py` | seed 用 `executable_path`（包内/LOCAL）而非仅 `channel=chrome` |
| `scripts/build_portable_agent.py` | 构建便携 zip + meta |
| `scripts/portable_agent_manifest.py` | 打进包的文件清单（单一来源） |
| `artifacts/` | gitignore 构建产物 |
| `tests/test_login_agent_installer_info.py` | URL/503 |
| `tests/test_visible_chrome_resolve.py` | 解析优先级 |
| `uploader/tk_uploader/main_chrome.py` | TikTok 发布；**须与 patchright 对齐**（见 Task 5b） |
| `scripts/requirements-agent.txt` | 便携包 pip 依赖单一来源 |
| `使用说明` / README in zip | 运营步骤 |

## Release Gate（上线顺序）

**禁止**在 GitHub Release 上传完成前，把生产 `LOGIN_AGENT_DOWNLOAD_URL` 指到 latest（否则运营点下载会 404）。

推荐顺序：

1. Task 7 打出 zip → Task 9 上传 Release  
2. 再配置 `LOGIN_AGENT_DOWNLOAD_URL`（生产 `conf.py` 或 Docker 环境变量）  
3. 最后上线 Task 1+2 的前端跳转（或同批上线但先人工验证 Release 可下载）

---

### Task 1: installer-info 配置与后端接口

**Files:**
- Modify: `conf.example.py`
- Modify: `myUtils/login_agent_installer.py`
- Modify: `sau_backend.py`（约 604–616 行附近）
- Create: `tests/test_login_agent_installer_info.py`

**Interfaces:**
- Produces: `get_installer_info() -> dict` with keys `download_url: str`, `page_url: str | None`, `configured: bool`
- Produces: `GET /login-agent/installer-info` → `{code, msg, data}`；未配置时 HTTP 503

- [ ] **Step 1: Write failing tests**

```python
# tests/test_login_agent_installer_info.py
from unittest.mock import patch

import myUtils.login_agent_installer as inst


def test_get_installer_info_reads_conf():
    with patch.object(
        inst,
        "_read_download_url",
        return_value="https://github.com/org/repo/releases/latest/download/automedia-login-agent.zip",
    ), patch.object(inst, "_read_page_url", return_value=None):
        info = inst.get_installer_info()
    assert info["configured"] is True
    assert info["download_url"].endswith("automedia-login-agent.zip")
    assert info["page_url"] is None


def test_get_installer_info_empty():
    with patch.object(inst, "_read_download_url", return_value=""):
        info = inst.get_installer_info()
    assert info["configured"] is False
    assert info["download_url"] == ""
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
pytest tests/test_login_agent_installer_info.py -v
```

Expected: FAIL（`get_installer_info` 未定义）

- [ ] **Step 3: Implement config helpers + get_installer_info**

在 `conf.example.py` 追加：

```python
# 本机助手便携包下载（GitHub Releases）；空字符串=未配置
# 默认示例（按实际仓库改）：
# LOGIN_AGENT_DOWNLOAD_URL = "https://github.com/<org>/<repo>/releases/latest/download/automedia-login-agent.zip"
LOGIN_AGENT_DOWNLOAD_URL = ""
LOGIN_AGENT_DOWNLOAD_PAGE_URL = ""  # 可选：Release 页；空则前端只用 download_url
```

在 `myUtils/login_agent_installer.py` 增加（保留现有 `build_login_agent_zip`）：

```python
import os
from typing import Any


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
```

- [ ] **Step 4: Wire Flask routes**

```python
from myUtils.login_agent_installer import get_installer_info

@app.route('/login-agent/installer-info', methods=['GET'])
@login_required
def login_agent_installer_info():
    info = get_installer_info()
    if not info["configured"]:
        return jsonify({
            "code": 503,
            "msg": "助手下载地址未配置，请联系管理员设置 LOGIN_AGENT_DOWNLOAD_URL",
            "data": None,
        }), 503
    return jsonify({"code": 200, "msg": "ok", "data": info}), 200


@app.route('/login-agent/installer', methods=['GET'])
@login_required
def login_agent_installer():
    return jsonify({
        "code": 410,
        "msg": "请使用 /login-agent/installer-info 获取 GitHub 下载地址",
        "data": get_installer_info(),
    }), 410
```

同步：若本地 `conf.py` 已存在，手工补上两个配置项（不要提交密钥）。**Docker 部署优先用环境变量** `LOGIN_AGENT_DOWNLOAD_URL`，避免镜像内写死仓库地址。

- [ ] **Step 5: Run tests — expect PASS**

```bash
pytest tests/test_login_agent_installer_info.py -v
```

- [ ] **Step 6: Commit**（若用户允许）

```bash
git add conf.example.py myUtils/login_agent_installer.py sau_backend.py tests/test_login_agent_installer_info.py
git commit -m "feat(login-agent): expose GitHub download URL via installer-info"
```

---

### Task 2: 前端改为跳转 GitHub

**Files:**
- Modify: `sau_frontend/src/views/AccountManagement.vue`（模板提示 + `downloadLoginAgent`）

**Interfaces:**
- Consumes: `GET /login-agent/installer-info` → `data.download_url`、`data.page_url`（可选回退）

**注意：** `request.js` 的 error 拦截器已对 503 弹过 `ElMessage`；`catch` 里**不要再弹**（只 `console.error`）。`window.open` 必须在用户点击的**同步**阶段发起，避免弹窗拦截。

- [ ] **Step 1: Update panel copy**

将「首次使用」文案改为：下载完整便携包（含运行时与 Chrome）→ 解压 → SETUP → 连接助手；无需安装 Python。

- [ ] **Step 2: Replace downloadLoginAgent**

```javascript
const downloadLoginAgent = async () => {
  if (agentDownloading.value) return
  agentDownloading.value = true
  // 同步开窗，避免 await 后被浏览器拦截
  const popup = window.open('about:blank', '_blank')
  try {
    const res = await http.get('/login-agent/installer-info')
    if (res.code !== 200 || !res.data?.download_url) {
      popup?.close()
      ElMessage.error(res.msg || '助手下载地址未配置')
      return
    }
    const target = res.data.download_url
    if (popup && !popup.closed) {
      popup.location.href = target
    } else {
      // 弹窗被拦：用 a 标签回退
      const link = document.createElement('a')
      link.href = target
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      link.click()
    }
    ElMessage.success('已打开下载页，请保存 zip 后解压并双击 SETUP.bat')
  } catch (error) {
    popup?.close()
    console.error('下载助手失败:', error)
    // 503 等已由 request 拦截器提示，此处不重复 ElMessage
  } finally {
    agentDownloading.value = false
  }
}
```

删除对 `/login-agent/installer` 的 `fetch` + `blob` 逻辑。

- [ ] **Step 3: Manual smoke**

配置临时 `LOGIN_AGENT_DOWNLOAD_URL`（任意 https）→ 点「下载助手」应新开标签；清空配置应看到**一次** 503 文案（非双 toast）。

- [ ] **Step 4: Commit**（若用户允许）

```bash
git add sau_frontend/src/views/AccountManagement.vue
git commit -m "feat(frontend): open GitHub agent zip instead of blob download"
```

---

### Task 3: resolve-python + SETUP 运营零环境

**Files:**
- Modify: `scripts/resolve-python.bat`
- Modify: `SETUP.bat`（及若共用逻辑的 `AutoMedia抖音助手.bat`）
- Modify: `scripts/start-login-agent.bat`（便携包内跳过 pip）

**Interfaces:**
- Produces: `PY` env var；便携标记 = 存在 `runtime\python\`

- [ ] **Step 1: Rewrite resolve-python.bat**

```bat
@echo off
set "ROOT=%~dp0.."
if exist "%ROOT%\runtime\python\python.exe" (
  set "PY=%ROOT%\runtime\python\python.exe"
  exit /b 0
)
if exist "%ROOT%\runtime\python\" (
  echo Portable runtime\python found but python.exe missing.
  echo Re-download the full automedia-login-agent.zip.
  exit /b 1
)
where python >nul 2>&1 && (set "PY=python" & exit /b 0)
where py >nul 2>&1 && (set "PY=py -3" & exit /b 0)
echo Python not found. Use the full portable zip, or install Python for dev source mode.
exit /b 1
```

- [ ] **Step 2: SETUP.bat — 便携包跳过 pip**

```bat
if exist "runtime\python\python.exe" (
  echo Portable runtime detected — skip pip install.
) else (
  echo [1/4] Installing dependencies...
  "%PY%" -m pip install -q -r scripts\requirements-agent.txt
  if errorlevel 1 goto fail
)
```

`:fail` 文案改为缺 runtime/chrome / 看 `%TEMP%\automedia-agent.log`，去掉「Install Python 3.10+」作为主提示。

- [ ] **Step 2b: SETUP.bat — 便携包校验 Chrome（spec §2.2）**

便携包检测到 `runtime\python\python.exe` 时，**必须**同时存在 `runtime\chrome\**\chrome.exe`，否则直接 `goto fail`：

```bat
if exist "runtime\python\python.exe" (
  echo Portable runtime detected — skip pip install.
  set "CHROME_OK="
  for /r "runtime\chrome" %%F in (chrome.exe) do set "CHROME_OK=1"
  if not defined CHROME_OK (
    echo Missing runtime\chrome\chrome.exe — re-download the full zip.
    goto fail
  )
) else (
  ...
)
```

- [ ] **Step 3: start-login-agent.bat**

若存在 `runtime\python\python.exe`，跳过 `pip install` 与 `import patchright` 失败时的安装分支；直接启动。

- [ ] **Step 4: Dev smoke**

源码树（无 `runtime\`）仍能 `resolve-python` 到系统 Python。

- [ ] **Step 5: Commit**（若用户允许）

```bash
git add scripts/resolve-python.bat SETUP.bat AutoMedia抖音助手.bat scripts/start-login-agent.bat
git commit -m "fix(login-agent): prefer portable runtime and skip pip on ops machines"
```

---

### Task 4: 包内 Chrome 解析

**Files:**
- Modify: `utils/visible_chrome.py`（`resolve_chrome_executable`）
- Create: `tests/test_visible_chrome_resolve.py`

**Interfaces:**
- Produces: `resolve_chrome_executable() -> str`
- Priority: `LOCAL_CHROME_PATH`（存在）→ 相对 `BASE_DIR` 的 `runtime/chrome/**/chrome.exe` → 系统默认路径

- [ ] **Step 1: Failing tests**

```python
# tests/test_visible_chrome_resolve.py
from pathlib import Path

from utils import visible_chrome as vc


def test_prefers_configured_path(tmp_path, monkeypatch):
    chrome = tmp_path / "chrome.exe"
    chrome.write_bytes(b"x")
    monkeypatch.setattr(vc, "_configured_chrome_path", lambda: str(chrome))
    monkeypatch.setattr(vc, "_base_dir", lambda: tmp_path)
    assert Path(vc.resolve_chrome_executable()) == chrome


def test_finds_runtime_chrome_under_base(tmp_path, monkeypatch):
    target = tmp_path / "runtime" / "chrome" / "chrome.exe"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x")
    monkeypatch.setattr(vc, "_configured_chrome_path", lambda: "")
    monkeypatch.setattr(vc, "_base_dir", lambda: tmp_path)
    monkeypatch.setattr(vc, "_system_chrome_path", lambda: "")
    assert Path(vc.resolve_chrome_executable()) == target
```

实现时拆出 `_configured_chrome_path` / `_base_dir` / `_system_chrome_path` 便于单测。

- [ ] **Step 2: Implement resolve**

```python
def _iter_portable_chrome_candidates(base: Path) -> list[Path]:
    root = base / "runtime" / "chrome"
    if not root.is_dir():
        return []
    return sorted(root.glob("**/chrome.exe"), key=lambda p: len(p.parts))


def resolve_chrome_executable() -> str:
    configured = (_configured_chrome_path() or "").strip()
    base = Path(_base_dir())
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
```

- [ ] **Step 3: pytest PASS**

```bash
pytest tests/test_visible_chrome_resolve.py -v
```

- [ ] **Step 4: Commit**（若用户允许）

```bash
git add utils/visible_chrome.py tests/test_visible_chrome_resolve.py
git commit -m "feat(login-agent): resolve portable Chrome under runtime/chrome"
```

---

### Task 5: seed 路径使用包内 Chrome

**Files:**
- Modify: `utils/agent_browser.py`（`seed_chrome_profile_with_cookies`）
- Create: `tests/test_agent_browser_seed_chrome.py`

**Interfaces:**
- 当 `resolve_chrome_executable()` 非空：`launch_persistent_context` 使用 `executable_path=...`，不要依赖系统 `channel="chrome"`
- 当为空：回落 `channel="chrome"`（开发机）

- [ ] **Step 1: Extract helper**

```python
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
```

`seed_chrome_profile_with_cookies` 改为调用该 helper。

- [ ] **Step 2: Unit test** — monkeypatch `resolve_chrome_executable` 返回假路径 → kwargs 含 `executable_path`、无 `channel`。

- [ ] **Step 3: Commit**（若用户允许）

```bash
git add utils/agent_browser.py tests/test_agent_browser_seed_chrome.py
git commit -m "fix(login-agent): seed profiles with portable Chrome executable"
```

---

### Task 5b: TikTok 路径对齐 patchright（阻塞项）

**问题：** `uploader/tk_uploader/main_chrome.py` 使用 `playwright.async_api`，而便携包只装 `requirements-agent.txt`（含 `patchright`，**无** `playwright`）。运营机发 TikTok 会 `ModuleNotFoundError`。

**选定方案（推荐）：** 将 `main_chrome.py` 的 `playwright` import 改为 `patchright`（与抖音/快手/小红书 uploader 一致），**不**再向便携包额外塞 `playwright` 包。

**Files:**
- Modify: `uploader/tk_uploader/main_chrome.py`
- Test: 至少 staging 内 import smoke

- [ ] **Step 1: Replace imports**

```python
# from playwright.async_api import Playwright, async_playwright
from patchright.async_api import Playwright, async_playwright
```

- [ ] **Step 2: 确认 launch 仍走 `LOCAL_CHROME_PATH` / `executable_path`（Task 4 解析结果）**

- [ ] **Step 3: Import smoke**

```bash
python -c "from uploader.tk_uploader.main_chrome import TiktokVideo"
```

- [ ] **Step 4: Commit**（若用户允许）

```bash
git add uploader/tk_uploader/main_chrome.py
git commit -m "fix(tiktok): use patchright in main_chrome for portable agent"
```

---

### Task 6: 便携包文件清单

**Files:**
- Create: `scripts/portable_agent_manifest.py`
- Create: `tests/test_portable_agent_manifest.py`

**Interfaces:**
- Produces: `iter_portable_files(app_root: Path) -> list[Path]`
- 必须覆盖登录/发布路径（含 `uploader/tk_uploader/main_chrome.py`、小红书/视频号/快手/抖音 uploader、相关 `utils/*`）

- [ ] **Step 1: Write manifest** — 显式路径列表 + `utils/` rglob（排除 `__pycache__`）。

- [ ] **Step 2: Test** — 结果必须包含：

```python
needed = {
    "scripts/douyin_login_agent.py",
    "utils/visible_chrome.py",
    "utils/agent_browser.py",
    "utils/log.py",
    "uploader/douyin_uploader/main.py",
    "uploader/xiaohongshu_uploader/main.py",
    "uploader/tencent_uploader/main.py",
    "uploader/ks_uploader/main.py",
    "uploader/tk_uploader/main_chrome.py",
    "uploader/tk_uploader/tk_config.py",
}
```

- [ ] **Step 3: Commit**（若用户允许）

```bash
git add scripts/portable_agent_manifest.py tests/test_portable_agent_manifest.py
git commit -m "chore(login-agent): define portable package file manifest"
```

---

### Task 7: build_portable_agent.py

**Files:**
- Create: `scripts/build_portable_agent.py`
- Modify: `.gitignore`（确保 `artifacts/`）
- Create: `tests/test_build_portable_agent_conf.py`（只测 conf 生成，不网上下载）

**Interfaces:**
- CLI: `python scripts/build_portable_agent.py [--out artifacts] [--skip-download]`
- 产出: `artifacts/automedia-login-agent.zip`、`artifacts/automedia-login-agent.meta.json`
- 脚本顶部 pin：`PYTHON_EMBED_VERSION`、`CHROME_FOR_TESTING_VERSION`（首次成功构建后写入实值）

- [ ] **Step 1: Implement build stages**

1. staging：`artifacts/staging/automedia-login-agent/`
2. Python embeddable → `runtime/python/`：
   - 解压 embed zip
   - 编辑 `python*._pth`：取消注释 `import site`（或追加 `import site` 行）
   - 运行 get-pip → `pip install -r scripts/requirements-agent.txt`（目标为 embed 的 `python.exe`）
   - **构建后 smoke：** `"runtime/python/python.exe" -c "import patchright; import cv2"`
3. Chrome for Testing win64 → `runtime/chrome/`（保留官方子目录，确保存在 `chrome.exe`）
4. 按 manifest 拷贝；**生成**安全便携 `conf.py`（`BASE_DIR`=包根；`LOCAL_CHROME_PATH`=相对路径指向 chrome.exe；不复制生产 conf）
5. 预建 `cookiesFile/chrome_profiles/.gitkeep` 或空目录
6. `使用说明.txt`（含：升级请覆盖原目录并再跑 SETUP；杀软加白；需 VC++ 运行库若 import 失败）
7. zip + meta（sha256、size、python/chrome 版本）

`--skip-download`：只重打业务文件（runtime 已存在时）。

- [ ] **Step 2: Unit test conf writer**

- [ ] **Step 3: Post-build import smoke（阻塞）**

在 staging 目录执行：

```bash
runtime/python/python.exe -c "import patchright; from uploader.tk_uploader.main_chrome import TiktokVideo; from utils.visible_chrome import resolve_chrome_executable; print(resolve_chrome_executable())"
```

- [ ] **Step 4: Local full build（人工）**

```bash
python scripts/build_portable_agent.py
```

- [ ] **Step 5: Commit 脚本**（不要 commit zip）

```bash
git add scripts/build_portable_agent.py tests/test_build_portable_agent_conf.py .gitignore
git commit -m "feat(login-agent): add portable agent build script"
```

---

### Task 8: 验收清单与发布注释

**Files:**
- Create: `docs/superpowers/checklists/2026-07-16-login-agent-portable-acceptance.md`
- Modify: `conf.example.py` 注释（latest URL 格式 + Release 上传）

- [ ] **Step 1: Checklist** 含：

- Release 已上传且 asset 名为 `automedia-login-agent.zip`
- `gh release upload` 或网页上传步骤（见 Task 9）
- 配置 URL **晚于** Release 上线（Release Gate）
- 网页跳转下载成功（非 blob）
- 干净 Windows（无 Python）：解压 SETUP → health
- 连接助手 + 抖音登录弹包内 Chrome
- TikTok 发布路径 `import TiktokVideo` 不报错（Task 5b）
- 未配置 URL → 503 **单次**提示
- 升级：覆盖原目录 + 再跑 SETUP
- 若 `import cv2` 失败：安装 VC++ 2015–2022 x64 运行库后重试

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/checklists/2026-07-16-login-agent-portable-acceptance.md conf.example.py
git commit -m "docs(login-agent): portable package acceptance checklist"
```

---

### Task 9: 端到端验收（人工）

- [ ] **Step 1:** `python scripts/build_portable_agent.py` 全量构建  
- [ ] **Step 2:** 上传 GitHub Release（asset 名 `automedia-login-agent.zip`）

```bash
# 示例（按实际 org/repo/tag 改）
gh release create agent-YYYYMMDD --title "AutoMedia Login Agent" --notes "Portable agent with Python + Chrome"
gh release upload agent-YYYYMMDD artifacts/automedia-login-agent.zip --clobber
# 或将 Release 标为 latest（GitHub UI 或 gh release edit）
```

- [ ] **Step 3:** 人工打开 `https://github.com/<org>/<repo>/releases/latest/download/automedia-login-agent.zip` 确认可下  
- [ ] **Step 4:** 配置 `LOGIN_AGENT_DOWNLOAD_URL`（conf 或 `LOGIN_AGENT_DOWNLOAD_URL` 环境变量）  
- [ ] **Step 5:** 按 Task 8 checklist 在干净运营机勾选  
- [ ] **Step 6:** 回写 `build_portable_agent.py` 顶部 pin 的 Python/Chrome 版本常量

---

## Spec coverage

| Spec 项 | Task |
|---------|------|
| 便携布局 / SETUP | 3, 7 |
| SETUP 校验 Chrome | 3 Step 2b |
| 包内 Python + 零 pip | 3, 7 |
| 包内 Chrome | 4, 5, 7 |
| GitHub + 可配置 latest | 1, 2, 8, 9 |
| Release Gate | Release Gate, 9 |
| 前端跳转非 blob | 2 |
| 弹窗/503 体验 | 2 |
| 不直出大包 | 1 |
| resolve-python 硬失败 | 3 |
| seed 包内 chrome | 5 |
| TikTok patchright | 5b |
| 完整清单 | 6 |
| embeddable / VC++ | 7, 8 |
| 验收 | 8, 9 |

## Review fixes applied (2026-07-16)

| 审查项 | 计划补丁 |
|--------|----------|
| TikTok 缺 playwright | Task 5b：main_chrome → patchright |
| 弹窗拦截 | Task 2：同步 `window.open` + a 标签回退 |
| 503 双 toast | Task 2：catch 不再 ElMessage |
| SETUP 未验 Chrome | Task 3 Step 2b |
| 上线 404 | Release Gate + Task 9 顺序 |
| 清单过窄 | Task 6 扩展 needed |
| embed / VC++ | Task 7 细化 + Task 8 验收 |
