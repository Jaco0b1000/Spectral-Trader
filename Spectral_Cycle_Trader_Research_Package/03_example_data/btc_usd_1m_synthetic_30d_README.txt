btc_usd_1m_synthetic_30d.csv
Synthetic BTC-USD 1-minute data for testing the Spectral Cycle Trader desktop app.

Important: this is not real market history and should not be used to evaluate expected profitability.
It is designed to test file loading, backtest execution, signal generation, and app stability.

Columns:
- timestamp: UTC ISO timestamp
- open, high, low, close: synthetic OHLC prices
- bid, ask: synthetic bid/ask around close
- volume: synthetic volume
- symbol: BTC-USD
- source: synthetic_test_data

The app should accept this file because it includes timestamp, close, bid, and ask columns.
