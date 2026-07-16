# 本机登录助手便携包 — 技术设计

> 日期：2026-07-16  
> 状态：待评审  
> 背景：运营机无系统 Python / 不希望依赖系统 Chrome；当前网页下载的助手 zip 依赖本机环境，SETUP 失败提示安装 Python

---

## 1. 目标与边界

### 1.1 目标

运营机：解压网页下载的 zip → 双击 `SETUP.bat`（或桌面快捷方式）→ 本机助手可用。

**包内自带**

- 嵌入式 Python + `requirements-agent.txt` 依赖（含 patchright 等）
- Chrome for Testing（便携 `chrome.exe`）
- 助手脚本、协议注册、快捷方式逻辑

**仍依赖本机（不进包）**

- Windows（现有 `bat` / `vbs` / 自定义协议链路）
- 网络（连业务后端做配对）
- 可选：本机 Clash 仅作代理，不是运行时依赖

### 1.2 非目标（本阶段）

- 单文件超大 exe（含把 Chrome 塞进 onefile）
- 每次 `GET /login-agent/installer` 现场打包或经 Flask 推送数百 MB zip
- mac / Linux 运营机便携包
- 自动增量更新 / 静默热更新
- 改变账号配对、发文、一号一档案的业务协议

### 1.3 选定方案

**完整便携目录包**（非 PyInstaller 单 exe）：预构建 zip 发布到 **GitHub Releases**；网页「下载助手」**跳转 GitHub** 下载（接受约 400–700MB）。

后端**不再**把大 zip 经 Flask 直出；仅提供可配置的下载 URL（默认指向 `latest` 资源）。

---

## 2. 包内目录与首次启动

### 2.1 解压后目录

采用**包根兼容现有相对路径**（不另做 `app/` 压扁），减少 bat/vbs/import 改动：

```
automedia-login-agent/
  SETUP.bat
  AutoMedia抖音助手.bat
  使用说明.txt
  conf.py                      # BASE_DIR=包根；LOCAL_CHROME_PATH→runtime/chrome
  runtime/
    python/                    # 嵌入式 Python
    chrome/                    # Chrome for Testing（含 chrome.exe）
  scripts/                     # 与现网同名脚本 + 启动器
  utils/
  uploader/…                   # 助手实际用到的子集
  cookiesFile/chrome_profiles/ # 运行时生成；构建时可空
```

对外保证：解压后双击 `SETUP.bat` 即可。`conf.BASE_DIR` 指向包根，使现有 `profiles_root()`（`BASE_DIR/cookiesFile/chrome_profiles`）无需改语义。

### 2.2 首次双击 SETUP.bat

1. 使用包内 `runtime/python`，不查找系统 Python（包内缺失才失败）
2. 确认包内 Chrome 存在；校验 / 写入 `LOCAL_CHROME_PATH`（相对包根可解析的路径）
3. 注册 `automedia-agent://`（指向包内启动器，WorkingDirectory = 包根）
4. 创建桌面 + 开机启动快捷方式
5. 后台启动助手，轮询 `http://127.0.0.1:18765/health`
6. 成功后提示：回网页点「连接助手」

**日常**：桌面快捷方式直接起助手；升级解压覆盖后建议再跑一次 SETUP。

**Profile**：继续使用 `cookiesFile/chrome_profiles`（经 `ensure_profile_dir`）；一律用包内 Chrome 打开，不碰系统 Chrome。

### 2.3 SETUP 失败文案

不再主推「请安装 Python 3.10+」。改为可诊断项：

- 缺少 `runtime/python`
- 缺少 `runtime/chrome`
- 助手端口未就绪（附日志路径，如 `%TEMP%\automedia-agent.log`）

便携包内**不对运营机执行 `pip install`**（依赖已打进 runtime）。开发机源码模式可保留可选安装。

---

## 3. 构建与网页下载

### 3.1 构建脚本

新增例如 `scripts/build_portable_agent.py`（在开发机 / 发布机执行，**不在运营机执行**）：

