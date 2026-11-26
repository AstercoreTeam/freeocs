@echo off
rem 兼容旧快捷方式：现在启动终端交互版打包工具。
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" "scripts\build_tui.py" %*
) else (
  python "scripts\build_tui.py" %*
)
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%
