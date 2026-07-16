@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo [助手] 安装依赖...
call "%~dp0resolve-python.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
"%PY%" -m pip install -q -r scripts\requirements-agent.txt
if errorlevel 1 (
  echo 依赖安装失败
  pause
  exit /b 1
)
echo [助手] 注册页面唤起协议...
"%PY%" -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path(r'%CD%') / 'scripts')); from login_agent_protocol import ensure_protocol_registered; ensure_protocol_registered(Path(r'%CD%'))"
echo.
echo 安装完成。
echo 1. 回到网页点击「打开助手」（浏览器弹窗请选择允许打开）
echo 2. 若无反应，双击 scripts\start-login-agent.bat 并保持窗口打开
echo.
pause
