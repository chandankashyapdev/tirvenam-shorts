@echo off
cd /d "%~dp0"
if not exist data mkdir data
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m shorts watch --once >> data\run.log 2>&1
