@echo off
setlocal
cd /d "%~dp0"
echo Starting Multi-Crypto Historical Data Downloader...
echo.
where py >nul 2>nul
if %errorlevel%==0 (
    py download_data_gui.py
) else (
    python download_data_gui.py
)
pause
