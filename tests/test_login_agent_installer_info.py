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
