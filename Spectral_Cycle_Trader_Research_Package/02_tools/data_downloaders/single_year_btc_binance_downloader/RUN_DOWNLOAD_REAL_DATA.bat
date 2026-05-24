@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo Real Binance BTCUSDT 1-minute downloader
echo ==========================================
echo.
echo This will download real 2024 BTCUSDT 1-minute data from Binance public data.
echo The CSV will be saved in this same folder.
echo.
echo Working folder:
echo %cd%
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    py download_real_binance_btcusdt_1m_2024_windows.py > download_log.txt 2>&1
) else (
    python download_real_binance_btcusdt_1m_2024_windows.py > download_log.txt 2>&1
)

type download_log.txt

echo.
echo ==========================================
echo Finished. Check this folder for:
echo btc_usdt_1m_binance_2024_01_to_2024_12.csv
echo.
echo If there was an error, copy the text above or open download_log.txt.
echo ==========================================
pause
