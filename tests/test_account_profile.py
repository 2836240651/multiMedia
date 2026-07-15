from pathlib import Path
import pytest
from utils.account_profile import (
    sanitize_profile_dir,
    default_profile_dirname,
    resolve_profile_path,
)


def test_sanitize_rejects_traversal():
    with pytest.raises(ValueError):
        sanitize_profile_dir("../etc")
    with pytest.raises(ValueError):
        sanitize_profile_dir("acc/1")


def test_default_and_resolve(tmp_path, monkeypatch):
    monkeypatch.setenv("SAU_COOKIES_DIR", str(tmp_path))
    # If util reads BASE_DIR/cookiesFile, monkeypatch profiles_root instead:
    import utils.account_profile as ap
    monkeypatch.setattr(ap, "profiles_root", lambda: tmp_path / "chrome_profiles")
    name = default_profile_dirname(42)
    assert name == "acc_42"
    p = resolve_profile_path(name)
    assert p == tmp_path / "chrome_profiles" / "acc_42"
