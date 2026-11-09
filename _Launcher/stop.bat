@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0..\_Service\Start-SD_SMA.ps1" (
  powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\_Service\Start-SD_SMA.ps1" --request-stop
) else (
  "%~dp0..\.venv\Scripts\python.exe" -B sd_sma_launcher.py --request-stop
)
endlocal & exit /b %ERRORLEVEL%
