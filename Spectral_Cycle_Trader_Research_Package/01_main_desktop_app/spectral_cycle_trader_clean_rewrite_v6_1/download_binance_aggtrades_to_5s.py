"""
Build real 5-second OHLCV bars from Binance public Spot aggTrades files.

Use short date ranges first. One month of BTCUSDT aggTrades can be large; multi-year
5-second data is computationally expensive and can create very large CSV files.

Examples:
    python download_binance_aggtrades_to_5s.py BTCUSDT 2022 1 2022 3 5
    python download_binance_aggtrades_to_5s.py ETHUSDT 2021 11 2022 2 5

Output:
    btcusdt_5s_from_aggtrades_2022_01_to_2022_03.csv

Source:
    https://data.binance.vision/data/spot/monthly/aggTrades/
"""

from __future__ import annotations

import csv
import io
import sys
import zipfile
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
CACHE_DIR = SCRIPT_DIR / "binance_aggtrade_cache"


@dataclass(frozen=True)
class Request:
    symbol: str = "BTCUSDT"
    start_year: int = 2022
    start_month: int = 1
    end_year: int = 2022
    end_month: int = 3
    bar_seconds: int = 5


def month_iter(start_year: int, start_month: int, end_year: int, end_month: int):
    y, m = start_year, start_month
    while (y, m) <= (end_year, end_month):
        yield y, m
        m += 1
        if m == 13:
            y += 1
            m = 1


def app_symbol(symbol: str) -> str:
    s = symbol.upper().strip()
    for quote in ("USDT", "USDC", "BUSD", "FDUSD"):
        if s.endswith(quote):
            return f"{s[:-len(quote)]}-USD"
    return s


def normalize_ts_seconds(value: str) -> float:
    n = int(float(value))
    if n > 10**15:  # microseconds
        return n / 1_000_000.0
    if n > 10**12:  # milliseconds
        return n / 1_000.0
    return float(n)


def iso_utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def download(url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"Using cached {dest.name}", flush=True)
        return True
    print(f"Downloading {url}", flush=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=240) as resp:
            data = resp.read()
    except Exception as exc:
        print(f"SKIP {dest.name}: {exc}", flush=True)
        return False
    if not data.startswith(b"PK"):
        print(f"SKIP {dest.name}: response was not a zip file", flush=True)
        return False
    dest.write_bytes(data)
    print(f"Saved {dest.name} ({dest.stat().st_size / 1024 / 1024:.1f} MB)", flush=True)
    return True


def rows_from_zip(zip_path: Path):
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise RuntimeError(f"No csv in {zip_path}")
        with zf.open(names[0], "r") as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            reader = csv.reader(text)
            for row in reader:
                if not row:
                    continue
                if row[0].lower() in ("agg_trade_id", "a"):
                    continue
                if len(row) < 6:
                    continue
                yield row


def empty_bucket(bucket_start: int, price: float) -> Dict[str, float]:
    return {
        "ts": float(bucket_start),
        "open": price,
        "high": price,
        "low": price,
        "close": price,
        "volume": 0.0,
        "quote_volume": 0.0,
        "trades": 0,
    }


def write_bar(writer: csv.DictWriter, bucket: Dict[str, float], symbol: str, exchange: str):
    writer.writerow({
        "timestamp": iso_utc(bucket["ts"]),
        "open": f"{bucket['open']:.12g}",
        "high": f"{bucket['high']:.12g}",
        "low": f"{bucket['low']:.12g}",
        "close": f"{bucket['close']:.12g}",
        "volume": f"{bucket['volume']:.12g}",
        "quote_asset_volume": f"{bucket['quote_volume']:.12g}",
        "number_of_trades": int(bucket["trades"]),
        "symbol": app_symbol(symbol),
        "exchange": exchange,
        "source": "Binance Spot aggTrades resampled",
    })


def build_5s(req: Request) -> Path:
    symbol = req.symbol.upper().strip()
    bar_s = int(req.bar_seconds)
    if bar_s < 1:
        raise ValueError("bar_seconds must be >= 1")

    CACHE_DIR.mkdir(exist_ok=True)
    out = SCRIPT_DIR / f"{symbol.lower()}_{bar_s}s_from_aggtrades_{req.start_year}_{req.start_month:02d}_to_{req.end_year}_{req.end_month:02d}.csv"

    fields = [
        "timestamp", "open", "high", "low", "close", "volume", "quote_asset_volume",
        "number_of_trades", "symbol", "exchange", "source"
    ]

    current: Optional[Dict[str, float]] = None
    last_close: Optional[float] = None
    bars = 0
    trade_rows = 0

    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()

        for year, month in month_iter(req.start_year, req.start_month, req.end_year, req.end_month):
            name = f"{symbol}-aggTrades-{year}-{month:02d}.zip"
            url = f"https://data.binance.vision/data/spot/monthly/aggTrades/{symbol}/{name}"
            zpath = CACHE_DIR / name
            if not download(url, zpath):
                continue

            month_rows = 0
            for row in rows_from_zip(zpath):
                # Binance aggTrades columns:
                # agg_trade_id, price, quantity, first_trade_id, last_trade_id, timestamp, is_buyer_maker, is_best_match
                price = float(row[1])
                qty = float(row[2])
                ts = normalize_ts_seconds(row[5])
                bucket_start = int(ts // bar_s) * bar_s

                if current is None:
                    current = empty_bucket(bucket_start, price)
                elif bucket_start > int(current["ts"]):
                    write_bar(writer, current, symbol, "Binance Spot")
                    bars += 1
                    last_close = current["close"]
                    # Fill empty buckets with flat close so spacing remains exactly bar_seconds.
                    next_bucket = int(current["ts"]) + bar_s
                    while next_bucket < bucket_start:
                        filler = empty_bucket(next_bucket, last_close)
                        write_bar(writer, filler, symbol, "Binance Spot")
                        bars += 1
                        next_bucket += bar_s
                    current = empty_bucket(bucket_start, price)

                current["high"] = max(current["high"], price)
                current["low"] = min(current["low"], price)
                current["close"] = price
                current["volume"] += qty
                current["quote_volume"] += price * qty
                current["trades"] += 1
                month_rows += 1
                trade_rows += 1

            print(f"Processed {year}-{month:02d}: {month_rows:,} aggregate trades", flush=True)

        if current is not None:
            write_bar(writer, current, symbol, "Binance Spot")
            bars += 1

    print("DONE", flush=True)
    print(f"Output: {out}", flush=True)
    print(f"Aggregate trade rows read: {trade_rows:,}", flush=True)
    print(f"5-second bars written: {bars:,}", flush=True)
    print("Use this CSV in the app Backtest tab. Start with short date ranges.", flush=True)
    return out


def parse(argv) -> Request:
    return Request(
        symbol=argv[1].upper() if len(argv) > 1 else "BTCUSDT",
        start_year=int(argv[2]) if len(argv) > 2 else 2022,
        start_month=int(argv[3]) if len(argv) > 3 else 1,
        end_year=int(argv[4]) if len(argv) > 4 else 2022,
        end_month=int(argv[5]) if len(argv) > 5 else 3,
        bar_seconds=int(argv[6]) if len(argv) > 6 else 5,
    )


if __name__ == "__main__":
    build_5s(parse(sys.argv))
