from pathlib import Path
from unittest.mock import patch

from utils.agent_browser import build_seed_launch_kwargs


def test_build_seed_launch_kwargs_uses_executable_path(tmp_path):
    fake = str(tmp_path / "chrome.exe")
    with patch("utils.visible_chrome.resolve_chrome_executable", return_value=fake):
        kwargs = build_seed_launch_kwargs(tmp_path / "profile", args=["--no-first-run"], proxy_opt=None)
    assert kwargs["executable_path"] == fake
    assert "channel" not in kwargs


def test_build_seed_launch_kwargs_falls_back_to_channel():
    with patch("utils.visible_chrome.resolve_chrome_executable", return_value=""):
        kwargs = build_seed_launch_kwargs(Path("profile"), args=[], proxy_opt=None)
    assert kwargs.get("channel") == "chrome"
    assert "executable_path" not in kwargs