1. 下载官方 Python embeddable（固定小版本）→ `runtime/python/`，安装 `scripts/requirements-agent.txt`（含 embeddable 启用 `site` / get-pip 等步骤，写入构建脚本）
2. 下载 **pin 死的** Chrome for Testing 版本 → `runtime/chrome/`（版本号写入 meta）
3. 按 §2.1 布局拷贝助手文件；生成 `conf.py`：`BASE_DIR` 为包根，`LOCAL_CHROME_PATH` 为相对包根可解析路径（禁止写死开发机盘符）；**禁止**把生产机带密钥的 `conf.py` 原样打进包
4. 产出到本地（gitignore）：
   - `artifacts/automedia-login-agent.zip`
   - `artifacts/automedia-login-agent.meta.json`（agent 版本或 git 描述、Chrome 版本、构建时间、sha256、字节大小）

构建机还需保证：助手运行路径用到的 **patchright 浏览器二进制**（若 seed/回退 launch 仍依赖）一并打进包或明确改为只用包内 Chrome（`executable_path`），避免运营机首次再下载。

### 3.2 发布到 GitHub Releases

```text
跑 build_portable_agent → 得到 zip(+meta)
→ 上传到 GitHub Release（建议 tag 如 agent-YYYYMMDD 或语义化版本）
→ 维护一个 latest 可解析入口（Release 标记为 latest，或固定 asset 名）
```

运营下载走 GitHub CDN，不经过业务服务器带宽。

### 3.3 下载 URL 配置（方案 2 + 3）

在 `conf.py` / 环境变量中配置，例如：

- `LOGIN_AGENT_DOWNLOAD_URL`：完整 zip 下载地址  
  - **默认**：指向 GitHub Release **latest** 下的 `automedia-login-agent.zip`  
    （形如 `https://github.com/<org>/<repo>/releases/latest/download/automedia-login-agent.zip`）
  - 可改为某一固定版本 asset URL，便于回滚

可选：

- `LOGIN_AGENT_DOWNLOAD_PAGE_URL`：若希望跳 Release 页而非直链 asset，可单独配置；默认可不设，直链 zip

后端新增只读接口（轻量，不传文件）：

```text
GET /login-agent/installer-info  →  { download_url, page_url?, version_hint? }
```

规则：

- **禁止**请求时现场打包或 `send_file` 大 zip
- 旧 `GET /login-agent/installer`：**废弃**（301/410 到说明，或改为返回 JSON 指引前端跳转；实现时二选一写死，推荐直接改前端走 `installer-info`）
- `download_url` 未配置 → 接口 503 +「下载地址未配置」

### 3.4 前端行为

账号管理页「下载助手」：

1. 请求 `installer-info`（带登录态）
2. 成功则 `window.open(download_url)` 或 `<a target="_blank">` **跳转 GitHub** 下载
3. 失败展示后端 msg（未配置 / 网络错误）

不再用 `fetch` 把整包 blob 进浏览器内存（当前实现对 400–700MB 不可用）。

### 3.5 发布流程（更新后）

```text
改助手代码 → 跑 build → 上传 GitHub Release（latest）
→ 确认 conf/环境变量 DOWNLOAD_URL 指向 latest（或目标版本）
→ 运营点「下载助手」跳转 GitHub 获取新包
```

旧「仅脚本、依赖系统 Python」的 zip **停发**。

---

## 4. 启动链路改造

### 4.1 resolve-python.bat

优先级：

1. 若存在便携标记目录 `runtime/python/`：必须用其中 `python.exe`；缺失则**直接失败**（不回落系统 Python）
2. 若无 `runtime/`（开发机源码树）：系统 `python` / `py -3`
3. 都没有 → 失败，提示使用完整便携包（不引导安装系统 Python）

### 4.2 Chrome 解析（`utils/visible_chrome.resolve_chrome_executable`）

优先级：

1. `conf.LOCAL_CHROME_PATH`（便携包构建时指向包内）
2. 相对包根的固定相对路径（如 `runtime/chrome/.../chrome.exe`），防 conf 被改坏
3. 系统 Chrome 默认路径（开发机兼容）

运营便携包应稳定命中 1 或 2。

### 4.3 协议与快捷方式

