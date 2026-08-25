@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [错误] 没有找到项目虚拟环境 .venv
    echo 请先按照 README.md 安装运行环境。
    pause
    exit /b 1
)

echo 正在启动 SMESLAB Web V1.0...
echo 浏览器地址：http://127.0.0.1:5000
echo 按 Ctrl+C 可以停止服务。
echo.

".venv\Scripts\python.exe" app.py
pause
