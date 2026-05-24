# Notes for Future Programmers and AI Assistants

## What this package is

This is a research prototype for a spectral/cycle-based crypto trading strategy.

It is not finished production software.

## What not to assume

Do not assume positive backtest results imply live profitability.

Do not assume close-only candle backtests are realistic.

Do not assume Robinhood's visible `price` field is enough. The economic spread is in the bid/ask fields:

```text
bid_inclusive_of_sell_spread
ask_inclusive_of_buy_spread
```

Do not enable real order placement without implementing safety controls.

## Most important lesson

The strategy signal and the execution venue must be evaluated together.

A mathematically valid cycle signal can still be worthless if spread/fees are larger than expected movement.

## Where to work next

If continuing this project, prioritize:

1. Coinbase/Kraken live paper adapter.
2. Consistent bid/ask historical backtesting.
3. Cross-venue scanner integration into desktop app.
4. Parameter sweeps with walk-forward validation.
5. Strategy reporting improvements.

## Code map

Main app:

```text
01_main_desktop_app/.../app.py
01_main_desktop_app/.../engine.py
```

Scanners:

```text
02_tools/tradability_scanners/cross_exchange_tradability_scanner.py
02_tools/tradability_scanners/robinhood_crypto_tradability.py
```

Data downloaders:

```text
02_tools/data_downloaders/
```

Outputs:

```text
05_outputs_go_here/
```

## Known limitations

- No real order placement.
- No Coinbase authenticated trading adapter yet.
- No Kraken authenticated trading adapter yet.
- No GPU acceleration.
- Robinhood live paper is quote-based and fake-order based.
- High-frequency tests can be computationally expensive.
- Some public REST scans may hit rate limits.
