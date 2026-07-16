from pathlib import Path

from scripts.build_portable_agent import _write_portable_conf


def test_write_portable_conf_uses_relative_chrome(tmp_path):
    staging = tmp_path / "pkg"
    staging.mkdir()
    chrome = staging / "runtime" / "chrome" / "chrome-win64" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.write_bytes(b"x")
    _write_portable_conf(staging, chrome)
    text = (staging / "conf.py").read_text(encoding="utf-8")
    assert 'LOCAL_CHROME_PATH = "runtime/chrome/chrome-win64/chrome.exe"' in text
    assert "BASE_DIR = Path(__file__).parent.resolve()" in text
