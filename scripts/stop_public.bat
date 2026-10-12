@echo off
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" "scripts\public_server.py" stop
echo.
echo 本脚本只停止它管理的公网实例和隧道。
pause
