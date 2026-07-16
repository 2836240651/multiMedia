# 本机登录助手便携包 — 验收清单

> 日期：2026-07-16  
> 计划：`docs/superpowers/plans/2026-07-16-login-agent-portable.md`

## 发布前（Release Gate）

- [ ] `python scripts/build_portable_agent.py` 成功产出 `artifacts/automedia-login-agent.zip`
- [ ] staging smoke：`runtime/python/python.exe -c "import patchright; from uploader.tk_uploader.main_chrome import TiktokVideo"`
- [ ] 上传 GitHub Release，asset 名 `automedia-login-agent.zip`（仓库：`2836240651/juhepingtaifabumeiti`）
- [ ] 人工打开 `https://github.com/<org>/<repo>/releases/latest/download/automedia-login-agent.zip` 可下载
- [ ] **此后**再配置 `LOGIN_AGENT_DOWNLOAD_URL`（conf 或环境变量）

## 网页下载

- [ ] 账号管理页点「下载助手」→ 跳转 GitHub（非 blob 整包下载）
- [ ] 未配置 URL 时仅一次 503 提示

## 运营机（无系统 Python）

- [ ] 解压 zip → 双击 SETUP.bat → health 通（127.0.0.1:18765）
- [ ] 桌面出现「AutoMedia Douyin Agent」快捷方式
- [ ] 网页「连接助手」配对成功
- [ ] 抖音：包内 Chrome 弹窗 + 独立档案登录
- [ ] TikTok：`import TiktokVideo` / 发布路径不报错

## 升级与异常

- [ ] 覆盖原目录解压 + 再跑 SETUP，协议仍指向新路径
- [ ] 缺 `runtime/python` 或 `runtime/chrome` 时 SETUP 明确失败文案
- [ ] `import cv2` 失败时安装 VC++ 2015–2022 x64 后重试

## 开发机回归

- [ ] 无 `runtime/` 的源码树仍可用系统 Python 启动助手
