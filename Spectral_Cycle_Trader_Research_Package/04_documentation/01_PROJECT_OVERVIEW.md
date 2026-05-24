# Project Overview

## Purpose

This project explores whether short-term crypto price movement can be decomposed into tradable cyclic components using Fourier-style analysis.

The practical question is:

> Can a bot detect a recurring cycle, buy near cycle troughs, sell near cycle peaks, and survive after spread, fees, and execution costs?

## What was built

The project includes a desktop application and several supporting tools.

The desktop app can:

- load historical crypto CSV files,
- run backtests,
- compare against buy-and-hold,
- produce completed-trade reports,
- analyze PnL by local regime, macro regime, and cycle bucket,
- use Robinhood Crypto quotes for live paper trading,
- reload live settings without clearing collected samples,
- display live paper dashboard metrics.

The tools can:

- download Binance historical data,
- scan Robinhood Crypto for volatility/spread ratios,
- scan Coinbase and Kraken public order books for cycle-amplitude/spread ratios.

## What was learned

The most important result was not the backtest result. It was the live venue-cost result.

Robinhood Crypto quotes showed large inclusive spreads, often around 180-200 bps. The live cycle amplitudes detected on BTC and DOGE were much smaller. That makes short-cycle trading on Robinhood unattractive.

Coinbase/Kraken-style order-book trading is more promising because top-of-book spreads can be far smaller.

## Current recommended direction

For Robinhood:

- use longer-horizon cycles,
- target moves measured in several percent,
- avoid short-cycle scalping.

For Coinbase/Kraken:

- continue testing short-cycle strategy,
- include maker/taker fees,
- use order-book spread instead of close-only backtests,
- build a proper paper-trading adapter before real orders.
