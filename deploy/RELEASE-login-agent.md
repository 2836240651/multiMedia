# 本机登录助手便携包 — GitHub Release 上传说明

> 目标仓库：[2836240651/juhepingtaifabumeiti](https://github.com/2836240651/juhepingtaifabumeiti)  
> 后端 API 仓库（代码部署）：[2836240651/yotoApi](https://github.com/2836240651/yotoApi)

## 1. 构建 zip（开发机）

```powershell
cd D:\multiPlaformUpLoad\social-auto-upload
python scripts/build_portable_agent.py
# 增量重打（复用 runtime 缓存）：
python scripts/build_portable_agent.py --skip-download
```

产物：

| 文件 | 说明 |
|------|------|
| `artifacts/automedia-login-agent.zip` | 运营下载的完整便携包（~270MB） |
| `artifacts/automedia-login-agent.meta.json` | sha256 / 版本 / 构建时间 |

## 2. 网页上传（无需 gh CLI）

1. 打开 https://github.com/2836240651/juhepingtaifabumeiti/releases/new  
2. **Choose a tag**：新建如 `login-agent-20260716` → **Create new tag on publish**  
3. **Release title**：`AutoMedia Login Agent 便携包`  
4. **Attach binaries**：拖入 `artifacts/automedia-login-agent.zip`  
   - asset 名必须为 **`automedia-login-agent.zip`**（与下载 URL 一致）  
5. 勾选 **Set as the latest release** → **Publish release**

## 3. 脚本上传（需 GitHub Token）

在 PowerShell 中设置 Token（需 `repo` 权限）：

```powershell
$env:GITHUB_TOKEN = "ghp_xxxxxxxx"
```

执行：

```powershell
.\scripts\upload_login_agent_release.ps1 `
  -Repo "2836240651/juhepingtaifabumeiti" `
  -Tag "login-agent-20260716" `
  -ZipPath "artifacts\automedia-login-agent.zip" `
  -MetaPath "artifacts\automedia-login-agent.meta.json"
```

## 4. 配置业务后端（Release Gate）

**先确认 Release 可下载**，再配置：

`conf.py` 或环境变量：

```python
LOGIN_AGENT_DOWNLOAD_URL = "https://github.com/2836240651/juhepingtaifabumeiti/releases/latest/download/automedia-login-agent.zip"
```

部署到 `yotoApi` 对应服务器后，账号管理页「下载助手」会跳转 GitHub 下载。

## 5. 运营机验收

见 `docs/superpowers/checklists/2026-07-16-login-agent-portable-acceptance.md`
