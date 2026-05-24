@echo off
setlocal
cd /d "%~dp0"

echo Binance aggTrades to 5-second bars
echo.
echo This creates real 5-second OHLCV bars from Binance public aggregate trades.
echo Start with a short range. BTC/ETH full-year 5-second data can be large.
echo.
set /p SYMBOL=Symbol [BTCUSDT]: 
if "%SYMBOL%"=="" set SYMBOL=BTCUSDT
set /p SY=Start year [2022]: 
if "%SY%"=="" set SY=2022
set /p SM=Start month [1]: 
if "%SM%"=="" set SM=1
set /p EY=End year [2022]: 
if "%EY%"=="" set EY=2022
set /p EM=End month [3]: 
if "%EM%"=="" set EM=3
set /p BAR=Bar seconds [5]: 
if "%BAR%"=="" set BAR=5

where py >nul 2>nul
if %errorlevel%==0 (
    py download_binance_aggtrades_to_5s.py %SYMBOL% %SY% %SM% %EY% %EM% %BAR%
) else (
    python download_binance_aggtrades_to_5s.py %SYMBOL% %SY% %SM% %EY% %EM% %BAR%
)

echo.
echo Finished. If successful, the CSV was saved in this folder.
pause
