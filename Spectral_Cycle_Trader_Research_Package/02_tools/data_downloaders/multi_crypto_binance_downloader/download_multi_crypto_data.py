
from __future__ import annotations

import csv
import io
import sys
import zipfile
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

SCRIPT_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = SCRIPT_DIR / "binance_download_cache"

BINANCE_COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume", "close_time",
    "quote_asset_volume", "number_of_trades", "taker_buy_base_asset_volume",
    "taker_buy_quote_asset_volume", "ignore",
]

@dataclass(frozen=True)
class DownloadRequest:
    symbol: str = "BTCUSDT"
    app_symbol: str = "BTC-USD"
    interval: str = "1m"
    start_year: int = 2021
    start_month: int = 11
    end_year: int = 2022
    end_month: int = 12


def app_symbol_from_binance_symbol(symbol: str) -> str:
    s = symbol.upper().strip()
    for suffix in ("USDT", "BUSD", "USDC", "USD"):
        if s.endswith(suffix):
            return f"{s[:-len(suffix)]}-USD"
    return s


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
    if n > 10**15:  # microseconds
        return n / 1_000_000.0
    if n > 10**12:  # milliseconds
        return n / 1_000.0
    return float(n)


def iso_utc_from_seconds(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def download_file(url: str, dest: Path, log: Callable[[str], None]) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        log(f"Using cached {dest.name}")
        return True
    log(f"Downloading {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            data = response.read()
    except Exception as exc:
        log(f"SKIP: could not download {dest.name}: {exc}")
        return False
    if not data.startswith(b"PK"):
        log(f"SKIP: response was not a ZIP file for {dest.name}")
        return False
    dest.write_bytes(data)
    log(f"Saved {dest.name} ({dest.stat().st_size / 1024 / 1024:.2f} MB)")
    return True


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


def build_output_name(req: DownloadRequest) -> Path:
    return SCRIPT_DIR / (
        f"{req.symbol.lower()}_{req.interval}_binance_"
        f"{req.start_year}_{req.start_month:02d}_to_{req.end_year}_{req.end_month:02d}.csv"
    )


def download_dataset(req: DownloadRequest, log: Callable[[str], None] = print) -> Path:
    symbol = req.symbol.upper().strip()
    interval = req.interval.strip()
    app_symbol = req.app_symbol.strip() or app_symbol_from_binance_symbol(symbol)
    req = DownloadRequest(symbol, app_symbol, interval, int(req.start_year), int(req.start_month), int(req.end_year), int(req.end_month))

    DOWNLOAD_DIR.mkdir(exist_ok=True)
    output_csv = build_output_name(req)
    output_fields = [
        "timestamp", "open", "high", "low", "close", "volume", "quote_asset_volume",
        "number_of_trades", "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume",
        "symbol", "exchange", "source_url",
    ]

    total_rows = 0
    first_ts = None
    last_ts = None
    skipped = []

    log("")
    log(f"Creating dataset: {output_csv.name}")
    log(f"Symbol: {req.symbol}  Interval: {req.interval}  Period: {req.start_year}-{req.start_month:02d} to {req.end_year}-{req.end_month:02d}")
    log("")

    with output_csv.open("w", newline="", encoding="utf-8") as f_out:
        writer = csv.DictWriter(f_out, fieldnames=output_fields)
        writer.writeheader()
        for year, month in month_iter(req.start_year, req.start_month, req.end_year, req.end_month):
            filename = f"{req.symbol}-{req.interval}-{year}-{month:02d}.zip"
            url = f"https://data.binance.vision/data/spot/monthly/klines/{req.symbol}/{req.interval}/{filename}"
            zip_path = DOWNLOAD_DIR / filename
            if not download_file(url, zip_path, log):
                skipped.append(f"{year}-{month:02d}")
                continue
            month_rows = 0
            try:
                for row in read_zip_rows(zip_path):
                    record = dict(zip(BINANCE_COLUMNS, row))
                    ts_iso = iso_utc_from_seconds(normalize_binance_timestamp_to_seconds(record["open_time"]))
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
                        "symbol": req.app_symbol,
                        "exchange": "Binance Spot",
                        "source_url": url,
                    })
                    if first_ts is None:
                        first_ts = ts_iso
                    last_ts = ts_iso
                    month_rows += 1
                    total_rows += 1
            except Exception as exc:
                skipped.append(f"{year}-{month:02d}")
                log(f"SKIP: could not process {filename}: {exc}")
                continue
            log(f"Processed {year}-{month:02d}: {month_rows:,} rows")
    log("")
    log("DONE")
    log(f"CSV created: {output_csv}")
    log(f"Rows: {total_rows:,}")
    log(f"Date range: {first_ts} to {last_ts}")
    if skipped:
        log(f"Skipped months: {', '.join(skipped)}")
    log("")
    if total_rows == 0:
        raise RuntimeError("No rows were downloaded. Check that this symbol existed on Binance for the selected period.")
    return output_csv


def parse_cli(argv: list[str]) -> DownloadRequest:
    symbol = argv[1] if len(argv) > 1 else "BTCUSDT"
    start_year = int(argv[2]) if len(argv) > 2 else 2021
    start_month = int(argv[3]) if len(argv) > 3 else 11
    end_year = int(argv[4]) if len(argv) > 4 else 2022
    end_month = int(argv[5]) if len(argv) > 5 else 12
    interval = argv[6] if len(argv) > 6 else "1m"
    return DownloadRequest(symbol.upper(), app_symbol_from_binance_symbol(symbol), interval, start_year, start_month, end_year, end_month)


def main(argv: list[str]) -> int:
    download_dataset(parse_cli(argv), log=lambda msg: print(msg, flush=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
