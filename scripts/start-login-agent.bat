@echo off
setlocal EnableExtensions
cd /d "%~dp0.."

call "%~dp0resolve-python.bat"
if errorlevel 1 goto fail

if /i "%~1"=="--install-only" (
  if exist "runtime\python\python.exe" (
    "%PY%" -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path(r'%CD%') / 'scripts')); from login_agent_protocol import ensure_protocol_registered; ensure_protocol_registered(Path(r'%CD%'))"
    exit /b %errorlevel%
  )
  "%PY%" -m pip install -q -r scripts\requirements-agent.txt
  "%PY%" -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path(r'%CD%') / 'scripts')); from login_agent_protocol import ensure_protocol_registered; ensure_protocol_registered(Path(r'%CD%'))"
  exit /b %errorlevel%
)

if not exist "runtime\python\python.exe" (
  "%PY%" -c "import patchright" >nul 2>&1
  if errorlevel 1 (
    echo Installing dependencies...
    "%PY%" -m pip install -q -r scripts\requirements-agent.txt
    if errorlevel 1 goto fail
  )
)

if /i "%~1"=="--open-file" (
  "%PY%" scripts\douyin_login_agent.py --open-file "%~2"
) else if /i "%~1"=="--open" (
  "%PY%" scripts\douyin_login_agent.py --open "%~2"
) else (
  "%PY%" scripts\douyin_login_agent.py %*
)
if errorlevel 1 pause
exit /b 0

:fail
echo Setup failed.
pause
exit /b 1
