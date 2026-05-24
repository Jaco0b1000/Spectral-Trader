"""
Download real BTCUSDT 1-minute historical kline data from Binance public data
and convert it into a CSV compatible with the Spectral Cycle Trader desktop app.

This version is Windows-friendly:
- output file is saved next to this script
- prints progress
- requires no Python packages beyond the standard library
"""

from __future__ import annotations

import csv
import io
import sys
import zipfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent

SYMBOL = "BTCUSDT"
APP_SYMBOL = "BTC-USD"
INTERVAL = "1m"

START_YEAR = 2024
START_MONTH = 1
END_YEAR = 2024
END_MONTH = 12

OUTPUT_CSV = SCRIPT_DIR / f"btc_usdt_1m_binance_{START_YEAR}_{START_MONTH:02d}_to_{END_YEAR}_{END_MONTH:02d}.csv"
DOWNLOAD_DIR = SCRIPT_DIR / "binance_download_cache"


BINANCE_COLUMNS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_asset_volume",
    "number_of_trades",
    "taker_buy_base_asset_volume",
    "taker_buy_quote_asset_volume",
    "ignore",
]


def month_iter(start_year: int, start_month: int, end_year: int, end_month: int):
    y, m = start_year, start_month
    while (y, m) <= (end_year, end_month):
        yield y, m
        m += 1
        if m == 13:
            y += 1
            m = 1


def normalize_binance_timestamp_to_seconds(value: str) -> float:
    n = int(float(value))
    if n > 10**15:      # microseconds
        return n / 1_000_000.0
    if n > 10**12:      # milliseconds
        return n / 1_000.0
    return float(n)     # seconds


def iso_utc_from_seconds(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def download_file(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"Using cached {dest.name}", flush=True)
        return

    print(f"Downloading {url}", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=180) as response:
        data = response.read()

    if not data.startswith(b"PK"):
        raise RuntimeError(f"Download did not look like a ZIP file: {url}")

    dest.write_bytes(data)
    print(f"Saved {dest.name} ({dest.stat().st_size / 1024 / 1024:.2f} MB)", flush=True)


def read_zip_rows(zip_path: Path):
    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_names = [name for name in zf.namelist() if name.lower().endswith(".csv")]
        if not csv_names:
            raise RuntimeError(f"No CSV found inside {zip_path}")
        with zf.open(csv_names[0], "r") as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            reader = csv.reader(text)
            for row in reader:
                if not row or row[0].lower() == "open_time":
                    continue
                if len(row) < 11:
                    continue
                yield row


def main() -> int:
    print("Real Binance BTCUSDT 1-minute downloader")
    print(f"Script folder: {SCRIPT_DIR}")
    print(f"Output CSV: {OUTPUT_CSV}")
    print()

    DOWNLOAD_DIR.mkdir(exist_ok=True)

    output_fields = [
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quote_asset_volume",
        "number_of_trades",
        "taker_buy_base_asset_volume",
        "taker_buy_quote_asset_volume",
        "symbol",
        "exchange",
        "source_url",
    ]

    total_rows = 0
    first_ts = None
    last_ts = None

    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as f_out:
        writer = csv.DictWriter(f_out, fieldnames=output_fields)
        writer.writeheader()

        for year, month in month_iter(START_YEAR, START_MONTH, END_YEAR, END_MONTH):
            filename = f"{SYMBOL}-{INTERVAL}-{year}-{month:02d}.zip"
            url = f"https://data.binance.vision/data/spot/monthly/klines/{SYMBOL}/{INTERVAL}/{filename}"
            zip_path = DOWNLOAD_DIR / filename

            download_file(url, zip_path)

            month_rows = 0
            for row in read_zip_rows(zip_path):
                record = dict(zip(BINANCE_COLUMNS, row))
                ts_seconds = normalize_binance_timestamp_to_seconds(record["open_time"])
                ts_iso = iso_utc_from_seconds(ts_seconds)

                writer.writerow({
                    "timestamp": ts_iso,
                    "open": record["open"],
                    "high": record["high"],
                    "low": record["low"],
                    "close": record["close"],
                    "volume": record["volume"],
                    "quote_asset_volume": record["quote_asset_volume"],
                    "number_of_trades": record["number_of_trades"],
                    "taker_buy_base_asset_volume": record["taker_buy_base_asset_volume"],
                    "taker_buy_quote_asset_volume": record["taker_buy_quote_asset_volume"],
                    "symbol": APP_SYMBOL,
                    "exchange": "Binance Spot",
                    "source_url": url,
                })

                if first_ts is None:
                    first_ts = ts_iso
                last_ts = ts_iso
                month_rows += 1
                total_rows += 1

            print(f"Processed {year}-{month:02d}: {month_rows:,} rows", flush=True)

    print()
    print("DONE")
    print(f"CSV created: {OUTPUT_CSV}")
    print(f"Rows: {total_rows:,}")
    print(f"Date range: {first_ts} to {last_ts}")
    print()
    print("Use this CSV in the Spectral Cycle Trader app Backtest tab.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
