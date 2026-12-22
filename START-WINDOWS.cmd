@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
  py -3 setup_local.py
) else (
  where python >nul 2>nul
  if errorlevel 1 (
    echo Python 3.11+ kerak: https://www.python.org/downloads/windows/
  ) else (
    python setup_local.py
  )
)
pause
