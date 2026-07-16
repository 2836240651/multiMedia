"""构建便携助手 zip（嵌入式 Python + Chrome for Testing + 助手脚本）。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.portable_agent_manifest import iter_portable_files  # noqa: E402

PYTHON_EMBED_VERSION = "3.11.9"
CHROME_FOR_TESTING_VERSION = "131.0.6778.204"

README = """AutoMedia 本机浏览器助手（便携完整包）

【只需操作一次】
1. 解压本 zip 到固定目录（升级请覆盖原目录并再跑 SETUP.bat）
2. 双击 SETUP.bat（或 AutoMedia抖音助手.bat）
3. 回到网页点「连接助手」

本包已含 Python 运行时与 Chrome，无需安装系统 Python。
支持：小红书 / 视频号 / 抖音 / 快手 / TikTok
一账号一 Chrome 档案；开机可自启。
若杀软拦截，请将解压目录加入白名单。
若 import 失败，可安装 Microsoft VC++ 2015-2022 x64 运行库后重试。
"""


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"download {url}")
    with urllib.request.urlopen(url, timeout=120) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)


def _enable_embed_site(runtime_python: Path) -> None:
    for pth in runtime_python.glob("python*._pth"):
        lines: list[str] = []
        seen_site = False
        for raw in pth.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                if line == "#import site":
                    lines.append("import site")
                    seen_site = True
                continue
            if line == "import site":
                seen_site = True
            lines.append(line)
        if not seen_site:
            lines.append("import site")
        for extra in (".", "Lib\\site-packages", "Scripts"):
            if extra not in lines:
                lines.append(extra)
        pth.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _setup_embed_python(runtime_python: Path) -> None:
    embed_zip = runtime_python.parent / "python-embed.zip"
    url = (
        f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/"
        f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip"
    )
    if not (runtime_python / "python.exe").exists():
        _download(url, embed_zip)
        with zipfile.ZipFile(embed_zip) as zf:
            zf.extractall(runtime_python)
        embed_zip.unlink(missing_ok=True)

    _enable_embed_site(runtime_python)

    get_pip = runtime_python.parent / "get-pip.py"
    pip_exe = runtime_python / "Scripts" / "pip.exe"
    if not pip_exe.exists():
        _download("https://bootstrap.pypa.io/get-pip.py", get_pip)
        subprocess.check_call([str(runtime_python / "python.exe"), str(get_pip)], cwd=runtime_python)
        get_pip.unlink(missing_ok=True)
        _enable_embed_site(runtime_python)

    req = ROOT / "scripts" / "requirements-agent.txt"
    pip_cmd = str(pip_exe) if pip_exe.exists() else str(runtime_python / "python.exe")
    pip_args = [pip_cmd, "install", "-r", str(req)]
    if pip_cmd.endswith("python.exe"):
        pip_args = [pip_cmd, "-m", "pip", "install", "-r", str(req)]
    subprocess.check_call(pip_args, cwd=ROOT)


def _setup_chrome(runtime_chrome: Path) -> Path:
    if list(runtime_chrome.rglob("chrome.exe")):
        return next(runtime_chrome.rglob("chrome.exe"))

    meta_url = "https://googlechromelabs.github.io/chrome-for-testing/known-good-versions-with-downloads.json"
    with urllib.request.urlopen(meta_url, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    chosen = None
    for item in reversed(data.get("versions", [])):
        if item.get("version") == CHROME_FOR_TESTING_VERSION:
            chosen = item
            break
    if chosen is None:
        chosen = data["versions"][-1]

    win_url = None
    for channel in chosen.get("downloads", {}).get("chrome", []):
        if channel.get("platform") == "win64":
            win_url = channel.get("url")
            break
    if not win_url:
        raise RuntimeError("Chrome for Testing win64 URL not found")

    chrome_zip = runtime_chrome.parent / "chrome.zip"
    _download(win_url, chrome_zip)
    with zipfile.ZipFile(chrome_zip) as zf:
        zf.extractall(runtime_chrome)
    chrome_zip.unlink(missing_ok=True)

    exe = next(runtime_chrome.rglob("chrome.exe"))
    return exe


def _write_portable_conf(staging: Path, chrome_exe: Path) -> None:
    rel_chrome = chrome_exe.relative_to(staging).as_posix()
    content = f'''from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
XHS_SERVER = "http://127.0.0.1:11901"
LOCAL_CHROME_PATH = "{rel_chrome}"
LOCAL_CHROME_HEADLESS = False
DEBUG_MODE = False
YT_PROXY = None
LOGIN_AGENT_DOWNLOAD_URL = ""
LOGIN_AGENT_DOWNLOAD_PAGE_URL = ""
'''
    (staging / "conf.py").write_text(content, encoding="utf-8")


def _copy_app_files(staging: Path) -> None:
    for src in iter_portable_files(ROOT):
        rel = src.relative_to(ROOT)
        dest = staging / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sync_runtime_cache(out_dir: Path, runtime_python: Path, runtime_chrome: Path) -> None:
    cache = out_dir / ".runtime-cache"
    cache_py = cache / "python"
    cache_ch = cache / "chrome"
    if cache.exists():
        shutil.rmtree(cache)
    cache.mkdir(parents=True)
    shutil.copytree(runtime_python, cache_py)
    shutil.copytree(runtime_chrome, cache_ch)


def _restore_runtime_cache(out_dir: Path, runtime_python: Path, runtime_chrome: Path) -> bool:
    cache_py = out_dir / ".runtime-cache" / "python"
    cache_ch = out_dir / ".runtime-cache" / "chrome"
    if not cache_py.exists() or not list(cache_ch.rglob("chrome.exe")):
        return False
    if runtime_python.exists():
        shutil.rmtree(runtime_python)
    if runtime_chrome.exists():
        shutil.rmtree(runtime_chrome)
    shutil.copytree(cache_py, runtime_python)
    shutil.copytree(cache_ch, runtime_chrome)
    return True


def build_portable_agent(*, out_dir: Path, skip_download: bool = False) -> tuple[Path, Path]:
    staging_root = out_dir / "staging" / "automedia-login-agent"
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True)

    runtime_python = staging_root / "runtime" / "python"
    runtime_chrome = staging_root / "runtime" / "chrome"
    runtime_python.mkdir(parents=True, exist_ok=True)
    runtime_chrome.mkdir(parents=True, exist_ok=True)

    restored = skip_download and _restore_runtime_cache(out_dir, runtime_python, runtime_chrome)
    if restored:
        _setup_embed_python(runtime_python)
        chrome_exe = next(runtime_chrome.rglob("chrome.exe"))
    else:
        _setup_embed_python(runtime_python)
        chrome_exe = _setup_chrome(runtime_chrome)
        _sync_runtime_cache(out_dir, runtime_python, runtime_chrome)

    _copy_app_files(staging_root)
    _write_portable_conf(staging_root, chrome_exe)
    (staging_root / "cookiesFile" / "chrome_profiles").mkdir(parents=True, exist_ok=True)
    (staging_root / "使用说明.txt").write_text(README, encoding="utf-8")

    zip_path = out_dir / "automedia-login-agent.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in staging_root.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(staging_root.parent).as_posix())

    meta = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "python_version": PYTHON_EMBED_VERSION,
        "chrome_version": CHROME_FOR_TESTING_VERSION,
        "sha256": _sha256(zip_path),
        "size_bytes": zip_path.stat().st_size,
    }
    meta_path = out_dir / "automedia-login-agent.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return zip_path, meta_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build portable login agent zip")
    parser.add_argument("--out", default=str(ROOT / "artifacts"), help="output directory")
    parser.add_argument("--skip-download", action="store_true", help="reuse existing runtime/")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path, meta_path = build_portable_agent(out_dir=out_dir, skip_download=args.skip_download)
    print(f"zip: {zip_path}")
    print(f"meta: {meta_path}")


if __name__ == "__main__":
    main()
