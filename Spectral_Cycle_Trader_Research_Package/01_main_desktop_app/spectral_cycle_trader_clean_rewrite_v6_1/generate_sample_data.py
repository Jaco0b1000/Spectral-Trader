from pathlib import Path
import numpy as np
import pandas as pd

np.random.seed(7)
periods = 14 * 24 * 60
start = pd.Timestamp("2026-05-01 00:00:00", tz="UTC")
ts = pd.date_range(start=start, periods=periods, freq="1min")
t = np.arange(periods)
base = 68000.0
cycles = (
    0.012 * np.sin(2*np.pi*t/(6*60)) +
    0.0045 * np.sin(2*np.pi*t/55) +
    0.0020 * np.sin(2*np.pi*t/21)
)
noise = np.random.normal(0, 0.00045, size=periods)
drift = np.linspace(0, 0.08, periods) / periods
logp = np.log(base) + cycles + np.cumsum(noise + drift)
close = np.exp(logp)
spread_bps = np.random.uniform(1.5, 7.0, size=periods)
spread = close * spread_bps / 10000.0
bid = close - spread/2
ask = close + spread/2
open_ = np.r_[close[0], close[:-1]]
rng = close * np.random.uniform(0.0002, 0.002, size=periods)
high = np.maximum(open_, close) + rng/2
low = np.minimum(open_, close) - rng/2
vol = np.random.lognormal(2.7, 0.5, size=periods)

df = pd.DataFrame({
    "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
    "open": np.round(open_, 2),
    "high": np.round(high, 2),
    "low": np.round(low, 2),
    "close": np.round(close, 2),
    "bid": np.round(bid, 2),
    "ask": np.round(ask, 2),
    "volume": np.round(vol, 6),
})
out = Path(__file__).resolve().parent / "sample_btc_1m.csv"
df.to_csv(out, index=False)
print(f"Wrote {out} with {len(df)} rows")