- `automedia-agent://` 仍经 `scripts/protocol-launch.vbs` → 包内 Python 启动助手
- WorkingDirectory / 快捷方式目标固定为包根绝对路径
- 需在「解压路径含中文或空格」下测通注册与拉起

### 4.4 业务兼容

不变：配对码、agent register/heartbeat、登录/发文 job、`profile_dir` 语义、前端「连接助手」流程。

可变：仅运行载体（Python/Chrome 来源）与 installer 产物形态。

开发机：无 `artifacts` 便携包时，继续用系统 Python + 系统 Chrome 跑源码（回归保留）。

---

## 5. 组件职责

| 组件 | 职责 |
|------|------|
| `scripts/build_portable_agent.py` | 拉 runtime、组装目录、写便携 conf、打 zip + meta |
| `artifacts/*` | 本地构建产物；gitignore；**上传 GitHub Release，不进业务镜像** |
| `conf` / 环境变量 | `LOGIN_AGENT_DOWNLOAD_URL`（默认 latest asset）等 |
| `myUtils/login_agent_installer.py` | 读配置、返回 installer-info；旧现场打包仅调试用 |
| `sau_backend` `/login-agent/installer-info` | 返回跳转用 URL 或 503 |
| 前端「下载助手」 | 调 installer-info → 跳转 GitHub，禁止整包 blob 下载 |
| `SETUP.bat` / `resolve-python.bat` | 包内优先；运营零 pip |
| `visible_chrome.py` | 包内 Chrome 优先解析 |

---

## 6. 风险与应对

| 风险 | 应对 |
|------|------|
| GitHub 在部分网络不可达 | 可配置 URL 换镜像/代理 Release；文档说明；未配置则 503 |
| Release 私有仓库需登录 | 本方案默认 **公开 Release asset**；若必须私有则另做 token 方案（本阶段非目标） |
| latest 被误发覆盖 | 回滚改 `LOGIN_AGENT_DOWNLOAD_URL` 指到旧 tag；或重新发 latest |
| 杀软拦截嵌入式 Python / 隐蔽启动 | 便携目录而非单 exe；说明加白名单 |
| 包内 Chrome 与系统版行为差异 | 固定 Chrome for Testing 版本；登录/发文冒烟 |
| 路径含中文/空格 | 绝对路径注册协议与快捷方式；构建后实测 |
| 升级解压到新目录导致协议仍指旧路径 | 使用说明：覆盖原目录或再跑 SETUP；验收覆盖 |
| 嵌入式 Python / VC++ 运行库缺失 | 构建说明与验收在干净 Windows 上跑通；必要时附注 VC++ 红包 |

---

## 7. 验收标准

在**无系统 Python**、且**可不依赖系统 Chrome**的 Windows 运营机上：

1. 登录后点「下载助手」→ 跳转 GitHub，能下到完整 zip
2. 解压双击 SETUP → health 通、桌面出现快捷方式
3. 网页「连接助手」配对成功
4. 至少一个平台（如抖音）能用包内 Chrome + 独立档案完成登录打开
5. 开发机无便携包时，源码模式（系统 Python + 系统 Chrome）仍可启动助手（回归）
6. 未配置 `LOGIN_AGENT_DOWNLOAD_URL` 时，前端有明确错误而非空白失败

---

## 8. 实现顺序（供后续 plan 拆分）

1. 构建脚本 + 本地打出可运行便携目录/zip  
2. SETUP / resolve-python / Chrome 解析 / conf 路径对齐  
3. conf 下载 URL + `/login-agent/installer-info`；前端改为跳转 GitHub  
4. 上传 GitHub Release（latest）并验收跳转下载  
5. 运营机验收清单跑通  

---

## 9. 已否决方案

- **PyInstaller 单 exe + 旁路 Chrome**：体验像软件，但改脚本必重打、杀软误报多、排障难  
- **单文件把 Chrome 打进 onefile**：解压慢、维护差  
- **网页小引导包 + 外置网盘大运行时**：与「一键完整包」冲突；**GitHub Releases 整包**除外（仍是一次点击拿到完整 zip）
- **业务服务器 Flask 直出数百 MB zip**：带宽与超时风险高；改为 GitHub 跳转
