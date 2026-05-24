# Spectral Cycle Trader Research Package

This folder contains the full research package created during the Robinhood/Coinbase/Kraken crypto trading experiment.

It includes:

1. A desktop app for backtesting and live paper trading.
2. Robinhood live-paper support using real Robinhood quotes and fake orders.
3. Binance historical data downloaders.
4. Coinbase/Kraken tradability scanners.
5. A Robinhood tradability scanner.
6. Documentation explaining the strategy, findings, caveats, and project structure.

This project is research software. It is not financial advice and it is not production trading infrastructure.

## Core idea

The original hypothesis was:

> Market prices may contain overlapping cyclic components. If a stable frequency/cycle can be isolated, the strategy may buy near troughs and sell near peaks.

The app uses a Fourier-style rolling cycle detector. It looks for dominant cycles in recent price data, estimates cycle amplitude and phase, and issues BUY/SELL/HOLD signals. It then applies risk checks such as spread, fee, edge threshold, max position, macro trend filters, and defensive exits.

## Main empirical finding

The signal engine can detect live short-cycle troughs and generate BUY signals.

However, on Robinhood Crypto, the observed inclusive bid/ask spread was often around 180-200 basis points. Live cycle amplitudes on BTC and DOGE were often only 3-10 basis points. That means short-cycle trading on Robinhood is not economically viable under those observed conditions.

Coinbase public order-book scans showed much tighter top-of-book spreads on many symbols, sometimes around 1 basis point or less. That makes Coinbase/Kraken-style order-book trading a more plausible venue for short-cycle testing.

## Folder layout

```text
01_main_desktop_app/
    Latest desktop application package.

02_tools/
    data_downloaders/
        Binance data downloader tools.

    tradability_scanners/
        Coinbase/Kraken scanner.
        Robinhood scanner.
        Batch launchers.

03_example_data/
    Synthetic test CSVs. These are not real historical market data.

04_documentation/
    Detailed project documentation.

05_outputs_go_here/
    Empty folder for backtest results, downloaded data, and logs.

requirements.txt
    Python dependencies for the main app and Robinhood tools.
```

## Quick start: desktop app

Open a terminal in the extracted folder and run:

```powershell
cd 01_main_desktop_app
```

There may be a nested folder inside `01_main_desktop_app` depending on how the ZIP extracted. Open that nested folder if needed, then run:

```powershell
python setup_once.py
python run_app.py
```

The app supports:

- Backtesting from CSV.
- Analysis reports.
- Robinhood quote testing.
- Live paper trading using Robinhood quotes.
- A live paper dashboard with fake cash, position, equity, realized/unrealized PnL, and trade count.
- Live settings reload without clearing samples.

## Quick start: Coinbase/Kraken tradability scanner

```powershell
cd 02_tools\tradability_scanners
python cross_exchange_tradability_scanner.py --exchange coinbase --symbols common --sample-seconds 900 --interval 5 --top 20
```

Try Kraken:

```powershell
python cross_exchange_tradability_scanner.py --exchange kraken --symbols common --sample-seconds 900 --interval 5 --top 20
```

The key metric is:

```text
score = live_cycle_amplitude_bps / spread_bps
```

A score above 1 means the detected cycle amplitude is larger than the spread. A score closer to 1.5-2 is more interesting. This is not proof of profitability.

## Quick start: Binance historical data

Use:

```text
02_tools\data_downloaders\multi_crypto_binance_downloader
```

Run:

```powershell
RUN_DOWNLOADER_GUI.bat
```

This downloads real Binance Spot historical kline data and converts it into CSV format compatible with the app.

Recommended stress-test windows:

```text
2021-11 to 2022-12    crypto winter
2022-01 to 2022-12    full downturn year
2024-01 to 2024-12    bull-market comparison
```

## Current strategy status

The research status is:

- The cycle detector works mechanically.
- Backtests can show promising results depending on asset, venue assumptions, and market period.
- Robinhood’s observed spreads make short-cycle live trading unattractive.
- Coinbase/Kraken-style order-book venues appear more suitable for the short-cycle version.
- A longer-horizon model may be more appropriate for Robinhood.

## Important safety note

The app intentionally does not place real orders. Live Paper uses real quotes and fake orders. Before implementing real trading, the system would need:

- authenticated exchange adapter,
- order-size safeguards,
- kill switch,
- robust logging,
- API error handling,
- rate-limit handling,
- dry-run and sandbox mode,
- independent reconciliation against exchange balances,
- tax/accounting considerations,
- explicit user confirmation and risk limits.

Do not run real-money trading based only on this research package.
