@echo off
set "ROOT=%~dp0.."
if exist "%ROOT%\runtime\python\python.exe" (
  set "PY=%ROOT%\runtime\python\python.exe"
  exit /b 0
)
if exist "%ROOT%\runtime\python\" (
  echo Portable runtime\python found but python.exe missing.
  echo Re-download the full automedia-login-agent.zip.
  exit /b 1
)
where python >nul 2>&1 && (set "PY=python" & exit /b 0)
where py >nul 2>&1 && (set "PY=py -3" & exit /b 0)
echo Python not found. Use the full portable zip, or install Python for dev source mode.
exit /b 1
