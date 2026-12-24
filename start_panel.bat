@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe powershell -ExecutionPolicy Bypass -File scripts\install.ps1
set PYTHONUTF8=1
.venv\Scripts\python.exe -m shorts.webui
pause
