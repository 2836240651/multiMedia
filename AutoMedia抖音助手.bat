@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ========================================
echo  AutoMedia Login Agent Setup
echo ========================================
echo.

call scripts\resolve-python.bat
if errorlevel 1 goto fail

if exist "runtime\python\python.exe" (
  echo Portable runtime detected — skip pip install.
  set "CHROME_OK="
  for /r "runtime\chrome" %%F in (chrome.exe) do set "CHROME_OK=1"
  if not defined CHROME_OK (
    echo Missing runtime\chrome\chrome.exe — re-download the full zip.
    goto fail
  )
) else (
  echo [1/4] Installing dependencies...
  "%PY%" -m pip install -q -r scripts\requirements-agent.txt
  if errorlevel 1 goto fail
)

echo [2/4] Registering browser protocol...
"%PY%" -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path(r'%CD%') / 'scripts')); from login_agent_protocol import ensure_protocol_registered; ensure_protocol_registered(Path(r'%CD%'))"
if errorlevel 1 goto fail

echo [3/4] Creating desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup-shortcuts.ps1" -Root "%~dp0"
if errorlevel 1 goto fail

echo [4/4] Starting agent...
start "AutoMedia Agent" /MIN cmd /c "cd /d "%~dp0" && call scripts\start-login-agent.bat >> "%TEMP%\automedia-agent.log" 2>&1"

echo Waiting for agent (about 20s)...
powershell -NoProfile -Command "$ok=$false;1..30|ForEach-Object{try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:18765/health' -TimeoutSec 1;if($r.StatusCode -eq 200){$ok=$true;break}}catch{};Start-Sleep -Milliseconds 700};if(-not $ok){exit 1}"
if errorlevel 1 (
  echo.
  echo Agent did not start. Log:
  type "%TEMP%\automedia-agent.log"
  goto fail
)

echo.
echo OK. Agent is running.
echo Go back to website and click Connect.
echo.
pause
exit /b 0

:fail
echo.
echo Setup failed.
echo 1. Check runtime\python and runtime\chrome exist in the portable zip
echo 2. See log: %TEMP%\automedia-agent.log
echo 3. Run SETUP.bat again after re-downloading the full package
echo.
pause
exit /b 1
