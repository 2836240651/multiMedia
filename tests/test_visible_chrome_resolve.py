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
