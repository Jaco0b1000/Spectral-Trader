# Strategy Design

## Concept

The strategy assumes that recent price movement may contain cyclic components. It takes a rolling window of price data and estimates a dominant cycle.

The signal engine attempts to identify:

- dominant cycle period,
- cycle amplitude,
- cycle phase,
- whether price is near a trough turning upward,
- whether price is near a peak turning downward.

## Signal pipeline

1. Load quote history.
2. Convert bid/ask to midpoint, or use close price for historical CSVs.
3. Select a rolling lookback window.
4. Detrend the log-price series.
5. Estimate dominant cycle.
6. Estimate phase and amplitude.
7. Generate BUY, SELL, or HOLD.
8. Apply risk checks.
9. Simulate or record paper fill.

## Typical BUY logic

A BUY can happen when:

- a dominant cycle exists,
- the phase is near a trough,
- the cycle is turning upward,
- amplitude is large enough,
- spread and estimated cost are not too large,
- macro/local filters allow buying,
- max position limits allow another buy.

## Typical SELL logic

A SELL can happen when:

- cycle is near a peak turning downward,
- trailing stop is hit,
- max hold time is exceeded,
- defensive exit condition is triggered.

## Risk and execution filters

The risk layer can block trades for reasons like:

- no trade decision,
- spread too wide,
- edge too small,
- amplitude too small,
- buy blocked in TREND_DOWN,
- buy blocked in MACRO_BEAR,
- max position reached,
- no cash,
- no position to sell.

## Important equation

The key economic test is:

```text
cycle_amplitude_bps > spread_bps + fees_bps + required_edge_bps
```

On Robinhood, this often failed badly:

```text
amplitude ≈ 3-10 bps
spread ≈ 180-200 bps
```

On Coinbase, it sometimes looked plausible:

```text
amplitude ≈ 2-6 bps
spread ≈ 0.5-4 bps
```

That does not prove profitability, but it makes further testing rational.
