from pathlib import Path

from scripts.portable_agent_manifest import iter_portable_files


def test_portable_manifest_includes_core_paths():
    root = Path(__file__).resolve().parent.parent
    rels = {p.relative_to(root).as_posix() for p in iter_portable_files(root)}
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
        "utils/stealth.min.js",
        "utils/video_files.py",
        "utils/files_times.py",
        "utils/login_qrcode.py",
        "utils/base_social_media.py",
    }
    missing = needed - rels
    assert not missing, f"missing from manifest: {missing}"
