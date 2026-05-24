# Tool Guide

## Coinbase/Kraken tradability scanner

Location:

```text
02_tools/tradability_scanners/cross_exchange_tradability_scanner.py
```

Purpose:

Find symbols where live cycle amplitude is larger than spread.

Example:

```powershell
python cross_exchange_tradability_scanner.py --exchange coinbase --symbols common --sample-seconds 900 --interval 5 --top 20
```

Output columns:

- `score`: cycle amplitude divided by spread.
- `amp_bps`: detected cycle amplitude in basis points.
- `spread_bps`: spread used in score.
- `cycle_m`: detected cycle length.
- `samples`: quote sample count.
- `errors`: failed quote requests.

Interpretation:

```text
score < 1       not interesting
score 1-1.5     possible but weak
score 1.5-2     worth deeper testing
score > 2       interesting, still not proof
```

## Robinhood tradability scanner

Location:

```text
02_tools/tradability_scanners/robinhood_crypto_tradability.py
```

Requires environment variables:

```powershell
$env:RH_API_KEY="..."
$env:RH_BASE64_PRIVATE_KEY="..."
```

Run:

```powershell
python robinhood_crypto_tradability.py --sample-seconds 300 --interval 2 --top 20
```

This ranks symbols by live movement/spread ratio.

## Binance data downloader

Location:

```text
02_tools/data_downloaders/multi_crypto_binance_downloader/
```

Run the GUI:

```powershell
RUN_DOWNLOADER_GUI.bat
```

Use it to download real Binance Spot historical data for BTCUSDT, ETHUSDT, SOLUSDT, DOGEUSDT, etc.

Recommended test periods:

```text
2021-11 to 2022-12
2022-01 to 2022-12
2024-01 to 2024-12
```

## 5-second data downloader

The main app package includes a Binance aggTrades-to-5-second downloader. Use short periods first. Multi-year 5-second data is large and computationally expensive.
