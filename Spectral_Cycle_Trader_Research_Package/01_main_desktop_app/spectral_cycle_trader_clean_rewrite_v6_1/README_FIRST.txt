Spectral Cycle Trader v6

Start here:
1. Run setup_once.py once.
2. Run run_app.py.
3. For bull-market comparison, use the V4 Bull Preset.
4. For mixed/bear markets, use Adaptive All-Weather or Defensive Bear Preset.

v6 changes:
- Adds a V4 Bull Preset to reproduce the less-defensive v4 behavior in bull markets.
- Keeps macro-regime reporting on even when macro enforcement is disabled.
- Adds adaptive macro behavior: larger bull participation cap, reduced bull friction gates, and defensive weak/bear caps.
- Keeps the v5 defensive bear logic available.
- Adds a 5-second data builder: RUN_5S_DATA_DOWNLOADER.bat.

5-second data notes:
- Normal Binance kline files are convenient at 1-minute intervals.
- For true 5-second historical bars, use aggregate trades and resample them with RUN_5S_DATA_DOWNLOADER.bat.
- Start with 1-3 months. Multi-year 5-second backtests can be extremely expensive.
- For 5-second bars, do not immediately run multi-year files with evaluate_seconds=5. Start with shorter periods and CPU workers=4 or 6.

CPU notes:
- Ryzen 5 3600X: start with workers=4, then try workers=6.
- More workers is not always faster.
- GPU acceleration is not included.

No real trading:
- This app does not place real orders. Keep Robinhood permissions read-only while testing.
