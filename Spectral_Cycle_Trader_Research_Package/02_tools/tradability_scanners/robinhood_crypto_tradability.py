#!/usr/bin/env python3
"""
robinhood_crypto_tradability.py

Robinhood Crypto live tradability scanner.

Purpose:
    Samples Robinhood Crypto quote data across many symbols and ranks them by:

        score = realized_volatility_bps / spread_bps

    or by other simple movement/spread metrics.

Important:
    This script uses your Robinhood Crypto API key and private key.
    It does not place orders.
    It is for research and venue-cost diagnostics only.

Environment variables:
    RH_API_KEY
    RH_BASE64_PRIVATE_KEY

Example:
    python robinhood_crypto_tradability.py --sample-seconds 300 --interval 2 --top 20

Observed Robinhood quote response fields:
    bid_inclusive_of_sell_spread
    ask_inclusive_of_buy_spread
    price

Why this matters:
    In our live testing, Robinhood crypto spreads were often around 190 bps.
    Short-cycle Fourier signals were often 3-10 bps. That makes short-cycle
    trading economically unattractive on Robinhood, even when the signal engine
    detects valid trough/peak turns.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

try:
    from nacl.signing import SigningKey
except Exception as exc:
    raise SystemExit("Missing dependency pynacl. Install with: python -m pip install pynacl") from exc


DEFAULT_SYMBOLS = [
    "BTC-USD", "ETH-USD", "DOGE-USD", "SOL-USD", "XRP-USD", "ADA-USD", "LINK-USD",
    "AVAX-USD", "LTC-USD", "BCH-USD", "UNI-USD", "AAVE-USD", "NEAR-USD", "DOT-USD",
    "ATOM-USD", "SHIB-USD", "PEPE-USD", "BONK-USD", "WIF-USD", "HBAR-USD", "SUI-USD",
    "ONDO-USD", "ZEC-USD", "RENDER-USD", "PYTH-USD", "SEI-USD", "APT-USD", "ARB-USD",
    "INJ-USD", "ICP-USD", "TIA-USD", "OP-USD",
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
class Samples:
    symbol: str
    quotes: List[Quote] = field(default_factory=list)
    errors: int = 0


class RobinhoodCryptoClient:
    def __init__(self, api_key: str, base64_private_key: str, base_url: str = "https://trading.robinhood.com"):
        self.api_key = api_key.strip()
        self.base64_private_key = base64_private_key.strip()
        self.base_url = base_url.rstrip("/")
        if not self.api_key:
            raise ValueError("RH_API_KEY is empty")
        if not self.base64_private_key:
            raise ValueError("RH_BASE64_PRIVATE_KEY is empty")
        self.signing_key = SigningKey(base64.b64decode(self.base64_private_key))

    def _headers(self, method: str, path: str, body: str = "") -> Dict[str, str]:
        ts = str(int(time.time()))
        message = f"{self.api_key}{ts}{path}{method}{body}"
        sig = self.signing_key.sign(message.encode("utf-8")).signature
        return {
            "x-api-key": self.api_key,
            "x-signature": base64.b64encode(sig).decode("utf-8"),
            "x-timestamp": ts,
            "Content-Type": "application/json",
        }

    def get_json(self, path: str) -> Any:
        method = "GET"
        url = self.base_url + path
        req = urllib.request.Request(url, headers=self._headers(method, path), method=method)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def quote(self, symbol: str) -> Quote:
        encoded = urllib.parse.quote(symbol, safe="")
        # Robinhood has used this path in the app adapter; adjust here if their docs change.
        path = f"/api/v1/crypto/marketdata/best_bid_ask/?symbol={encoded}"
        data = self.get_json(path)

        item = data
        if isinstance(data, dict) and "results" in data:
            results = data.get("results") or []
            if not results:
                raise RuntimeError(f"No results for {symbol}: {data}")
            item = results[0]

        bid = item.get("bid") or item.get("bid_price") or item.get("bid_inclusive_of_sell_spread")
        ask = item.get("ask") or item.get("ask_price") or item.get("ask_inclusive_of_buy_spread")
        if bid is None or ask is None:
            price = item.get("price")
            if price is None:
                raise RuntimeError(f"Could not parse quote for {symbol}: {data}")
            bid = ask = price

        bid = float(bid)
        ask = float(ask)
        mid = (bid + ask) / 2.0
        spread_bps = (ask - bid) / mid * 10000.0 if mid > 0 else float("nan")
        return Quote(symbol=symbol, bid=bid, ask=ask, mid=mid, spread_bps=spread_bps, ts=time.time())


def realized_vol_bps(quotes: List[Quote]) -> float:
    if len(quotes) < 3:
        return float("nan")
    returns = []
    prev = quotes[0].mid
    for q in quotes[1:]:
        if prev > 0 and q.mid > 0:
            returns.append(10000.0 * math.log(q.mid / prev))
        prev = q.mid
    if len(returns) < 2:
        return float("nan")
    return statistics.stdev(returns) * math.sqrt(len(returns))


def realized_range_bps(quotes: List[Quote]) -> float:
    if len(quotes) < 2:
        return float("nan")
    base = quotes[0].mid
    vals = [10000.0 * math.log(q.mid / base) for q in quotes if q.mid > 0 and base > 0]
    return max(vals) - min(vals) if vals else float("nan")


def median(xs: List[float]) -> float:
    clean = [x for x in xs if math.isfinite(x)]
    return statistics.median(clean) if clean else float("nan")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS), help="Comma-separated symbols.")
    p.add_argument("--sample-seconds", type=float, default=300)
    p.add_argument("--interval", type=float, default=2)
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--vol-method", choices=["realized", "range"], default="realized")
    p.add_argument("--spread-method", choices=["latest", "median"], default="latest")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    client = RobinhoodCryptoClient(
        api_key=os.environ.get("RH_API_KEY", ""),
        base64_private_key=os.environ.get("RH_BASE64_PRIVATE_KEY", ""),
    )
    state = {s: Samples(symbol=s) for s in symbols}
    deadline = time.time() + args.sample_seconds
    print(f"Sampling {len(symbols)} symbols for {args.sample_seconds:g}s every {args.interval:g}s; vol_method={args.vol_method}; spread_method={args.spread_method}")

    while time.time() < deadline:
        start = time.time()
        for s in symbols:
            try:
                state[s].quotes.append(client.quote(s))
            except Exception:
                state[s].errors += 1
        sleep_for = max(0.0, args.interval - (time.time() - start))
        time.sleep(min(sleep_for, max(0.0, deadline - time.time())))

    rows = []
    for s, samples in state.items():
        qs = samples.quotes
        if len(qs) < 3:
            continue
        vol = realized_vol_bps(qs) if args.vol_method == "realized" else realized_range_bps(qs)
        spreads = [q.spread_bps for q in qs]
        spread = spreads[-1] if args.spread_method == "latest" else median(spreads)
        latest_mid = qs[-1].mid
        score = vol / spread if spread and math.isfinite(spread) and spread > 0 else float("nan")
        rows.append((score, s, vol, spreads[-1], median(spreads), latest_mid, len(qs), samples.errors))

    rows.sort(reverse=True, key=lambda x: x[0] if math.isfinite(x[0]) else -1)
    print(f"{'rank':>4}  {'symbol':>12}  {'score':>8}  {'vol_bps':>7}  {'latest_spread_bps':>17}  {'median_spread_bps':>17}  {'latest_mid':>13}  {'samples':>7}  {'errors':>6}")
    print("-" * 100)
    for i, (score, s, vol, latest_spread, med_spread, latest_mid, n, errors) in enumerate(rows[:args.top], start=1):
        print(f"{i:4d}  {s:>12}  {score:8.4f}  {vol:7.2f}  {latest_spread:17.2f}  {med_spread:17.2f}  {latest_mid:13.8g}  {n:7d}  {errors:6d}")

    if rows:
        best = rows[0]
        print()
        print(f"Winner: {best[1]} with tradability_score={best[0]:.4f}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
