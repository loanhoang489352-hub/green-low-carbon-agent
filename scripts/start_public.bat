@echo off
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" "scripts\public_server.py" start
echo.
echo 查看公网网址: .venv\Scripts\python.exe scripts\public_server.py status
echo 网址文件: .public-run\public-url.txt
echo 开发服务 8000 不受本脚本影响。公网实例使用独立 data-prod。
pause
