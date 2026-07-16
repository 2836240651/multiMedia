from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
XHS_SERVER = "http://127.0.0.1:11901"  # only used by xhs-related flows
LOCAL_CHROME_PATH = ""  # optional, e.g. C:/Program Files/Google/Chrome/Application/chrome.exe
LOCAL_CHROME_HEADLESS = True  # default headless behavior for uploader/examples
DEBUG_MODE = True  # default debug behavior
# Optional proxy for the YouTube uploader. Where youtube.com is blocked, direct
# connections time out and the (patchright) chromium does NOT use the system proxy.
# Point this at your local proxy port, e.g. "http://127.0.0.1:7890". None = no proxy.
YT_PROXY = None

# 本机助手便携包下载（GitHub Releases）；空字符串=未配置
# 推荐配置为 latest asset（上传到 juhepingtaifabumeiti Release 后启用）：
# LOGIN_AGENT_DOWNLOAD_URL = "https://github.com/2836240651/juhepingtaifabumeiti/releases/latest/download/automedia-login-agent.zip"
LOGIN_AGENT_DOWNLOAD_URL = ""
LOGIN_AGENT_DOWNLOAD_PAGE_URL = ""  # 可选：Release 页；空则前端只用 download_url
