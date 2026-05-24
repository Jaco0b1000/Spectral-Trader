import engine

quotes, diag = engine.load_csv_quotes('sample_btc_1m.csv', symbol='BTC-USD')
cfg = engine.v4_bull_config()
cfg.workers = 0
results, summary, reports = engine.Backtester(cfg).run(quotes)
print('OK')
print(f"Rows: {diag['usable_rows']}")
print(f"Source spacing: {diag['source_spacing_seconds']:.2f}s")
print(f"Decision rows: {summary['decision_rows']}")
print(f"Filled trades: {summary['filled_trades']}")
print(f"Strategy return: {summary['return_pct']:.2f}%")
print(f"Buy&hold return: {summary['buy_hold_return_pct']:.2f}%")
