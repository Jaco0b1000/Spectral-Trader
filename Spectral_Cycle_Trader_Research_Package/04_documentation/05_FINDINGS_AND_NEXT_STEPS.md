# Findings and Next Steps

## Findings

### 1. The Fourier/cycle engine works mechanically

Live paper logs showed the engine detecting cycle troughs and generating BUY decisions.

Example pattern:

```text
decision=BUY
reason=cycle trough turning upward
cycle=4.1m
amp=8.21bps
```

### 2. Robinhood short-cycle trading is blocked by spread

Robinhood showed spreads around 190 bps on BTC and DOGE. This overwhelms short-cycle amplitudes.

Example:

```text
DOGE amp: 8.21 bps
Robinhood spread: 190 bps
```

That is not tradable.

### 3. Coinbase public order books looked much better

Coinbase scanner results showed spreads near 1 bps on some assets, with cycle amplitudes above spread. This does not prove profitability, but it means the venue is more suitable for this strategy.

### 4. Bear-market defense improved

Macro filters reduced drawdowns during downturn tests but could also make the model too defensive in bull markets.

### 5. Adaptive behavior is needed

The strategy should behave differently in:

- macro bull,
- macro weak,
- macro bear.

## Recommended next steps

1. Build a Coinbase live-paper adapter.
2. Add maker/taker fee modeling.
3. Backtest using bid/ask or order-book spread assumptions.
4. Add parameter-sweep tools.
5. Add warm-start live mode using recent historical data.
6. Add richer near-miss diagnostics.
7. Only after substantial testing, consider real order placement with strict safeguards.

## Real trading safeguards needed

Before real trading, implement:

- exchange sandbox mode,
- max daily loss,
- max order size,
- max position size,
- API error handling,
- rate-limit handling,
- order reconciliation,
- balance reconciliation,
- kill switch,
- persistent logging,
- alerting,
- recovery after app restart,
- explicit user confirmation.
