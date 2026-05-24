#!/usr/bin/env python3
"""
cross_exchange_tradability_scanner.py

Live scanner for finding crypto pairs where:
    dominant live cycle amplitude / top-of-book spread > threshold

Supports Coinbase Exchange public REST and Kraken public REST. No API key required.
This script does not trade.

Examples:
    python cross_exchange_tradability_scanner.py --exchange coinbase --symbols common --sample-seconds 900 --interval 5
    python cross_exchange_tradability_scanner.py --exchange coinbase --symbols auto --max-symbols 80 --sample-seconds 900 --interval 5
    python cross_exchange_tradability_scanner.py --exchange kraken --symbols common --sample-seconds 900 --interval 5
    python cross_exchange_tradability_scanner.py --exchange coinbase --symbols BTC-USD,ETH-USD,SOL-USD --sample-seconds 600 --interval 3
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import math
import statistics
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

COINBASE_BASE = "https://api.exchange.coinbase.com"
KRAKEN_BASE = "https://api.kraken.com/0/public"
USER_AGENT = "tradability-scanner/1.0"

COINBASE_COMMON = [
    "BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "DOGE-USD", "ADA-USD",
    "AVAX-USD", "LINK-USD", "LTC-USD", "BCH-USD", "UNI-USD", "AAVE-USD",
    "NEAR-USD", "DOT-USD", "ATOM-USD", "HBAR-USD", "SHIB-USD", "PEPE-USD",
    "BONK-USD", "WIF-USD", "OP-USD", "ARB-USD", "FIL-USD", "ETC-USD",
    "APT-USD", "SUI-USD", "INJ-USD", "SEI-USD", "TIA-USD", "ICP-USD",
]

KRAKEN_COMMON = [
    "XBT/USD", "ETH/USD", "SOL/USD", "XRP/USD", "DOGE/USD", "ADA/USD",
    "AVAX/USD", "LINK/USD", "LTC/USD", "BCH/USD", "UNI/USD", "AAVE/USD",
    "DOT/USD", "ATOM/USD", "SHIB/USD", "FIL/USD", "ETC/USD", "MATIC/USD",
]


@dataclass
class Quote:
    symbol: str
    bid: float
    ask: float
    mid: float
    spread_bps: float
    ts: float


@dataclass
class SymbolSamples:
    symbol: str
    quotes: List[Quote] = field(default_factory=list)
    errors: int = 0

    def add(self, q: Quote) -> None:
        self.quotes.append(q)

    @property
    def samples(self) -> int:
        return len(self.quotes)


@dataclass
class ResultRow:
    symbol: str
    score: float
    amp_bps: float
    spread_bps: float
    median_spread_bps: float
    latest_spread_bps: float
    latest_mid: float
    cycle_seconds: float
    coherence: float
    range_bps: float
    vol_bps: float
    samples: int
    errors: int


def http_json(url: str, timeout: float = 12.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def safe_float(x: Any) -> float:
    return float(str(x).strip())


def bps_spread(bid: float, ask: float) -> float:
    mid = (bid + ask) / 2.0
    if mid <= 0:
        return float("nan")
    return (ask - bid) / mid * 10000.0


# ---------------- Coinbase ----------------

def coinbase_list_products() -> List[str]:
    data = http_json(f"{COINBASE_BASE}/products")
    out: List[str] = []
    for item in data:
        try:
            if item.get("quote_currency") != "USD":
                continue
            if item.get("trading_disabled") is True:
                continue
            status = str(item.get("status", "online")).lower()
            if status not in ("online", "active", ""):
                continue
            product_id = item.get("id")
            if product_id:
                out.append(product_id)
        except Exception:
            continue
    return sorted(set(out))


def coinbase_filter_available(symbols: List[str]) -> List[str]:
    available = set(coinbase_list_products())
    return [s for s in symbols if s in available]


def coinbase_quote(symbol: str) -> Quote:
    product = urllib.parse.quote(symbol, safe="")
    data = http_json(f"{COINBASE_BASE}/products/{product}/book?level=1")
    bids = data.get("bids") or []
    asks = data.get("asks") or []
    if not bids or not asks:
        raise RuntimeError(f"No bids/asks for {symbol}: {data}")
    bid = safe_float(bids[0][0])
    ask = safe_float(asks[0][0])
    mid = (bid + ask) / 2.0
    return Quote(symbol=symbol, bid=bid, ask=ask, mid=mid, spread_bps=bps_spread(bid, ask), ts=time.time())


# ---------------- Kraken ----------------

def kraken_list_products() -> List[str]:
    data = http_json(f"{KRAKEN_BASE}/AssetPairs")
    if data.get("error"):
        raise RuntimeError(f"Kraken AssetPairs error: {data['error']}")
    result = data.get("result", {})
    out: List[str] = []
    for _key, item in result.items():
        try:
            wsname = item.get("wsname")
            status = str(item.get("status", "online")).lower()
            if status not in ("online", "enabled", ""):
                continue
            if wsname and wsname.endswith("/USD"):
                out.append(wsname)
        except Exception:
            continue
    return sorted(set(out))


def kraken_filter_available(symbols: List[str]) -> List[str]:
    available = set(kraken_list_products())
    return [s for s in symbols if s in available]


def kraken_quote(symbol: str) -> Quote:
    # Kraken usually accepts pair names without the slash, e.g. XBTUSD.
    pair = urllib.parse.quote(symbol.replace("/", ""), safe="")
    data = http_json(f"{KRAKEN_BASE}/Depth?pair={pair}&count=1")
    if data.get("error"):
        # Retry with raw encoded symbol.
        data = http_json(f"{KRAKEN_BASE}/Depth?pair={urllib.parse.quote(symbol, safe='')}&count=1")
    if data.get("error"):
        raise RuntimeError(f"Kraken Depth error for {symbol}: {data['error']}")
    result = data.get("result", {})
    if not result:
        raise RuntimeError(f"No result for {symbol}: {data}")
    book = next(iter(result.values()))
    bids = book.get("bids") or []
    asks = book.get("asks") or []
    if not bids or not asks:
        raise RuntimeError(f"No bids/asks for {symbol}: {data}")
    bid = safe_float(bids[0][0])
    ask = safe_float(asks[0][0])
    mid = (bid + ask) / 2.0
    return Quote(symbol=symbol, bid=bid, ask=ask, mid=mid, spread_bps=bps_spread(bid, ask), ts=time.time())


# ---------------- Math ----------------

def median(values: List[float]) -> float:
    clean = [v for v in values if math.isfinite(v)]
    return statistics.median(clean) if clean else float("nan")


def percentile(values: List[float], p: float) -> float:
    clean = sorted(v for v in values if math.isfinite(v))
    if not clean:
        return float("nan")
    if len(clean) == 1:
        return clean[0]
    k = (len(clean) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return clean[int(k)]
    return clean[f] * (c - k) + clean[c] * (k - f)


def linear_detrend(times: List[float], values: List[float]) -> List[float]:
    n = len(values)
    if n < 2:
        return values[:]
    mt = sum(times) / n
    my = sum(values) / n
    denom = sum((t - mt) ** 2 for t in times)
    if denom <= 0:
        return [v - my for v in values]
    slope = sum((t - mt) * (v - my) for t, v in zip(times, values)) / denom
    intercept = my - slope * mt
    return [v - (slope * t + intercept) for t, v in zip(times, values)]


def median_interval_seconds(quotes: List[Quote]) -> float:
    if len(quotes) < 2:
        return float("nan")
    diffs = [quotes[i].ts - quotes[i - 1].ts for i in range(1, len(quotes)) if quotes[i].ts > quotes[i - 1].ts]
    return median(diffs)


def realized_range_bps(quotes: List[Quote]) -> float:
    if len(quotes) < 2 or quotes[0].mid <= 0:
        return float("nan")
    logs = [10000.0 * math.log(q.mid / quotes[0].mid) for q in quotes if q.mid > 0]
    return max(logs) - min(logs) if logs else float("nan")


def realized_vol_bps(quotes: List[Quote]) -> float:
    if len(quotes) < 3:
        return float("nan")
    returns: List[float] = []
    prev = quotes[0].mid
    for q in quotes[1:]:
        if prev > 0 and q.mid > 0:
            returns.append(10000.0 * math.log(q.mid / prev))
        prev = q.mid
    return statistics.stdev(returns) * math.sqrt(len(returns)) if len(returns) >= 2 else float("nan")


def dominant_sine_amplitude_bps(
    quotes: List[Quote],
    min_cycle_seconds: float,
    max_cycle_seconds: float,
    period_step_seconds: float = 5.0,
) -> Tuple[float, float, float]:
    """Return (best_amplitude_bps, best_period_seconds, coherence)."""
    if len(quotes) < 10 or quotes[0].mid <= 0:
        return float("nan"), float("nan"), float("nan")

    t0 = quotes[0].ts
    times = [q.ts - t0 for q in quotes]
    duration = times[-1] - times[0]
    if duration <= 0 or any(q.mid <= 0 for q in quotes):
        return float("nan"), float("nan"), float("nan")

    y = [10000.0 * math.log(q.mid / quotes[0].mid) for q in quotes]
    y = linear_detrend(times, y)
    y_mean = sum(y) / len(y)
    y = [v - y_mean for v in y]
    rms = math.sqrt(sum(v * v for v in y) / len(y)) if y else 0.0

    max_cycle = min(float(max_cycle_seconds), duration * 0.90)
    min_cycle = max(float(min_cycle_seconds), max(2.0, median_interval_seconds(quotes) * 4.0))
    if max_cycle <= min_cycle:
        return float("nan"), float("nan"), float("nan")

    step = max(1.0, float(period_step_seconds))
    best_amp = -1.0
    best_period = float("nan")
    p = min_cycle
    while p <= max_cycle + 1e-9:
        w = 2.0 * math.pi / p
        c_vals = [math.cos(w * t) for t in times]
        s_vals = [math.sin(w * t) for t in times]
        cc = sum(c * c for c in c_vals)
        ss = sum(s * s for s in s_vals)
        if cc > 0 and ss > 0:
            a = sum(v * c for v, c in zip(y, c_vals)) / cc
            b = sum(v * s for v, s in zip(y, s_vals)) / ss
            amp = math.sqrt(a * a + b * b)
            if amp > best_amp:
                best_amp = amp
                best_period = p
        p += step

    if best_amp < 0:
        return float("nan"), float("nan"), float("nan")
    coherence = best_amp / rms if rms > 1e-12 else float("nan")
    return best_amp, best_period, coherence


def summarize_symbol(samples: SymbolSamples, args: argparse.Namespace) -> Optional[ResultRow]:
    qs = samples.quotes
    if len(qs) < 10:
        return None
    amp, period, coherence = dominant_sine_amplitude_bps(
        qs,
        min_cycle_seconds=args.min_cycle_seconds,
        max_cycle_seconds=args.max_cycle_seconds,
        period_step_seconds=args.period_step_seconds,
    )
    spreads = [q.spread_bps for q in qs if math.isfinite(q.spread_bps)]
    if not spreads:
        return None
    latest_spread = spreads[-1]
    med_spread = median(spreads)
    if args.spread_method == "latest":
        spread = latest_spread
    elif args.spread_method == "p75":
        spread = percentile(spreads, 0.75)
    else:
        spread = med_spread
    score = amp / spread if math.isfinite(amp) and spread > 0 else float("nan")
    return ResultRow(
        symbol=samples.symbol,
        score=score,
        amp_bps=amp,
        spread_bps=spread,
        median_spread_bps=med_spread,
        latest_spread_bps=latest_spread,
        latest_mid=qs[-1].mid,
        cycle_seconds=period,
        coherence=coherence,
        range_bps=realized_range_bps(qs),
        vol_bps=realized_vol_bps(qs),
        samples=len(qs),
        errors=samples.errors,
    )


# ---------------- Scanner ----------------

def resolve_symbols(exchange: str, symbols_arg: str, max_symbols: int) -> List[str]:
    if symbols_arg.lower() == "common":
        raw = COINBASE_COMMON if exchange == "coinbase" else KRAKEN_COMMON
        try:
            return (coinbase_filter_available(raw) if exchange == "coinbase" else kraken_filter_available(raw))[:max_symbols]
        except Exception as exc:
            print(f"WARNING: could not filter common symbols against product list: {exc}")
            return raw[:max_symbols]
    if symbols_arg.lower() == "auto":
        return (coinbase_list_products() if exchange == "coinbase" else kraken_list_products())[:max_symbols]
    return [s.strip() for s in symbols_arg.split(",") if s.strip()][:max_symbols]


def fetch_quote(exchange: str, symbol: str) -> Quote:
    if exchange == "coinbase":
        return coinbase_quote(symbol)
    if exchange == "kraken":
        return kraken_quote(symbol)
    raise ValueError(f"Unsupported exchange: {exchange}")


def sample_quotes(exchange: str, symbols: List[str], sample_seconds: float, interval: float, workers: int) -> dict[str, SymbolSamples]:
    state = {s: SymbolSamples(symbol=s) for s in symbols}
    deadline = time.time() + sample_seconds
    round_no = 0
    print(f"Sampling {len(symbols)} symbols from {exchange} for {sample_seconds:g}s every {interval:g}s")
    print("Press Ctrl+C to stop early and summarize collected samples.\n")
    try:
        while time.time() < deadline:
            round_no += 1
            t_start = time.time()
            ok = 0
            fail = 0
            with futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                fut_map = {pool.submit(fetch_quote, exchange, s): s for s in symbols}
                for fut in futures.as_completed(fut_map):
                    s = fut_map[fut]
                    try:
                        state[s].add(fut.result())
                        ok += 1
                    except Exception:
                        state[s].errors += 1
                        fail += 1
            elapsed = time.time() - t_start
            remaining = max(0.0, deadline - time.time())
            counts = [len(v.quotes) for v in state.values()]
            print(
                f"round={round_no:03d} ok={ok:3d} fail={fail:3d} "
                f"elapsed={elapsed:5.2f}s samples={min(counts) if counts else 0}-{max(counts) if counts else 0} "
                f"remaining={remaining:6.1f}s",
                flush=True,
            )
            time.sleep(min(max(0.0, interval - elapsed), remaining))
    except KeyboardInterrupt:
        print("\nStopped early by user; summarizing collected samples.\n")
    return state


def print_table(rows: List[ResultRow], top: int, min_score: float) -> None:
    rows = [r for r in rows if r is not None and math.isfinite(r.score)]
    rows.sort(key=lambda r: r.score, reverse=True)
    print("\nResults\n-------")
    if not rows:
        print("No usable results. Try longer sample_seconds, fewer symbols, or a larger interval.")
        return
    header = (
        f"{'rank':>4}  {'symbol':>14}  {'score':>8}  {'amp_bps':>8}  "
        f"{'spread_bps':>10}  {'med_spread':>10}  {'latest_mid':>14}  "
        f"{'cycle_m':>8}  {'coh':>6}  {'range_bps':>9}  {'vol_bps':>8}  {'samples':>7}  {'errors':>6}"
    )
    print(header)
    print("-" * len(header))
    for idx, r in enumerate(rows[:top], start=1):
        flag = "*" if r.score >= min_score else " "
        print(
            f"{idx:>4}{flag} {r.symbol:>14}  {r.score:8.4f}  {r.amp_bps:8.2f}  "
            f"{r.spread_bps:10.2f}  {r.median_spread_bps:10.2f}  {r.latest_mid:14.8g}  "
            f"{r.cycle_seconds/60.0:8.2f}  {r.coherence:6.2f}  {r.range_bps:9.2f}  {r.vol_bps:8.2f}  "
            f"{r.samples:7d}  {r.errors:6d}"
        )
    winners = [r for r in rows if r.score >= min_score]
    print()
    if winners:
        print(f"FOUND {len(winners)} symbols with score >= {min_score:g}:")
        for r in winners[:top]:
            print(f"  {r.symbol}: score={r.score:.3f}, amp={r.amp_bps:.2f}bps, spread={r.spread_bps:.2f}bps, cycle={r.cycle_seconds/60.0:.2f}m")
    else:
        best = rows[0]
        print(
            f"No symbol reached score >= {min_score:g}. Best was {best.symbol} with score={best.score:.4f} "
            f"(amp={best.amp_bps:.2f}bps, spread={best.spread_bps:.2f}bps)."
        )


def parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Find crypto pairs where live cycle amplitude / spread exceeds a threshold.")
    p.add_argument("--exchange", choices=["coinbase", "kraken"], default="coinbase")
    p.add_argument("--symbols", default="common", help="'common', 'auto', or comma-separated symbols. Coinbase: BTC-USD. Kraken: XBT/USD.")
    p.add_argument("--max-symbols", type=int, default=40)
    p.add_argument("--sample-seconds", type=float, default=900.0)
    p.add_argument("--interval", type=float, default=5.0)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--min-score", type=float, default=1.0)
    p.add_argument("--spread-method", choices=["latest", "median", "p75"], default="median")
    p.add_argument("--min-cycle-seconds", type=float, default=60.0)
    p.add_argument("--max-cycle-seconds", type=float, default=900.0)
    p.add_argument("--period-step-seconds", type=float, default=5.0)
    return p.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    if args.sample_seconds < args.interval * 5:
        print("WARNING: sample_seconds is short relative to interval; results may be meaningless.")
    symbols = resolve_symbols(args.exchange, args.symbols, args.max_symbols)
    if not symbols:
        print("No symbols resolved. Try --symbols common or pass explicit symbols.")
        return 2
    print("Symbols:")
    print(", ".join(symbols))
    print()
    state = sample_quotes(args.exchange, symbols, args.sample_seconds, args.interval, args.workers)
    rows = [summarize_symbol(state[s], args) for s in symbols]
    print_table([r for r in rows if r is not None], args.top, args.min_score)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
