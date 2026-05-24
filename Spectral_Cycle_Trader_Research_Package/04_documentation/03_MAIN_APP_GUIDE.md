# Main Desktop App Guide

The main app is in:

```text
01_main_desktop_app/
```

Depending on extraction, there may be a nested folder. Open the folder containing:

```text
app.py
engine.py
run_app.py
setup_once.py
requirements.txt
```

## Install and run

```powershell
python setup_once.py
python run_app.py
```

## Tabs

### Backtest

Use this tab to select a CSV and run historical backtests.

Required CSV formats include:

```text
timestamp,close
```

or:

```text
timestamp,bid,ask
```

The loader also supports some raw Binance kline files.

### Analysis

Loads reports produced by the latest backtest, including:

- closed trades,
- PnL by local regime,
- PnL by macro regime,
- PnL by cycle bucket,
- walk-forward output.

### Settings / API

Enter Robinhood API key and private key.

For live paper, create a Robinhood API key with read-only crypto permissions:

- read crypto accounts,
- read crypto holdings,
- read crypto orders,
- read crypto products,
- read crypto quotes.

Do not enable order placement for paper testing.

### Live Paper

Uses real Robinhood quotes and fake orders.

Features:

- Start Live Paper,
- Stop,
- Apply Settings While Running,
- Reset Paper Account,
- dashboard with cash, equity, position, PnL, fees, trades,
- writes fake fills to `live_paper_trades.csv`.

## Live Paper settings

For quick diagnostic testing:

```text
Poll seconds: 1-2
Evaluate seconds: 5
History minutes: 15-60
Min samples: 120-240
Min cycle min: 1-2
Max cycle min: 5-20
Max spread bps: diagnostic only, may need 250-300 on Robinhood
```

For real economic evaluation, do not loosen spread/edge settings artificially.

## Key interpretation

If you see:

```text
decision=BUY approval=edge too small
```

then the signal worked, but execution economics blocked the trade.

This is usually correct.
