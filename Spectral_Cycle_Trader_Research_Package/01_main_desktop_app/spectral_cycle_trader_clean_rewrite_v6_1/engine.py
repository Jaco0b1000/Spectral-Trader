"""
Engine for the Spectral Cycle Trader desktop app.

v6 changes:
- macro trend reporting plus optional enforcement above the local spectral/cycle model
- dynamic position caps during macro weakness/bearish conditions
- optional trailing stop and max-hold exits
- completed-trade, regime, cycle, macro-regime, and benchmark reports
- percentage-based trade/position sizing
- CPU worker support for rolling signal generation
- v4 bull-market preset, adaptive macro position sizing, and 5-second data tooling
- no real order placement
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor
import math
import time

import numpy as np
import pandas as pd


@dataclass
class StrategyConfig:
    history_minutes: float = 360.0
    min_samples: int = 120
    evaluate_seconds: float = 300.0
    min_cycle_minutes: float = 20.0
    max_cycle_minutes: float = 240.0
    entry_z: float = 0.70
    min_amplitude_bps: float = 8.0
    min_peak_to_median_power: float = 2.0
    max_spread_bps: float = 25.0
    estimated_fee_bps: float = 10.0
    min_edge_bps: float = 15.0
    max_trade_pct_equity: float = 10.0
    max_position_pct_equity: float = 30.0
    sell_position_pct: float = 100.0
    initial_cash: float = 1000.0
    workers: int = 0
    block_buy_in_trend_down: bool = False

    # Macro trend gate. The local cycle model is allowed to time entries only after this
    # higher-level trend model says buying is acceptable.
    macro_filter_enabled: bool = True
    block_buy_in_macro_bear: bool = True
    macro_short_minutes: float = 720.0      # 12 hours
    macro_long_minutes: float = 2880.0      # 48 hours
    macro_bull_max_position_pct_equity: float = 50.0
    macro_bear_max_position_pct_equity: float = 0.0
    macro_weak_max_position_pct_equity: float = 10.0
    macro_bull_edge_relief_bps: float = 5.0
    macro_bull_amplitude_relief_bps: float = 2.0
    macro_weak_extra_edge_bps: float = 10.0
    macro_weak_extra_amplitude_bps: float = 5.0

    # Position-level defensive exits. trailing_stop_bps=0 or max_hold_minutes=0 disables them.
    trailing_stop_bps: float = 600.0        # 6% trailing stop from highest mid after entry
    max_hold_minutes: float = 1440.0        # 24h maximum hold


@dataclass
class Signal:
    decision: str
    reason: str
    regime: str = "UNKNOWN"
    macro_regime: str = "UNKNOWN"
    force_exit: bool = False
    cycle_minutes: float = 0.0
    amplitude_bps: float = 0.0
    phase_position: float = 0.0
    slope_bps: float = 0.0
    peak_to_median_power: float = 0.0
    usable_bins: int = 0
    samples: int = 0
    window_minutes: float = 0.0


@dataclass
class Fill:
    side: str
    qty: float
    price: float
    notional: float
    fee: float
    realized_pnl: float = 0.0
    avg_cost_before: float = 0.0


class PaperPortfolio:
    """Simple long-only crypto portfolio with average-cost realized PnL."""

    def __init__(self, cash: float, fee_bps: float = 0.0):
        self.cash = float(cash)
        self.qty = 0.0
        self.fee_bps = float(fee_bps)
        self.realized_fees = 0.0
        self.realized_pnl = 0.0
        self.avg_cost_per_unit = 0.0  # includes buy fees

    def equity(self, bid: float, ask: float) -> float:
        mid = (bid + ask) / 2.0
        return self.cash + self.qty * mid

    def liquidation_equity(self, bid: float) -> float:
        gross = self.qty * bid
        fee = gross * self.fee_bps / 10000.0
        return self.cash + gross - fee

    def position_usd(self, bid: float, ask: float) -> float:
        mid = (bid + ask) / 2.0
        return self.qty * mid

    def buy(self, ask: float, notional: float) -> Optional[Fill]:
        notional = max(0.0, float(notional))
        if notional <= 0 or self.cash <= 0 or ask <= 0:
            return None

        # Spend amount excludes fee. If cash is tight, scale spend so spend+fee fits cash.
        fee_rate = self.fee_bps / 10000.0
        spend = min(notional, self.cash / (1.0 + fee_rate))
        if spend <= 0:
            return None
        fee = spend * fee_rate
        qty = spend / ask
        if qty <= 0:
            return None

        old_qty = self.qty
        old_cost = old_qty * self.avg_cost_per_unit
        new_cost = spend + fee
        new_qty = old_qty + qty
        self.avg_cost_per_unit = (old_cost + new_cost) / new_qty if new_qty > 0 else 0.0

        self.cash -= spend + fee
        self.qty = new_qty
        self.realized_fees += fee
        return Fill("BUY", qty, ask, spend, fee, 0.0, self.avg_cost_per_unit)

    def sell(self, bid: float, notional: float) -> Optional[Fill]:
        if self.qty <= 0 or bid <= 0:
            return None
        desired_qty = max(0.0, float(notional)) / bid if notional > 0 else self.qty
        qty = min(self.qty, desired_qty if desired_qty > 0 else self.qty)
        if qty <= 0:
            return None
        gross = qty * bid
        fee = gross * self.fee_bps / 10000.0
        avg_before = self.avg_cost_per_unit
        basis = qty * avg_before
        realized = gross - fee - basis

        self.cash += gross - fee
        self.qty -= qty
        if self.qty <= 1e-12:
            self.qty = 0.0
            self.avg_cost_per_unit = 0.0
        self.realized_fees += fee
        self.realized_pnl += realized
        return Fill("SELL", qty, bid, gross, fee, realized, avg_before)


def _normalize_numeric_timestamp(values: np.ndarray) -> np.ndarray:
    ts = values.astype(float)
    finite = ts[np.isfinite(ts)]
    if finite.size == 0:
        raise ValueError("Timestamp column has no valid numeric values")
    median_abs = float(np.nanmedian(np.abs(finite)))
    if median_abs > 1e17:       # nanoseconds
        return ts / 1_000_000_000.0
    if median_abs > 1e14:       # microseconds
        return ts / 1_000_000.0
    if median_abs > 1e11:       # milliseconds
        return ts / 1_000.0
    return ts                   # seconds


def parse_timestamp_seconds(series: pd.Series) -> np.ndarray:
    numeric = pd.to_numeric(series, errors="coerce")
    numeric_ratio = float(numeric.notna().mean()) if len(series) else 0.0
    if numeric_ratio >= 0.80:
        return _normalize_numeric_timestamp(numeric.to_numpy(dtype=float))

    parsed = pd.to_datetime(series, errors="coerce", utc=True)
    valid_ratio = float(parsed.notna().mean()) if len(parsed) else 0.0
    if valid_ratio < 0.80:
        raise ValueError("Could not parse timestamp column as datetime or numeric unix time")
    epoch = pd.Timestamp("1970-01-01T00:00:00Z")
    return (parsed - epoch).dt.total_seconds().to_numpy(dtype=float)


def _find_column(cols: Dict[str, Any], aliases: List[str]) -> Optional[Any]:
    """Find a column using forgiving alias matching."""
    normalized = {}
    for key, original in cols.items():
        k = str(key).strip().lower()
        normalized[k] = original
        normalized[k.replace("_", "").replace(" ", "").replace("-", "")] = original
    for alias in aliases:
        a = alias.strip().lower()
        if a in normalized:
            return normalized[a]
        compact = a.replace("_", "").replace(" ", "").replace("-", "")
        if compact in normalized:
            return normalized[compact]
    return None


def load_csv_quotes(csv_path: str | Path, symbol: str = "BTC-USD") -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Load candles/quotes from a CSV.

    Supported formats:
    - App/downloader format: timestamp, close or timestamp, bid, ask
    - Common formats: Date/Datetime/Time/Open Time + Close
    - Binance monthly raw kline CSV without headers:
      open_time, open, high, low, close, volume, close_time, ...

    Raw Binance aggTrades are not candle files. Use the included 5-second downloader
    to aggregate aggTrades into bars before backtesting.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(path)

    raw = pd.read_csv(path)
    cols = {str(c).strip().lower(): c for c in raw.columns}
    data_format = "headered_csv"

    timestamp_col = _find_column(cols, [
        "timestamp", "time", "datetime", "date", "date_time", "open_time",
        "open time", "opentime", "start_time", "start time", "bucket_start",
        "bucket start", "t"
    ])
    close_col = _find_column(cols, ["close", "last", "price", "mid", "mid_price", "mid price"])
    bid_col = _find_column(cols, ["bid", "best_bid", "best bid"])
    ask_col = _find_column(cols, ["ask", "best_ask", "best ask"])

    # If there is no recognizable timestamp header, it is often a raw Binance
    # monthly kline file with no header row. Re-read without headers and treat
    # columns as Binance kline fields.
    if timestamp_col is None:
        raw_no_header = pd.read_csv(path, header=None)
        if raw_no_header.shape[1] >= 6:
            # Binance raw klines have at least:
            # 0 open_time, 1 open, 2 high, 3 low, 4 close, 5 volume
            first_col_numeric = pd.to_numeric(raw_no_header.iloc[:, 0], errors="coerce").notna().mean()
            close_numeric = pd.to_numeric(raw_no_header.iloc[:, 4], errors="coerce").notna().mean()
            if first_col_numeric >= 0.80 and close_numeric >= 0.80:
                raw = raw_no_header
                timestamp_col = 0
                close_col = 4
                bid_col = None
                ask_col = None
                data_format = "binance_raw_kline_no_header"
            else:
                raise ValueError(
                    "CSV has no recognized timestamp column. Expected a column named timestamp/time/date/open_time, "
                    "or a raw Binance kline CSV with open_time in column 1 and close in column 5. "
                    "If this is raw aggTrades data, use RUN_5S_DATA_DOWNLOADER.bat to aggregate it first."
                )
        else:
            raise ValueError(
                "CSV has no recognized timestamp column. Expected timestamp/time/date/open_time, "
                "or a raw Binance kline CSV."
            )

    ts = parse_timestamp_seconds(raw[timestamp_col])

    if bid_col is not None and ask_col is not None:
        bid = pd.to_numeric(raw[bid_col], errors="coerce").to_numpy(dtype=float)
        ask = pd.to_numeric(raw[ask_col], errors="coerce").to_numpy(dtype=float)
    elif close_col is not None:
        close = pd.to_numeric(raw[close_col], errors="coerce").to_numpy(dtype=float)
        # Research/backtest approximation when only close is available.
        # Fees/slippage should still be modeled separately in the strategy settings.
        bid = close * (1.0 - 1.0 / 10000.0)
        ask = close * (1.0 + 1.0 / 10000.0)
    else:
        raise ValueError(
            "CSV must include either bid+ask columns or a close/price column. "
            "For raw Binance data, use kline files or the included aggTrades-to-5s converter."
        )

    df = pd.DataFrame({"ts": ts, "symbol": symbol, "bid": bid, "ask": ask})
    df = df.replace([np.inf, -np.inf], np.nan).dropna()
    df = df[(df["bid"] > 0) & (df["ask"] > 0)]
    df = df.sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    if df.empty:
        raise ValueError("No usable rows after parsing CSV")

    df["mid"] = (df["bid"] + df["ask"]) / 2.0
    df["spread_bps"] = (df["ask"] - df["bid"]) / df["mid"] * 10000.0

    spacing = 0.0
    duration_minutes = 0.0
    if len(df) >= 2:
        diffs = np.diff(df["ts"].to_numpy(dtype=float))
        positive = diffs[diffs > 0]
        spacing = float(np.median(positive)) if len(positive) else 0.0
        duration_minutes = float((df["ts"].iloc[-1] - df["ts"].iloc[0]) / 60.0)

    diagnostics = {
        "path": str(path),
        "input_rows": int(len(raw)),
        "usable_rows": int(len(df)),
        "source_spacing_seconds": spacing,
        "duration_minutes": duration_minutes,
        "start_utc": pd.to_datetime(df["ts"].iloc[0], unit="s", utc=True).isoformat(),
        "end_utc": pd.to_datetime(df["ts"].iloc[-1], unit="s", utc=True).isoformat(),
        "columns": [str(c) for c in raw.columns],
        "data_format": data_format,
    }
    if len(df) >= 2 and spacing < 1.0:
        raise ValueError(
            f"Timestamp spacing parsed as {spacing:.6f}s. Expected seconds-level spacing. "
            "This usually means timestamps were divided too many times or raw trades were selected instead of candles."
        )
    return df, diagnostics

def _linear_detrend(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    xm = float(np.mean(x))
    ym = float(np.mean(y))
    dx = x - xm
    denom = float(np.sum(dx * dx))
    if denom <= 0:
        return y - ym
    slope = float(np.sum(dx * (y - ym)) / denom)
    intercept = ym - slope * xm
    return y - (slope * x + intercept)


def estimate_regime_from_prices(prices: np.ndarray) -> str:
    if len(prices) < 30 or np.any(prices <= 0):
        return "UNKNOWN"
    logp = np.log(prices)
    total_move_bps = float((logp[-1] - logp[0]) * 10000.0)
    realized_bps = float(np.std(np.diff(logp)) * math.sqrt(max(1, len(logp))) * 10000.0)
    trend_strength = abs(total_move_bps) / max(realized_bps, 1e-9)
    if trend_strength > 0.85 and total_move_bps > 0:
        return "TREND_UP"
    if trend_strength > 0.85 and total_move_bps < 0:
        return "TREND_DOWN"
    return "RANGE"


_FFT_CACHE: Dict[Tuple[int, float], Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def _cached_fft_helpers(n: int, dt_minutes: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    key = (int(n), round(float(dt_minutes), 9))
    cached = _FFT_CACHE.get(key)
    if cached is not None:
        return cached
    win = np.hanning(n)
    freqs = np.fft.rfftfreq(n, d=dt_minutes)
    periods = np.full_like(freqs, np.inf, dtype=float)
    mask = freqs > 0
    periods[mask] = 1.0 / freqs[mask]
    _FFT_CACHE[key] = (win, freqs, periods)
    return win, freqs, periods


def analyze_arrays(ts: np.ndarray, mid: np.ndarray, cfg: StrategyConfig) -> Signal:
    n = len(mid)
    if n < cfg.min_samples:
        return Signal("HOLD", f"not enough samples: {n}/{cfg.min_samples}", samples=n)
    if n < 3 or np.any(mid <= 0):
        return Signal("HOLD", "bad data", samples=n)

    diffs = np.diff(ts)
    positive = diffs[diffs > 0]
    dt_seconds = float(np.median(positive)) if positive.size else 0.0
    if not math.isfinite(dt_seconds) or dt_seconds <= 0:
        return Signal("HOLD", "bad timestamp spacing", samples=n)
    dt_minutes = dt_seconds / 60.0
    window_minutes = float((ts[-1] - ts[0]) / 60.0)
    if window_minutes < max(cfg.min_cycle_minutes * 3.0, 5.0):
        return Signal("HOLD", f"window too short: {window_minutes:.1f}m", samples=n, window_minutes=window_minutes)

    x = (ts - ts[0]) / 60.0
    y = np.log(mid)
    detrended = _linear_detrend(x, y)
    detrended = detrended - np.mean(detrended)

    win, _freqs, periods = _cached_fft_helpers(n, dt_minutes)
    ywin = detrended * win
    spectrum = np.fft.rfft(ywin)
    power = np.abs(spectrum) ** 2

    max_cycle = min(cfg.max_cycle_minutes, window_minutes * 0.90)
    usable = np.where((periods >= cfg.min_cycle_minutes) & (periods <= max_cycle) & np.isfinite(periods))[0]
    if usable.size == 0:
        return Signal(
            "HOLD",
            (
                "no usable frequency bins; "
                f"samples={n}, spacing={dt_minutes:.2f}m, window={window_minutes:.1f}m, "
                f"configured_cycles={cfg.min_cycle_minutes:.1f}-{cfg.max_cycle_minutes:.1f}m, "
                f"effective_max_cycle={max_cycle:.1f}m"
            ),
            samples=n,
            window_minutes=window_minutes,
        )

    usable_power = power[usable]
    peak_local = int(np.argmax(usable_power))
    peak_idx = int(usable[peak_local])
    median_power = float(np.median(usable_power)) if usable_power.size else 0.0
    peak_power = float(power[peak_idx])
    peak_to_median = peak_power / max(median_power, 1e-30)
    regime = estimate_regime_from_prices(mid)

    if peak_to_median < cfg.min_peak_to_median_power:
        return Signal(
            "HOLD",
            f"weak spectral peak: {peak_to_median:.2f} < {cfg.min_peak_to_median_power:.2f}",
            regime=regime,
            cycle_minutes=float(periods[peak_idx]),
            peak_to_median_power=peak_to_median,
            usable_bins=int(usable.size),
            samples=n,
            window_minutes=window_minutes,
        )

    filtered_spec = np.zeros_like(spectrum)
    for k in (peak_idx - 1, peak_idx, peak_idx + 1):
        if 0 < k < len(spectrum):
            filtered_spec[k] = spectrum[k]
    component = np.fft.irfft(filtered_spec, n=n) / max(float(np.mean(win)), 1e-9)

    amp = float((np.nanmax(component) - np.nanmin(component)) / 2.0)
    amplitude_bps = abs(amp) * 10000.0
    if not math.isfinite(amplitude_bps) or amplitude_bps <= 0:
        return Signal("HOLD", "zero cycle amplitude", regime=regime, samples=n, window_minutes=window_minutes)

    pos = float(component[-1] / max(abs(amp), 1e-12))
    pos = max(-2.0, min(2.0, pos))
    slope_bps = float((component[-1] - component[-2]) * 10000.0) if len(component) >= 2 else 0.0
    cycle_minutes = float(periods[peak_idx])

    if amplitude_bps < cfg.min_amplitude_bps:
        return Signal(
            "HOLD",
            f"cycle amplitude too small: {amplitude_bps:.2f}bps < {cfg.min_amplitude_bps:.2f}bps",
            regime=regime,
            cycle_minutes=cycle_minutes,
            amplitude_bps=amplitude_bps,
            phase_position=pos,
            slope_bps=slope_bps,
            peak_to_median_power=peak_to_median,
            usable_bins=int(usable.size),
            samples=n,
            window_minutes=window_minutes,
        )

    if pos <= -cfg.entry_z and slope_bps > 0:
        decision = "BUY"
        reason = "cycle trough turning upward"
    elif pos >= cfg.entry_z and slope_bps < 0:
        decision = "SELL"
        reason = "cycle peak turning downward"
    else:
        decision = "HOLD"
        reason = "no entry trigger"

    return Signal(
        decision=decision,
        reason=reason,
        regime=regime,
        cycle_minutes=cycle_minutes,
        amplitude_bps=amplitude_bps,
        phase_position=pos,
        slope_bps=slope_bps,
        peak_to_median_power=peak_to_median,
        usable_bins=int(usable.size),
        samples=n,
        window_minutes=window_minutes,
    )


class SpectralCycleStrategy:
    def __init__(self, config: StrategyConfig):
        self.config = config

    def analyze(self, history: pd.DataFrame) -> Signal:
        return analyze_arrays(
            history["ts"].to_numpy(dtype=float),
            history["mid"].to_numpy(dtype=float),
            self.config,
        )


def build_evaluation_indices(q_ts: np.ndarray, evaluate_seconds: float) -> np.ndarray:
    if len(q_ts) == 0:
        return np.array([], dtype=int)
    step = max(1.0, float(evaluate_seconds))
    targets = np.arange(float(q_ts[0]), float(q_ts[-1]) + 1e-9, step)
    idx = np.searchsorted(q_ts, targets, side="left")
    idx = idx[idx < len(q_ts)]
    if idx.size == 0:
        return np.array([0], dtype=int)
    return np.unique(idx.astype(int))


def _compute_signals_sequential(q_ts: np.ndarray, q_mid: np.ndarray, eval_indices: np.ndarray, start_indices: np.ndarray, cfg: StrategyConfig) -> List[Signal]:
    out: List[Signal] = []
    for i, start_i in zip(eval_indices, start_indices):
        out.append(analyze_arrays(q_ts[start_i:i + 1], q_mid[start_i:i + 1], cfg))
    return out


def _compute_signal_chunk(q_ts: np.ndarray, q_mid: np.ndarray, eval_indices: np.ndarray, start_indices: np.ndarray, cfg: StrategyConfig, start: int, end: int) -> Tuple[int, List[Signal]]:
    chunk: List[Signal] = []
    for j in range(start, end):
        i = int(eval_indices[j])
        start_i = int(start_indices[j])
        chunk.append(analyze_arrays(q_ts[start_i:i + 1], q_mid[start_i:i + 1], cfg))
    return start, chunk


def compute_signals(q_ts: np.ndarray, q_mid: np.ndarray, eval_indices: np.ndarray, start_indices: np.ndarray, cfg: StrategyConfig) -> List[Signal]:
    workers = max(0, int(cfg.workers or 0))
    if workers <= 1 or len(eval_indices) < 2000:
        return _compute_signals_sequential(q_ts, q_mid, eval_indices, start_indices, cfg)

    # Threaded by chunks. Numpy FFT releases the GIL enough to make this useful on many machines;
    # it avoids Windows ProcessPool overhead and huge array copies.
    chunk_size = max(250, min(2500, len(eval_indices) // (workers * 8) or 250))
    ranges = [(s, min(s + chunk_size, len(eval_indices))) for s in range(0, len(eval_indices), chunk_size)]
    ordered: List[Tuple[int, List[Signal]]] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(_compute_signal_chunk, q_ts, q_mid, eval_indices, start_indices, cfg, s, e) for s, e in ranges]
        for fut in futures:
            ordered.append(fut.result())
    ordered.sort(key=lambda x: x[0])
    signals: List[Signal] = []
    for _, chunk in ordered:
        signals.extend(chunk)
    return signals


def compute_buy_hold_benchmark(quotes: pd.DataFrame, cfg: StrategyConfig) -> Dict[str, Any]:
    if quotes.empty:
        return {}
    first = quotes.iloc[0]
    last = quotes.iloc[-1]
    fee_rate = cfg.estimated_fee_bps / 10000.0
    first_ask = float(first["ask"])
    last_bid = float(last["bid"])
    spend = cfg.initial_cash / (1.0 + fee_rate) if first_ask > 0 else 0.0
    buy_fee = spend * fee_rate
    qty = spend / first_ask if first_ask > 0 else 0.0
    cash_left = cfg.initial_cash - spend - buy_fee

    mid = quotes["mid"].to_numpy(dtype=float)
    equity_curve = cash_left + qty * mid
    running_max = np.maximum.accumulate(equity_curve)
    drawdown = running_max - equity_curve
    gross_final = qty * last_bid
    sell_fee = gross_final * fee_rate
    final_equity = cash_left + gross_final - sell_fee
    ret_pct = (final_equity / cfg.initial_cash - 1.0) * 100.0 if cfg.initial_cash else 0.0
    return {
        "buy_hold_final_equity": float(final_equity),
        "buy_hold_return_pct": float(ret_pct),
        "buy_hold_pnl": float(final_equity - cfg.initial_cash),
        "buy_hold_max_drawdown": float(np.max(drawdown)) if len(drawdown) else 0.0,
        "buy_hold_max_drawdown_pct": float(np.max(drawdown) / max(cfg.initial_cash, 1e-9) * 100.0) if len(drawdown) else 0.0,
        "buy_hold_fees": float(buy_fee + sell_fee),
    }


def compute_macro_regime_arrays(quotes: pd.DataFrame, cfg: StrategyConfig) -> Dict[str, np.ndarray]:
    """Precompute macro trend labels from rolling moving averages.

    Macro regime is now always calculated for reporting. cfg.macro_filter_enabled
    controls enforcement, not whether the app measures the macro regime.
    """
    n = len(quotes)
    if n == 0:
        return {
            "macro_regime": np.array(["UNKNOWN"] * n, dtype=object),
            "macro_short_ma": np.full(n, np.nan),
            "macro_long_ma": np.full(n, np.nan),
        }

    ts = quotes["ts"].to_numpy(dtype=float)
    mid = quotes["mid"].to_numpy(dtype=float)
    diffs = np.diff(ts)
    positive = diffs[diffs > 0]
    spacing_seconds = float(np.median(positive)) if positive.size else 60.0
    spacing_minutes = max(spacing_seconds / 60.0, 1e-9)
    short_n = max(2, int(round(cfg.macro_short_minutes / spacing_minutes)))
    long_n = max(short_n + 1, int(round(cfg.macro_long_minutes / spacing_minutes)))

    ser = pd.Series(mid)
    short_ma = ser.rolling(short_n, min_periods=short_n).mean().to_numpy(dtype=float)
    long_ma = ser.rolling(long_n, min_periods=long_n).mean().to_numpy(dtype=float)

    # Approximate 1/4-long-window slope. This keeps the macro filter slow and avoids
    # responding to tiny local oscillations.
    slope_lag = max(1, long_n // 4)
    prior_long = np.roll(long_ma, slope_lag)
    prior_long[:slope_lag] = np.nan
    long_slope = long_ma - prior_long

    macro = np.array(["UNKNOWN"] * n, dtype=object)
    valid = np.isfinite(short_ma) & np.isfinite(long_ma) & np.isfinite(long_slope)
    bull = valid & (mid > long_ma) & (short_ma > long_ma) & (long_slope >= 0)
    bear = valid & (mid < long_ma) & (short_ma < long_ma) & (long_slope < 0)
    weak = valid & ~bull & ~bear & ((mid < long_ma) | (short_ma < long_ma) | (long_slope < 0))
    neutral = valid & ~bull & ~bear & ~weak
    macro[bull] = "MACRO_BULL"
    macro[bear] = "MACRO_BEAR"
    macro[weak] = "MACRO_WEAK"
    macro[neutral] = "MACRO_NEUTRAL"
    return {
        "macro_regime": macro,
        "macro_short_ma": short_ma,
        "macro_long_ma": long_ma,
    }


def make_force_exit_signal(base: Signal, reason: str, macro_regime: str) -> Signal:
    return Signal(
        decision="SELL",
        reason=reason,
        regime=base.regime,
        macro_regime=macro_regime,
        force_exit=True,
        cycle_minutes=base.cycle_minutes,
        amplitude_bps=max(base.amplitude_bps, 1e9),
        phase_position=base.phase_position,
        slope_bps=base.slope_bps,
        peak_to_median_power=base.peak_to_median_power,
        usable_bins=base.usable_bins,
        samples=base.samples,
        window_minutes=base.window_minutes,
    )


class Backtester:
    def __init__(self, config: StrategyConfig):
        self.config = config

    def effective_position_pct_cap(self, macro_regime: str) -> float:
        cfg = self.config
        cap = float(cfg.max_position_pct_equity)
        if not cfg.macro_filter_enabled:
            return cap
        if macro_regime == "MACRO_BULL":
            # In bull regimes, allow a higher cap so the bot can participate like v4.
            cap = min(max(cap, float(cfg.macro_bull_max_position_pct_equity)), 100.0)
        elif macro_regime == "MACRO_BEAR":
            cap = min(cap, float(cfg.macro_bear_max_position_pct_equity))
        elif macro_regime == "MACRO_WEAK":
            cap = min(cap, float(cfg.macro_weak_max_position_pct_equity))
        return max(0.0, cap)

    def current_limits(self, portfolio: PaperPortfolio, bid: float, ask: float, macro_regime: str = "UNKNOWN") -> Tuple[float, float, float]:
        cfg = self.config
        equity = portfolio.equity(bid, ask)
        max_trade_usd = max(0.0, equity * cfg.max_trade_pct_equity / 100.0)
        max_position_usd = max(0.0, equity * self.effective_position_pct_cap(macro_regime) / 100.0)
        return equity, max_trade_usd, max_position_usd

    def risk_check(self, signal: Signal, row: pd.Series, portfolio: PaperPortfolio) -> Tuple[bool, str]:
        cfg = self.config
        decision = signal.decision
        if decision not in ("BUY", "SELL"):
            return False, "no trade decision"

        if cfg.block_buy_in_trend_down and decision == "BUY" and signal.regime == "TREND_DOWN":
            return False, "buy blocked in TREND_DOWN"

        if (
            cfg.macro_filter_enabled
            and cfg.block_buy_in_macro_bear
            and decision == "BUY"
            and signal.macro_regime == "MACRO_BEAR"
        ):
            return False, "buy blocked in MACRO_BEAR"

        spread_bps = float(row["spread_bps"])
        if spread_bps > cfg.max_spread_bps:
            return False, f"spread too wide: {spread_bps:.2f}bps > {cfg.max_spread_bps:.2f}bps"

        # Forced exits from trailing stop / max-hold should not be blocked by the entry-edge test.
        if not signal.force_exit:
            cost_bps = spread_bps + 2.0 * cfg.estimated_fee_bps + cfg.min_edge_bps
            min_amp = cfg.min_amplitude_bps
            if cfg.macro_filter_enabled and decision == "BUY":
                if signal.macro_regime == "MACRO_BULL":
                    # Bull mode should behave closer to v4: lower friction gates, higher participation.
                    cost_bps = max(spread_bps + 2.0 * cfg.estimated_fee_bps, cost_bps - cfg.macro_bull_edge_relief_bps)
                    min_amp = max(0.0, min_amp - cfg.macro_bull_amplitude_relief_bps)
                elif signal.macro_regime == "MACRO_WEAK":
                    cost_bps += cfg.macro_weak_extra_edge_bps
                    min_amp += cfg.macro_weak_extra_amplitude_bps
            if signal.amplitude_bps < min_amp:
                return False, f"amplitude too small: {signal.amplitude_bps:.2f}bps < {min_amp:.2f}bps"
            if signal.amplitude_bps < cost_bps:
                return False, f"edge too small: amp {signal.amplitude_bps:.2f}bps < cost {cost_bps:.2f}bps"

        bid = float(row["bid"])
        ask = float(row["ask"])
        equity, max_trade_usd, max_position_usd = self.current_limits(portfolio, bid, ask, signal.macro_regime)
        if decision == "BUY":
            pos_usd = portfolio.position_usd(bid, ask)
            if portfolio.cash <= 1.0:
                return False, "no cash"
            if max_trade_usd <= 0.0:
                return False, "max trade percentage is zero"
            if max_position_usd <= 0.0:
                return False, "macro cap blocks position"
            if pos_usd >= max_position_usd:
                return False, "max position reached"
        if decision == "SELL":
            if portfolio.qty <= 0:
                return False, "no position to sell"
            if cfg.sell_position_pct <= 0 and not signal.force_exit:
                return False, "sell position percentage is zero"
        return True, "approved"

    def run(self, quotes: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, pd.DataFrame]]:
        cfg = self.config
        q = quotes.sort_values("ts").reset_index(drop=True).copy()
        q_ts = q["ts"].to_numpy(dtype=float)
        q_mid = q["mid"].to_numpy(dtype=float)
        macro_data = compute_macro_regime_arrays(q, cfg)
        macro_regime_arr = macro_data["macro_regime"]
        macro_short_ma_arr = macro_data["macro_short_ma"]
        macro_long_ma_arr = macro_data["macro_long_ma"]
        portfolio = PaperPortfolio(cfg.initial_cash, fee_bps=cfg.estimated_fee_bps)
        rows: List[Dict[str, Any]] = []
        fills = 0

        eval_indices = build_evaluation_indices(q_ts, cfg.evaluate_seconds)
        eval_ts = q_ts[eval_indices]
        start_indices = np.searchsorted(q_ts, eval_ts - cfg.history_minutes * 60.0, side="left")
        signals = compute_signals(q_ts, q_mid, eval_indices, start_indices, cfg)

        position_open_ts = 0.0
        position_open_price = 0.0
        position_open_regime = ""
        position_open_macro_regime = ""
        highest_mid_since_entry = 0.0
        cumulative_realized_pnl = 0.0

        for i, signal in zip(eval_indices, signals):
            row = q.iloc[int(i)]
            ts = float(q_ts[int(i)])
            bid = float(row["bid"])
            ask = float(row["ask"])
            mid = float(row["mid"])
            macro_regime = str(macro_regime_arr[int(i)])
            signal.macro_regime = macro_regime

            # Position-level defensive exits run above the spectral signal. They are allowed
            # to close risk even when the cycle model would otherwise HOLD.
            if portfolio.qty > 0 and position_open_ts > 0:
                highest_mid_since_entry = max(highest_mid_since_entry, mid) if highest_mid_since_entry > 0 else mid
                hold_now = (ts - position_open_ts) / 60.0
                # In MACRO_BULL, defensive time/stop exits are loosened so the bot can behave
                # closer to the v4 bull-market behavior. Set trailing/max-hold to 0 to disable.
                active_trailing_bps = cfg.trailing_stop_bps
                active_max_hold_minutes = cfg.max_hold_minutes
                if cfg.macro_filter_enabled and macro_regime == "MACRO_BULL":
                    active_trailing_bps = cfg.trailing_stop_bps * 1.75 if cfg.trailing_stop_bps > 0 else 0.0
                    active_max_hold_minutes = cfg.max_hold_minutes * 4.0 if cfg.max_hold_minutes > 0 else 0.0
                if active_trailing_bps > 0 and highest_mid_since_entry > 0:
                    drawdown_from_high_bps = (1.0 - mid / highest_mid_since_entry) * 10000.0
                    if drawdown_from_high_bps >= active_trailing_bps:
                        signal = make_force_exit_signal(signal, f"trailing stop hit: {drawdown_from_high_bps:.1f}bps", macro_regime)
                if signal.decision != "SELL" and active_max_hold_minutes > 0 and hold_now >= active_max_hold_minutes:
                    signal = make_force_exit_signal(signal, f"max hold time hit: {hold_now:.1f}m", macro_regime)

            equity_before, max_trade_usd, max_position_usd = self.current_limits(portfolio, bid, ask, macro_regime)
            approved, approval_reason = self.risk_check(signal, row, portfolio)

            fill = None
            entry_ts_for_sell = 0.0
            entry_price_for_sell = 0.0
            entry_regime_for_sell = ""
            entry_macro_regime_for_sell = ""

            if approved and signal.decision == "BUY":
                available_position = max(0.0, max_position_usd - portfolio.position_usd(bid, ask))
                notional = min(max_trade_usd, portfolio.cash, available_position)
                was_flat = portfolio.qty <= 1e-12
                fill = portfolio.buy(ask, notional)
                if fill is not None and was_flat:
                    position_open_ts = ts
                    position_open_price = fill.price
                    position_open_regime = signal.regime
                    position_open_macro_regime = signal.macro_regime
                    highest_mid_since_entry = mid
            elif approved and signal.decision == "SELL":
                entry_ts_for_sell = position_open_ts
                entry_price_for_sell = position_open_price
                entry_regime_for_sell = position_open_regime
                entry_macro_regime_for_sell = position_open_macro_regime
                position_value = portfolio.position_usd(bid, ask)
                sell_fraction = 1.0 if signal.force_exit else min(max(float(cfg.sell_position_pct), 0.0), 100.0) / 100.0
                sell_notional = position_value * sell_fraction
                fill = portfolio.sell(bid, sell_notional)
                if fill is not None and portfolio.qty <= 1e-12:
                    position_open_ts = 0.0
                    position_open_price = 0.0
                    position_open_regime = ""
                    position_open_macro_regime = ""
                    highest_mid_since_entry = 0.0

            if fill is not None:
                fills += 1
                cumulative_realized_pnl += fill.realized_pnl

            equity = portfolio.equity(bid, ask)
            hold_minutes = ((ts - entry_ts_for_sell) / 60.0) if (fill is not None and fill.side == "SELL" and entry_ts_for_sell > 0) else 0.0
            rows.append({
                "timestamp": pd.to_datetime(ts, unit="s", utc=True).isoformat(),
                "ts": ts,
                "bid": bid,
                "ask": ask,
                "mid": float(row["mid"]),
                "spread_bps": float(row["spread_bps"]),
                "decision": signal.decision,
                "decision_reason": signal.reason,
                "macro_regime": signal.macro_regime,
                "force_exit": bool(signal.force_exit),
                "macro_short_ma": float(macro_short_ma_arr[int(i)]) if np.isfinite(macro_short_ma_arr[int(i)]) else 0.0,
                "macro_long_ma": float(macro_long_ma_arr[int(i)]) if np.isfinite(macro_long_ma_arr[int(i)]) else 0.0,
                "approved": bool(approved),
                "approval_reason": approval_reason,
                "fill_side": fill.side if fill else "",
                "fill_qty": fill.qty if fill else 0.0,
                "fill_price": fill.price if fill else 0.0,
                "fill_notional": fill.notional if fill else 0.0,
                "fee": fill.fee if fill else 0.0,
                "fill_realized_pnl": fill.realized_pnl if fill else 0.0,
                "fill_avg_cost_before": fill.avg_cost_before if fill else 0.0,
                "cumulative_realized_pnl": cumulative_realized_pnl,
                "entry_timestamp": pd.to_datetime(entry_ts_for_sell, unit="s", utc=True).isoformat() if entry_ts_for_sell else "",
                "entry_price": entry_price_for_sell,
                "entry_regime": entry_regime_for_sell,
                "entry_macro_regime": entry_macro_regime_for_sell,
                "hold_minutes": hold_minutes,
                "cash": portfolio.cash,
                "position_qty": portfolio.qty,
                "position_usd": portfolio.position_usd(bid, ask),
                "equity": equity,
                "equity_before_trade": equity_before,
                "max_trade_usd_effective": max_trade_usd,
                "max_position_usd_effective": max_position_usd,
                "effective_position_pct_cap": self.effective_position_pct_cap(macro_regime),
                "regime": signal.regime,
                "cycle_minutes": signal.cycle_minutes,
                "amplitude_bps": signal.amplitude_bps,
                "phase_position": signal.phase_position,
                "slope_bps": signal.slope_bps,
                "peak_to_median_power": signal.peak_to_median_power,
                "usable_bins": signal.usable_bins,
                "samples": signal.samples,
                "window_minutes": signal.window_minutes,
            })

        results = pd.DataFrame(rows)
        benchmark = compute_buy_hold_benchmark(q, cfg)
        summary = summarize_results(results, cfg, fills, benchmark)
        reports = build_reports(results, summary)
        return results, summary, reports


def summarize_results(results: pd.DataFrame, cfg: StrategyConfig, fills: Optional[int] = None, benchmark: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if results.empty:
        return {"decision_rows": 0, "filled_trades": 0, "error": "no decision rows"}
    equity = results["equity"].astype(float)
    start_equity = float(equity.iloc[0])
    end_equity = float(equity.iloc[-1])
    running_max = equity.cummax()
    drawdown = running_max - equity
    filled = int((results["fill_side"] != "").sum()) if fills is None else int(fills)
    duration_years = 0.0
    if len(results) >= 2:
        duration_years = float((float(results["ts"].iloc[-1]) - float(results["ts"].iloc[0])) / (365.25 * 24 * 3600))
    ret = (end_equity / start_equity - 1.0) if start_equity else 0.0
    ann = ((1.0 + ret) ** (1.0 / duration_years) - 1.0) * 100.0 if duration_years > 0 and (1.0 + ret) > 0 else 0.0
    max_dd = float(drawdown.max())
    summary = {
        "decision_rows": int(len(results)),
        "filled_trades": filled,
        "approved_decisions": int(results["approved"].sum()),
        "buy_decisions": int((results["decision"] == "BUY").sum()),
        "sell_decisions": int((results["decision"] == "SELL").sum()),
        "hold_decisions": int((results["decision"] == "HOLD").sum()),
        "start_equity": start_equity,
        "end_equity": end_equity,
        "pnl": end_equity - start_equity,
        "return_pct": ret * 100.0,
        "annualized_return_pct": ann,
        "max_drawdown": max_dd,
        "max_drawdown_pct_start": max_dd / max(start_equity, 1e-9) * 100.0,
        "time_in_market_pct": float((results["position_usd"].astype(float) > 1e-8).mean() * 100.0),
        "total_fees": float(results["fee"].astype(float).sum()),
        "realized_pnl": float(results["fill_realized_pnl"].astype(float).sum()),
        "top_decision_reasons": results["decision_reason"].value_counts().head(6).to_dict(),
        "top_approval_reasons": results["approval_reason"].value_counts().head(6).to_dict(),
        "regimes": results["regime"].value_counts().head(6).to_dict(),
        "macro_regimes": results["macro_regime"].value_counts().head(8).to_dict() if "macro_regime" in results else {},
        "forced_exits": int(results["force_exit"].sum()) if "force_exit" in results else 0,
        "config": asdict(cfg),
    }
    if benchmark:
        summary.update(benchmark)
        summary["strategy_minus_buy_hold_return_pct"] = summary["return_pct"] - benchmark.get("buy_hold_return_pct", 0.0)
    return summary


def build_reports(results: pd.DataFrame, summary: Dict[str, Any]) -> Dict[str, pd.DataFrame]:
    reports: Dict[str, pd.DataFrame] = {}
    sells = results[results["fill_side"] == "SELL"].copy()
    if not sells.empty:
        closed_cols = [
            "entry_timestamp", "timestamp", "hold_minutes", "entry_price", "fill_price", "fill_qty",
            "fill_notional", "fee", "fill_realized_pnl", "entry_regime", "entry_macro_regime",
            "regime", "macro_regime", "cycle_minutes", "amplitude_bps", "peak_to_median_power",
            "decision_reason", "approval_reason", "force_exit", "equity",
        ]
        reports["closed_trades"] = sells[closed_cols].copy()

        regime = sells.groupby("entry_regime", dropna=False).agg(
            trades=("fill_realized_pnl", "count"),
            realized_pnl=("fill_realized_pnl", "sum"),
            avg_pnl=("fill_realized_pnl", "mean"),
            win_rate=("fill_realized_pnl", lambda s: float((s > 0).mean() * 100.0)),
            total_fees=("fee", "sum"),
            avg_hold_minutes=("hold_minutes", "mean"),
        ).reset_index().sort_values("realized_pnl", ascending=False)
        reports["pnl_by_regime"] = regime

        macro_regime = sells.groupby("entry_macro_regime", dropna=False).agg(
            trades=("fill_realized_pnl", "count"),
            realized_pnl=("fill_realized_pnl", "sum"),
            avg_pnl=("fill_realized_pnl", "mean"),
            win_rate=("fill_realized_pnl", lambda s: float((s > 0).mean() * 100.0)),
            total_fees=("fee", "sum"),
            avg_hold_minutes=("hold_minutes", "mean"),
        ).reset_index().sort_values("realized_pnl", ascending=False)
        reports["pnl_by_macro_regime"] = macro_regime

        bins = [0, 30, 60, 120, 240, 480, np.inf]
        labels = ["0-30m", "30-60m", "60-120m", "120-240m", "240-480m", "480m+"]
        sells["cycle_bucket"] = pd.cut(sells["cycle_minutes"].astype(float), bins=bins, labels=labels, include_lowest=True)
        cycle = sells.groupby("cycle_bucket", observed=False).agg(
            trades=("fill_realized_pnl", "count"),
            realized_pnl=("fill_realized_pnl", "sum"),
            avg_pnl=("fill_realized_pnl", "mean"),
            win_rate=("fill_realized_pnl", lambda s: float((s > 0).mean() * 100.0)),
            avg_amplitude_bps=("amplitude_bps", "mean"),
            avg_hold_minutes=("hold_minutes", "mean"),
        ).reset_index()
        reports["pnl_by_cycle_bucket"] = cycle
    else:
        reports["closed_trades"] = pd.DataFrame()
        reports["pnl_by_regime"] = pd.DataFrame()
        reports["pnl_by_cycle_bucket"] = pd.DataFrame()
        reports["pnl_by_macro_regime"] = pd.DataFrame()

    reports["benchmark_summary"] = pd.DataFrame([summary])
    return reports


def run_walk_forward(quotes: pd.DataFrame, cfg: StrategyConfig, segments: int = 2) -> pd.DataFrame:
    q = quotes.sort_values("ts").reset_index(drop=True)
    if q.empty:
        return pd.DataFrame()
    ts0 = float(q["ts"].iloc[0])
    ts1 = float(q["ts"].iloc[-1])
    edges = np.linspace(ts0, ts1, segments + 1)
    rows: List[Dict[str, Any]] = []
    for s in range(segments):
        lo, hi = edges[s], edges[s + 1]
        if s == segments - 1:
            part = q[(q["ts"] >= lo) & (q["ts"] <= hi)].copy()
        else:
            part = q[(q["ts"] >= lo) & (q["ts"] < hi)].copy()
        if len(part) < max(10, cfg.min_samples):
            continue
        _res, summary, _reports = Backtester(cfg).run(part)
        row = {
            "segment": s + 1,
            "start_utc": pd.to_datetime(part["ts"].iloc[0], unit="s", utc=True).isoformat(),
            "end_utc": pd.to_datetime(part["ts"].iloc[-1], unit="s", utc=True).isoformat(),
            "rows": int(len(part)),
            "strategy_return_pct": summary.get("return_pct", 0.0),
            "strategy_annualized_return_pct": summary.get("annualized_return_pct", 0.0),
            "strategy_max_drawdown_pct_start": summary.get("max_drawdown_pct_start", 0.0),
            "strategy_final_equity": summary.get("end_equity", 0.0),
            "filled_trades": summary.get("filled_trades", 0),
            "time_in_market_pct": summary.get("time_in_market_pct", 0.0),
            "buy_hold_return_pct": summary.get("buy_hold_return_pct", 0.0),
            "buy_hold_max_drawdown_pct": summary.get("buy_hold_max_drawdown_pct", 0.0),
            "strategy_minus_buy_hold_return_pct": summary.get("strategy_minus_buy_hold_return_pct", 0.0),
        }
        rows.append(row)
    return pd.DataFrame(rows)


def exploratory_config() -> StrategyConfig:
    return StrategyConfig(
        history_minutes=180.0,
        min_samples=60,
        evaluate_seconds=300.0,
        min_cycle_minutes=8.0,
        max_cycle_minutes=120.0,
        entry_z=0.45,
        min_amplitude_bps=0.25,
        min_peak_to_median_power=1.00,
        max_spread_bps=100.0,
        estimated_fee_bps=0.0,
        min_edge_bps=0.0,
        max_trade_pct_equity=10.0,
        max_position_pct_equity=30.0,
        sell_position_pct=100.0,
        initial_cash=1000.0,
        workers=0,
        block_buy_in_trend_down=False,
        macro_filter_enabled=False,
        block_buy_in_macro_bear=False,
        macro_bull_max_position_pct_equity=30.0,
        macro_bear_max_position_pct_equity=30.0,
        macro_weak_max_position_pct_equity=30.0,
        macro_bull_edge_relief_bps=0.0,
        macro_bull_amplitude_relief_bps=0.0,
        trailing_stop_bps=0.0,
        max_hold_minutes=0.0,
    )


def safer_paper_config() -> StrategyConfig:
    return StrategyConfig(
        history_minutes=360.0,
        min_samples=120,
        evaluate_seconds=300.0,
        min_cycle_minutes=20.0,
        max_cycle_minutes=240.0,
        entry_z=0.70,
        min_amplitude_bps=8.0,
        min_peak_to_median_power=2.00,
        max_spread_bps=25.0,
        estimated_fee_bps=10.0,
        min_edge_bps=15.0,
        max_trade_pct_equity=10.0,
        max_position_pct_equity=30.0,
        sell_position_pct=100.0,
        initial_cash=1000.0,
        workers=4,
        block_buy_in_trend_down=False,
        macro_filter_enabled=True,
        block_buy_in_macro_bear=True,
        macro_short_minutes=720.0,
        macro_long_minutes=2880.0,
        macro_bull_max_position_pct_equity=50.0,
        macro_bear_max_position_pct_equity=0.0,
        macro_weak_max_position_pct_equity=10.0,
        macro_bull_edge_relief_bps=5.0,
        macro_bull_amplitude_relief_bps=2.0,
        macro_weak_extra_edge_bps=10.0,
        macro_weak_extra_amplitude_bps=5.0,
        trailing_stop_bps=600.0,
        max_hold_minutes=1440.0,
    )


def defensive_bear_config() -> StrategyConfig:
    return StrategyConfig(
        history_minutes=360.0,
        min_samples=120,
        evaluate_seconds=300.0,
        min_cycle_minutes=20.0,
        max_cycle_minutes=240.0,
        entry_z=0.80,
        min_amplitude_bps=12.0,
        min_peak_to_median_power=2.50,
        max_spread_bps=20.0,
        estimated_fee_bps=10.0,
        min_edge_bps=20.0,
        max_trade_pct_equity=7.5,
        max_position_pct_equity=20.0,
        sell_position_pct=100.0,
        initial_cash=1000.0,
        workers=4,
        block_buy_in_trend_down=True,
        macro_filter_enabled=True,
        block_buy_in_macro_bear=True,
        macro_short_minutes=720.0,
        macro_long_minutes=2880.0,
        macro_bull_max_position_pct_equity=25.0,
        macro_bear_max_position_pct_equity=0.0,
        macro_weak_max_position_pct_equity=7.5,
        macro_bull_edge_relief_bps=0.0,
        macro_bull_amplitude_relief_bps=0.0,
        macro_weak_extra_edge_bps=15.0,
        macro_weak_extra_amplitude_bps=8.0,
        trailing_stop_bps=500.0,
        max_hold_minutes=720.0,
    )



def v4_bull_config() -> StrategyConfig:
    """Reproduce the v4-style bull-market behavior: no macro blocking, no forced exits.

    This preset is intentionally less defensive. Use it to compare against the v5/v6
    defensive presets in bull-market data.
    """
    return StrategyConfig(
        history_minutes=360.0,
        min_samples=120,
        evaluate_seconds=300.0,
        min_cycle_minutes=20.0,
        max_cycle_minutes=240.0,
        entry_z=0.70,
        min_amplitude_bps=8.0,
        min_peak_to_median_power=2.00,
        max_spread_bps=25.0,
        estimated_fee_bps=10.0,
        min_edge_bps=15.0,
        max_trade_pct_equity=10.0,
        max_position_pct_equity=30.0,
        sell_position_pct=100.0,
        initial_cash=1000.0,
        workers=4,
        block_buy_in_trend_down=False,
        macro_filter_enabled=False,
        block_buy_in_macro_bear=False,
        macro_short_minutes=720.0,
        macro_long_minutes=2880.0,
        macro_bull_max_position_pct_equity=30.0,
        macro_bear_max_position_pct_equity=30.0,
        macro_weak_max_position_pct_equity=30.0,
        macro_bull_edge_relief_bps=0.0,
        macro_bull_amplitude_relief_bps=0.0,
        macro_weak_extra_edge_bps=0.0,
        macro_weak_extra_amplitude_bps=0.0,
        trailing_stop_bps=0.0,
        max_hold_minutes=0.0,
    )


def adaptive_all_weather_config() -> StrategyConfig:
    """Adaptive preset: defensive in macro-bear, v4-like participation in macro-bull."""
    return StrategyConfig(
        history_minutes=360.0,
        min_samples=120,
        evaluate_seconds=300.0,
        min_cycle_minutes=20.0,
        max_cycle_minutes=240.0,
        entry_z=0.70,
        min_amplitude_bps=8.0,
        min_peak_to_median_power=2.00,
        max_spread_bps=25.0,
        estimated_fee_bps=10.0,
        min_edge_bps=15.0,
        max_trade_pct_equity=10.0,
        max_position_pct_equity=30.0,
        sell_position_pct=100.0,
        initial_cash=1000.0,
        workers=4,
        block_buy_in_trend_down=False,
        macro_filter_enabled=True,
        block_buy_in_macro_bear=True,
        macro_short_minutes=720.0,
        macro_long_minutes=2880.0,
        macro_bull_max_position_pct_equity=50.0,
        macro_bear_max_position_pct_equity=0.0,
        macro_weak_max_position_pct_equity=15.0,
        macro_bull_edge_relief_bps=7.5,
        macro_bull_amplitude_relief_bps=2.0,
        macro_weak_extra_edge_bps=10.0,
        macro_weak_extra_amplitude_bps=5.0,
        trailing_stop_bps=800.0,
        max_hold_minutes=2880.0,
    )

class RobinhoodQuoteClient:
    """Small quote/test client. No order placement."""

    BASE_URL = "https://trading.robinhood.com"

    def __init__(self, api_key: str, base64_private_key: str):
        self.api_key = api_key.strip()
        self.base64_private_key = base64_private_key.strip()

    def _headers(self, method: str, path: str, body: str = "") -> Dict[str, str]:
        try:
            import base64
            from nacl.signing import SigningKey
        except Exception as exc:
            raise RuntimeError("Install pynacl first: python -m pip install pynacl") from exc

        timestamp = str(int(time.time()))
        private_key_seed = base64.b64decode(self.base64_private_key)
        signing_key = SigningKey(private_key_seed)
        message = f"{self.api_key}{timestamp}{path}{method.upper()}{body}".encode("utf-8")
        signature = base64.b64encode(signing_key.sign(message).signature).decode("utf-8")
        return {
            "x-api-key": self.api_key,
            "x-signature": signature,
            "x-timestamp": timestamp,
            "Content-Type": "application/json",
        }

    def get_best_bid_ask(self, symbol: str) -> Dict[str, Any]:
        try:
            import requests
        except Exception as exc:
            raise RuntimeError("Install requests first: python -m pip install requests") from exc

        symbol = symbol.strip().upper()
        path = f"/api/v1/crypto/marketdata/best_bid_ask/?symbol={symbol}"
        url = self.BASE_URL + path
        resp = requests.get(url, headers=self._headers("GET", path), timeout=15)
        text = resp.text
        if resp.status_code >= 400:
            raise RuntimeError(f"Robinhood quote request failed: HTTP {resp.status_code}: {text[:800]}")
        data = resp.json()
        bid, ask = extract_bid_ask(data)
        return {"symbol": symbol, "bid": bid, "ask": ask, "raw": data}


def extract_bid_ask(data: Any) -> Tuple[float, float]:
    """Extract bid/ask from Robinhood quote payloads.

    The observed Robinhood Crypto response uses:
        bid_inclusive_of_sell_spread
        ask_inclusive_of_buy_spread

    This parser also keeps support for simpler bid/ask field names.
    """
    candidates: List[Dict[str, Any]] = []

    def walk(x: Any):
        if isinstance(x, dict):
            candidates.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data)

    bid_keys = [
        "bid",
        "bid_price",
        "best_bid",
        "best_bid_price",
        "bid_inclusive_of_sell_spread",
        "sell_price",
    ]
    ask_keys = [
        "ask",
        "ask_price",
        "best_ask",
        "best_ask_price",
        "ask_inclusive_of_buy_spread",
        "buy_price",
    ]

    for item in candidates:
        for bk in bid_keys:
            for ak in ask_keys:
                if bk in item and ak in item:
                    try:
                        bid = float(item[bk])
                        ask = float(item[ak])
                        if bid > 0 and ask > 0:
                            return bid, ask
                    except Exception:
                        pass

    # Fallback for diagnostics/paper mode: if Robinhood only returns a midpoint
    # price, use it as both bid and ask. This is less conservative than a true
    # spread, so the inclusive bid/ask fields above are preferred.
    for item in candidates:
        if "price" in item and item["price"] not in (None, ""):
            try:
                price = float(item["price"])
                if price > 0:
                    return price, price
            except Exception:
                pass

    raise ValueError(f"Could not find bid/ask fields in response: {str(data)[:800]}")
