@echo off
setlocal EnableExtensions
cd /d "%~dp0.."
set "LOG=%TEMP%\automedia-agent.log"
echo.>>"%LOG%"
echo ===== %date% %time% protocol =====>>"%LOG%"
echo arg="%~1">>"%LOG%"
call scripts\start-login-agent.bat --open "%~1" >>"%LOG%" 2>&1
if errorlevel 1 (
  echo Agent failed. Log: %LOG%
  type "%LOG%"
  pause
)
