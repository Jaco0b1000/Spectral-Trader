Multi-Crypto Historical Data Downloader

What this does:
- Downloads real public Binance Spot historical kline files.
- Converts them into CSV files that the Spectral Cycle Trader app can backtest.
- Works for many Binance spot pairs: BTCUSDT, ETHUSDT, SOLUSDT, ADAUSDT, DOGEUSDT, XRPUSDT, LINKUSDT, etc.
- No Binance account or API key is required.

How to use:
1. Double-click RUN_DOWNLOADER_GUI.bat
2. Choose a Binance symbol, such as ETHUSDT or SOLUSDT.
3. Choose a period.
4. Click Download / Build CSV.
5. Use the created CSV in the trading app Backtest tab.

Recommended downturn tests:
- BTCUSDT, 2021-11 to 2022-12
- ETHUSDT, 2021-11 to 2022-12
- SOLUSDT, 2021-11 to 2022-12
- ADAUSDT, 2021-11 to 2022-12
- DOGEUSDT, 2021-11 to 2022-12

Notes:
- Not every coin existed on Binance for every month. Missing months are skipped.
- The app only needs timestamp and close, but the downloader includes volume and trade-count fields too.
- For faster testing, use 5m or 15m interval. For the current spectral model, 1m is preferred.
