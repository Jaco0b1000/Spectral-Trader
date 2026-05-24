from __future__ import annotations

import csv
import json
import os
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import pandas as pd

import engine

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "local_config.json"
RESULTS_PATH = APP_DIR / "backtest_results.csv"
CLOSED_TRADES_PATH = APP_DIR / "closed_trades.csv"
REGIME_REPORT_PATH = APP_DIR / "pnl_by_regime.csv"
CYCLE_REPORT_PATH = APP_DIR / "pnl_by_cycle_bucket.csv"
MACRO_REPORT_PATH = APP_DIR / "pnl_by_macro_regime.csv"
BENCHMARK_REPORT_PATH = APP_DIR / "benchmark_summary.csv"
WALK_FORWARD_PATH = APP_DIR / "walk_forward_report.csv"
LIVE_PAPER_TRADES_PATH = APP_DIR / "live_paper_trades.csv"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Spectral Cycle Trader - v6.4 Live Paper Dashboard")
        self.geometry("1240x860")
        self.minsize(1060, 720)
        self.live_stop = threading.Event()
        self.live_thread = None
        self.live_cfg_lock = threading.Lock()
        self.live_cfg = None
        self.live_poll_seconds = 10.0
        self.paper_reset_requested = threading.Event()
        self.paper_starting_cash = 0.0
        self.config_data: Dict[str, Any] = self.load_local_config()
        self.create_widgets()
        self.apply_safer_paper_preset()
        self.load_saved_api_fields()

    def load_local_config(self) -> Dict[str, Any]:
        if CONFIG_PATH.exists():
            try:
                return json.loads(CONFIG_PATH.read_text())
            except Exception:
                return {}
        return {}

    def save_local_config(self):
        data = {
            "api_key": self.api_key_var.get().strip(),
            "private_key": self.private_key_text.get("1.0", "end").strip(),
        }
        CONFIG_PATH.write_text(json.dumps(data, indent=2))
        self.log("Saved local_config.json. Private key is stored locally in plaintext; keep this folder private.")

    def load_saved_api_fields(self):
        self.api_key_var.set(self.config_data.get("api_key", ""))
        self.private_key_text.delete("1.0", "end")
        self.private_key_text.insert("1.0", self.config_data.get("private_key", ""))

    def create_widgets(self):
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=8, pady=8)

        self.backtest_tab = ttk.Frame(notebook)
        self.analysis_tab = ttk.Frame(notebook)
        self.api_tab = ttk.Frame(notebook)
        self.paper_tab = ttk.Frame(notebook)
        self.about_tab = ttk.Frame(notebook)

        notebook.add(self.backtest_tab, text="Backtest")
        notebook.add(self.analysis_tab, text="Analysis")
        notebook.add(self.api_tab, text="Settings / API")
        notebook.add(self.paper_tab, text="Live Paper")
        notebook.add(self.about_tab, text="Notes")

        self.build_backtest_tab()
        self.build_analysis_tab()
        self.build_api_tab()
        self.build_paper_tab()
        self.build_about_tab()

    def build_backtest_tab(self):
        top = ttk.Frame(self.backtest_tab)
        top.pack(fill="x", padx=8, pady=8)

        self.csv_path_var = tk.StringVar(value=str(APP_DIR / "sample_btc_1m.csv"))
        ttk.Label(top, text="CSV file").grid(row=0, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.csv_path_var, width=95).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(top, text="Browse", command=self.browse_csv).grid(row=0, column=2, padx=4)
        ttk.Button(top, text="Run Backtest", command=self.run_backtest_threaded).grid(row=0, column=3, padx=4)
        ttk.Button(top, text="Run Walk-Forward", command=self.run_walk_forward_threaded).grid(row=0, column=4, padx=4)
        ttk.Button(top, text="Open Results Folder", command=self.open_results_folder).grid(row=0, column=5, padx=4)
        top.columnconfigure(1, weight=1)

        params = ttk.LabelFrame(self.backtest_tab, text="Model, risk, and performance settings")
        params.pack(fill="x", padx=8, pady=4)

        self.vars = {
            "symbol": tk.StringVar(value="BTC-USD"),
            "initial_cash": tk.StringVar(),
            "max_trade_pct_equity": tk.StringVar(),
            "max_position_pct_equity": tk.StringVar(),
            "sell_position_pct": tk.StringVar(),
            "history_minutes": tk.StringVar(),
            "min_samples": tk.StringVar(),
            "evaluate_seconds": tk.StringVar(),
            "min_cycle_minutes": tk.StringVar(),
            "max_cycle_minutes": tk.StringVar(),
            "entry_z": tk.StringVar(),
            "min_amplitude_bps": tk.StringVar(),
            "min_peak_to_median_power": tk.StringVar(),
            "max_spread_bps": tk.StringVar(),
            "estimated_fee_bps": tk.StringVar(),
            "min_edge_bps": tk.StringVar(),
            "workers": tk.StringVar(),
            "macro_short_minutes": tk.StringVar(),
            "macro_long_minutes": tk.StringVar(),
            "macro_bull_max_position_pct_equity": tk.StringVar(),
            "macro_bear_max_position_pct_equity": tk.StringVar(),
            "macro_weak_max_position_pct_equity": tk.StringVar(),
            "macro_bull_edge_relief_bps": tk.StringVar(),
            "macro_bull_amplitude_relief_bps": tk.StringVar(),
            "macro_weak_extra_edge_bps": tk.StringVar(),
            "macro_weak_extra_amplitude_bps": tk.StringVar(),
            "trailing_stop_bps": tk.StringVar(),
            "max_hold_minutes": tk.StringVar(),
        }
        self.block_buy_down_var = tk.BooleanVar(value=False)
        self.macro_filter_enabled_var = tk.BooleanVar(value=True)
        self.block_buy_macro_bear_var = tk.BooleanVar(value=True)

        labels = [
            ("symbol", "Symbol"),
            ("initial_cash", "Initial cash"),
            ("max_trade_pct_equity", "Max trade % equity"),
            ("max_position_pct_equity", "Max position % equity"),
            ("sell_position_pct", "Sell % position"),
            ("workers", "CPU workers"),
            ("history_minutes", "History minutes"),
            ("min_samples", "Min samples"),
            ("evaluate_seconds", "Evaluate seconds"),
            ("min_cycle_minutes", "Min cycle min"),
            ("max_cycle_minutes", "Max cycle min"),
            ("entry_z", "Entry phase Z"),
            ("min_amplitude_bps", "Min amplitude bps"),
            ("min_peak_to_median_power", "Peak/median power"),
            ("max_spread_bps", "Max spread bps"),
            ("estimated_fee_bps", "Est. fee bps"),
            ("min_edge_bps", "Min edge bps"),
            ("macro_short_minutes", "Macro short min"),
            ("macro_long_minutes", "Macro long min"),
            ("macro_bull_max_position_pct_equity", "Macro bull max pos %"),
            ("macro_bear_max_position_pct_equity", "Macro bear max pos %"),
            ("macro_weak_max_position_pct_equity", "Macro weak max pos %"),
            ("macro_bull_edge_relief_bps", "Bull edge relief bps"),
            ("macro_bull_amplitude_relief_bps", "Bull amp relief bps"),
            ("macro_weak_extra_edge_bps", "Weak extra edge bps"),
            ("macro_weak_extra_amplitude_bps", "Weak extra amp bps"),
            ("trailing_stop_bps", "Trailing stop bps"),
            ("max_hold_minutes", "Max hold minutes"),
        ]
        for idx, (key, label) in enumerate(labels):
            r = idx // 4
            c = (idx % 4) * 2
            ttk.Label(params, text=label).grid(row=r, column=c, padx=4, pady=4, sticky="w")
            ttk.Entry(params, textvariable=self.vars[key], width=16).grid(row=r, column=c+1, padx=4, pady=4, sticky="w")

        ttk.Checkbutton(
            params,
            text="Block BUY in TREND_DOWN",
            variable=self.block_buy_down_var,
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=4, pady=4)
        ttk.Checkbutton(
            params,
            text="Enable macro trend filter",
            variable=self.macro_filter_enabled_var,
        ).grid(row=7, column=2, columnspan=2, sticky="w", padx=4, pady=4)
        ttk.Checkbutton(
            params,
            text="Block BUY in MACRO_BEAR",
            variable=self.block_buy_macro_bear_var,
        ).grid(row=7, column=4, columnspan=3, sticky="w", padx=4, pady=4)

        preset_frame = ttk.Frame(self.backtest_tab)
        preset_frame.pack(fill="x", padx=8, pady=4)
        ttk.Button(preset_frame, text="Exploratory Test Preset", command=self.apply_exploratory_preset).pack(side="left", padx=4)
        ttk.Button(preset_frame, text="Safer Paper Preset", command=self.apply_safer_paper_preset).pack(side="left", padx=4)
        ttk.Button(preset_frame, text="Defensive Bear Preset", command=self.apply_defensive_bear_preset).pack(side="left", padx=4)
        ttk.Button(preset_frame, text="V4 Bull Preset", command=self.apply_v4_bull_preset).pack(side="left", padx=4)
        ttk.Button(preset_frame, text="Adaptive All-Weather Preset", command=self.apply_adaptive_all_weather_preset).pack(side="left", padx=4)
        ttk.Button(preset_frame, text="Performance Preset", command=self.apply_performance_preset).pack(side="left", padx=4)
        ttk.Label(
            preset_frame,
            text="Sizing is percentage-based: max trade and max position update with account equity.",
        ).pack(side="left", padx=12)

        summary_frame = ttk.LabelFrame(self.backtest_tab, text="Summary")
        summary_frame.pack(fill="x", padx=8, pady=6)
        self.summary_text = tk.Text(summary_frame, height=16, wrap="word")
        self.summary_text.pack(fill="x", padx=4, pady=4)

        table_frame = ttk.LabelFrame(self.backtest_tab, text="Recent decisions / fills")
        table_frame.pack(fill="both", expand=True, padx=8, pady=6)
        columns = (
            "timestamp", "decision", "approved", "fill_side", "equity", "position_usd",
            "max_trade", "max_position", "realized_pnl", "regime", "macro", "cycle_minutes", "amplitude_bps", "reason",
        )
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", height=12)
        for col in columns:
            self.tree.heading(col, text=col)
            width = 110
            if col == "timestamp":
                width = 210
            elif col == "reason":
                width = 300
            self.tree.column(col, width=width, anchor="w")
        self.tree.pack(fill="both", expand=True, side="left")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)

    def build_analysis_tab(self):
        frame = ttk.Frame(self.analysis_tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)

        button_row = ttk.Frame(frame)
        button_row.pack(fill="x", pady=(0, 6))
        ttk.Button(button_row, text="Load Latest Reports", command=self.load_latest_reports).pack(side="left", padx=4)
        ttk.Button(button_row, text="Open Results Folder", command=self.open_results_folder).pack(side="left", padx=4)
        ttk.Label(button_row, text="Reports are written after each backtest.").pack(side="left", padx=12)

        self.analysis_notebook = ttk.Notebook(frame)
        self.analysis_notebook.pack(fill="both", expand=True)
        self.closed_tab = ttk.Frame(self.analysis_notebook)
        self.regime_tab = ttk.Frame(self.analysis_notebook)
        self.cycle_tab = ttk.Frame(self.analysis_notebook)
        self.macro_tab = ttk.Frame(self.analysis_notebook)
        self.walk_tab = ttk.Frame(self.analysis_notebook)
        self.analysis_notebook.add(self.closed_tab, text="Closed Trades")
        self.analysis_notebook.add(self.regime_tab, text="PnL by Local Regime")
        self.analysis_notebook.add(self.macro_tab, text="PnL by Macro Regime")
        self.analysis_notebook.add(self.cycle_tab, text="PnL by Cycle")
        self.analysis_notebook.add(self.walk_tab, text="Walk-Forward")

        self.closed_tree = self.make_report_tree(self.closed_tab)
        self.regime_tree = self.make_report_tree(self.regime_tab)
        self.macro_tree = self.make_report_tree(self.macro_tab)
        self.cycle_tree = self.make_report_tree(self.cycle_tab)
        self.walk_tree = self.make_report_tree(self.walk_tab)

    def make_report_tree(self, parent):
        tree = ttk.Treeview(parent, show="headings")
        tree.pack(fill="both", expand=True, side="left")
        scroll_y = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        scroll_y.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scroll_y.set)
        return tree

    def populate_tree_from_df(self, tree: ttk.Treeview, df: pd.DataFrame, max_rows: int = 500):
        for item in tree.get_children():
            tree.delete(item)
        if df is None or df.empty:
            tree["columns"] = ("message",)
            tree.heading("message", text="message")
            tree.column("message", width=500, anchor="w")
            tree.insert("", "end", values=("No rows",))
            return
        view = df.tail(max_rows).copy()
        cols = list(view.columns)
        tree["columns"] = cols
        for col in cols:
            tree.heading(col, text=col)
            width = 140
            if "timestamp" in col or col in ("start_utc", "end_utc"):
                width = 210
            tree.column(col, width=width, anchor="w")
        for _, row in view.iterrows():
            vals = []
            for col in cols:
                val = row[col]
                if isinstance(val, float):
                    vals.append(f"{val:.4f}")
                else:
                    vals.append(str(val))
            tree.insert("", "end", values=vals)

    def build_api_tab(self):
        frame = ttk.Frame(self.api_tab)
        frame.pack(fill="both", expand=True, padx=12, pady=12)

        self.api_key_var = tk.StringVar()
        self.test_symbol_var = tk.StringVar(value="BTC-USD")

        ttk.Label(frame, text="Robinhood API key").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.api_key_var, width=90).grid(row=0, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="Base64 private key").grid(row=1, column=0, sticky="nw", pady=4)
        self.private_key_text = tk.Text(frame, height=5, width=90)
        self.private_key_text.grid(row=1, column=1, sticky="ew", pady=4)

        btns = ttk.Frame(frame)
        btns.grid(row=2, column=1, sticky="w", pady=8)
        ttk.Button(btns, text="Generate Keypair", command=self.generate_keypair).pack(side="left", padx=4)
        ttk.Button(btns, text="Save Locally", command=self.save_local_config).pack(side="left", padx=4)
        ttk.Button(btns, text="Test Quote", command=self.test_quote_threaded).pack(side="left", padx=4)
        ttk.Entry(btns, textvariable=self.test_symbol_var, width=12).pack(side="left", padx=4)

        ttk.Label(frame, text="API output / diagnostics").grid(row=3, column=0, sticky="nw", pady=4)
        self.api_output = tk.Text(frame, height=24, wrap="word")
        self.api_output.grid(row=3, column=1, sticky="nsew", pady=4)

        note = (
            "Keep trading permissions disabled while testing. This app uses Robinhood only for quote diagnostics "
            "and live-paper mode. Real order placement is intentionally not implemented."
        )
        ttk.Label(frame, text=note, wraplength=900).grid(row=4, column=1, sticky="w", pady=8)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)

    def build_paper_tab(self):
        frame = ttk.Frame(self.paper_tab)
        frame.pack(fill="both", expand=True, padx=12, pady=12)
        self.paper_symbol_var = tk.StringVar(value="BTC-USD")
        self.paper_poll_var = tk.StringVar(value="10")

        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        ttk.Label(controls, text="Symbol").pack(side="left")
        ttk.Entry(controls, textvariable=self.paper_symbol_var, width=12).pack(side="left", padx=4)
        ttk.Label(controls, text="Poll seconds").pack(side="left", padx=(16, 0))
        ttk.Entry(controls, textvariable=self.paper_poll_var, width=8).pack(side="left", padx=4)
        ttk.Button(controls, text="Start Live Paper", command=self.start_live_paper).pack(side="left", padx=8)
        ttk.Button(controls, text="Stop", command=self.stop_live_paper).pack(side="left", padx=4)
        ttk.Button(controls, text="Apply Settings While Running", command=self.reload_live_settings).pack(side="left", padx=8)
        ttk.Button(controls, text="Reset Paper Account", command=self.reset_live_paper_account).pack(side="left", padx=8)

        dash = ttk.LabelFrame(frame, text="Live Paper Dashboard")
        dash.pack(fill="x", pady=(10, 6))

        self.paper_status_vars = {
            "status": tk.StringVar(value="stopped"),
            "cash": tk.StringVar(value="$0.00"),
            "position_qty": tk.StringVar(value="0.00000000"),
            "position_usd": tk.StringVar(value="$0.00"),
            "avg_cost": tk.StringVar(value="$0.00"),
            "latest_mid": tk.StringVar(value="$0.00"),
            "equity": tk.StringVar(value="$0.00"),
            "realized_pnl": tk.StringVar(value="$0.00"),
            "unrealized_pnl": tk.StringVar(value="$0.00"),
            "total_pnl": tk.StringVar(value="$0.00"),
            "total_return": tk.StringVar(value="0.00%"),
            "fees": tk.StringVar(value="$0.00"),
            "trades": tk.StringVar(value="0"),
            "last_signal": tk.StringVar(value=""),
            "last_fill": tk.StringVar(value=""),
            "window": tk.StringVar(value="0.0m"),
        }

        dashboard_items = [
            ("Status", "status"),
            ("Cash", "cash"),
            ("Position qty", "position_qty"),
            ("Position USD", "position_usd"),
            ("Avg cost", "avg_cost"),
            ("Latest mid", "latest_mid"),
            ("Equity", "equity"),
            ("Realized PnL", "realized_pnl"),
            ("Unrealized PnL", "unrealized_pnl"),
            ("Total PnL", "total_pnl"),
            ("Total return", "total_return"),
            ("Fees", "fees"),
            ("Trades", "trades"),
            ("Window", "window"),
            ("Last signal", "last_signal"),
            ("Last fill", "last_fill"),
        ]

        for idx, (label, key) in enumerate(dashboard_items):
            r = idx // 4
            c = (idx % 4) * 2
            ttk.Label(dash, text=label).grid(row=r, column=c, sticky="w", padx=6, pady=3)
            ttk.Label(dash, textvariable=self.paper_status_vars[key], width=28).grid(row=r, column=c+1, sticky="w", padx=6, pady=3)

        self.paper_output = tk.Text(frame, height=26, wrap="word")
        self.paper_output.pack(fill="both", expand=True, pady=10)
        self.paper_log("Live paper uses Robinhood quotes and fake orders. It does not place real orders.")
        self.paper_log(f"Paper trades will be written to: {LIVE_PAPER_TRADES_PATH}")

    def build_about_tab(self):
        txt = tk.Text(self.about_tab, wrap="word")
        txt.pack(fill="both", expand=True, padx=12, pady=12)
        txt.insert("1.0", (
            "v6 notes:\n\n"
            "1. Macro trend gate: the higher-level trend filter decides whether BUY trades are allowed before the cycle model can act.\n"
            "2. Macro bearish conditions can block new BUY trades and reduce effective max position size.\n"
            "3. Macro weak conditions can require extra edge/amplitude and reduce position size.\n"
            "4. SELL signals can close 100% of the position, and forced exits can override the normal cycle signal.\n"
            "5. Trailing stop and max-hold exits are included for defensive behavior during downturns. Set either to 0 to disable it.\n"
            "6. Backtests now write pnl_by_macro_regime.csv in addition to completed trades, local-regime, cycle, benchmark, and walk-forward reports.\n"
            "7. Max trade and max position are percentages of current equity, so dollar sizes grow or shrink with the account.\n"
            "8. CPU workers use your processor for signal generation. For a Ryzen 5 3600X, try workers=4 first, then workers=6.\n"
            "9. GPU acceleration is not included. v6 adds CPU-worker support, bull-market participation presets, and separate 5-second aggTrade data tooling. For 5-second bars, use short windows first; multi-year 5-second tests are very large.\n"
            "10. Real order placement is intentionally not included. Keep this in paper/diagnostic mode.\n"
            "11. Live Paper settings can be changed without resetting samples: edit settings, then click Apply Settings While Running.\n"            "12. Live Paper now includes a dashboard and writes fake fills to live_paper_trades.csv.\n"
        ))
        txt.config(state="disabled")

    def browse_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if path:
            self.csv_path_var.set(path)

    def open_results_folder(self):
        try:
            os.startfile(str(APP_DIR))
        except Exception as exc:
            messagebox.showerror("Open folder failed", str(exc))

    def apply_config_to_vars(self, cfg: engine.StrategyConfig):
        for key, var in self.vars.items():
            if key == "symbol":
                continue
            if hasattr(cfg, key):
                var.set(str(getattr(cfg, key)))
        self.block_buy_down_var.set(bool(getattr(cfg, "block_buy_in_trend_down", False)))
        self.macro_filter_enabled_var.set(bool(getattr(cfg, "macro_filter_enabled", True)))
        self.block_buy_macro_bear_var.set(bool(getattr(cfg, "block_buy_in_macro_bear", True)))
        if not self.vars["symbol"].get():
            self.vars["symbol"].set("BTC-USD")

    def apply_exploratory_preset(self):
        self.apply_config_to_vars(engine.exploratory_config())
        self.vars["symbol"].set("BTC-USD")

    def apply_safer_paper_preset(self):
        self.apply_config_to_vars(engine.safer_paper_config())
        self.vars["symbol"].set("BTC-USD")

    def apply_defensive_bear_preset(self):
        self.apply_config_to_vars(engine.defensive_bear_config())
        self.vars["symbol"].set("BTC-USD")

    def apply_v4_bull_preset(self):
        self.apply_config_to_vars(engine.v4_bull_config())
        self.vars["symbol"].set("BTC-USD")

    def apply_adaptive_all_weather_preset(self):
        self.apply_config_to_vars(engine.adaptive_all_weather_config())
        self.vars["symbol"].set("BTC-USD")

    def apply_performance_preset(self):
        cfg = engine.adaptive_all_weather_config()
        cfg.workers = 4
        self.apply_config_to_vars(cfg)
        self.vars["symbol"].set("BTC-USD")

    def read_strategy_config(self) -> engine.StrategyConfig:
        def f(key): return float(self.vars[key].get())
        def i(key): return int(float(self.vars[key].get()))
        return engine.StrategyConfig(
            initial_cash=f("initial_cash"),
            max_trade_pct_equity=f("max_trade_pct_equity"),
            max_position_pct_equity=f("max_position_pct_equity"),
            sell_position_pct=f("sell_position_pct"),
            history_minutes=f("history_minutes"),
            min_samples=i("min_samples"),
            evaluate_seconds=f("evaluate_seconds"),
            min_cycle_minutes=f("min_cycle_minutes"),
            max_cycle_minutes=f("max_cycle_minutes"),
            entry_z=f("entry_z"),
            min_amplitude_bps=f("min_amplitude_bps"),
            min_peak_to_median_power=f("min_peak_to_median_power"),
            max_spread_bps=f("max_spread_bps"),
            estimated_fee_bps=f("estimated_fee_bps"),
            min_edge_bps=f("min_edge_bps"),
            workers=i("workers"),
            block_buy_in_trend_down=bool(self.block_buy_down_var.get()),
            macro_filter_enabled=bool(self.macro_filter_enabled_var.get()),
            block_buy_in_macro_bear=bool(self.block_buy_macro_bear_var.get()),
            macro_short_minutes=f("macro_short_minutes"),
            macro_long_minutes=f("macro_long_minutes"),
            macro_bull_max_position_pct_equity=f("macro_bull_max_position_pct_equity"),
            macro_bear_max_position_pct_equity=f("macro_bear_max_position_pct_equity"),
            macro_weak_max_position_pct_equity=f("macro_weak_max_position_pct_equity"),
            macro_bull_edge_relief_bps=f("macro_bull_edge_relief_bps"),
            macro_bull_amplitude_relief_bps=f("macro_bull_amplitude_relief_bps"),
            macro_weak_extra_edge_bps=f("macro_weak_extra_edge_bps"),
            macro_weak_extra_amplitude_bps=f("macro_weak_extra_amplitude_bps"),
            trailing_stop_bps=f("trailing_stop_bps"),
            max_hold_minutes=f("max_hold_minutes"),
        )

    def run_backtest_threaded(self):
        threading.Thread(target=self.run_backtest, daemon=True).start()

    def run_backtest(self):
        try:
            self.set_summary("Running backtest...\n")
            cfg = self.read_strategy_config()
            symbol = self.vars["symbol"].get().strip() or "BTC-USD"
            quotes, diag = engine.load_csv_quotes(self.csv_path_var.get(), symbol=symbol)
            bt = engine.Backtester(cfg)
            results, summary, reports = bt.run(quotes)
            self.save_reports(results, reports)
            self.after(0, lambda: self.show_backtest_results(diag, summary, results, reports))
        except Exception:
            err = traceback.format_exc()
            self.after(0, lambda: self.set_summary(err))

    def save_reports(self, results: pd.DataFrame, reports: Dict[str, pd.DataFrame]):
        results.to_csv(RESULTS_PATH, index=False)
        reports.get("closed_trades", pd.DataFrame()).to_csv(CLOSED_TRADES_PATH, index=False)
        reports.get("pnl_by_regime", pd.DataFrame()).to_csv(REGIME_REPORT_PATH, index=False)
        reports.get("pnl_by_cycle_bucket", pd.DataFrame()).to_csv(CYCLE_REPORT_PATH, index=False)
        reports.get("pnl_by_macro_regime", pd.DataFrame()).to_csv(MACRO_REPORT_PATH, index=False)
        reports.get("benchmark_summary", pd.DataFrame()).to_csv(BENCHMARK_REPORT_PATH, index=False)

    def show_backtest_results(self, diag: Dict[str, Any], summary: Dict[str, Any], results: pd.DataFrame, reports: Dict[str, pd.DataFrame]):
        lines = []
        lines.append(f"Input rows: {diag['input_rows']}   Usable rows: {diag['usable_rows']}   Source spacing: {diag['source_spacing_seconds']:.2f}s")
        lines.append(f"Date range: {diag['start_utc']} to {diag['end_utc']}   Duration: {diag['duration_minutes']:.1f} minutes")
        lines.append(f"Decision rows: {summary.get('decision_rows', 0)}   Filled trades: {summary.get('filled_trades', 0)}   Approved decisions: {summary.get('approved_decisions', 0)}")
        lines.append(f"Decisions: BUY {summary.get('buy_decisions', 0)}, SELL {summary.get('sell_decisions', 0)}, HOLD {summary.get('hold_decisions', 0)}")
        lines.append(f"Strategy: start ${summary.get('start_equity', 0):.2f}   end ${summary.get('end_equity', 0):.2f}   PnL ${summary.get('pnl', 0):.2f}   return {summary.get('return_pct', 0):.2f}%   annualized {summary.get('annualized_return_pct', 0):.2f}%")
        lines.append(f"Strategy max drawdown: ${summary.get('max_drawdown', 0):.2f} ({summary.get('max_drawdown_pct_start', 0):.2f}% of start)   Time in market: {summary.get('time_in_market_pct', 0):.2f}%   Fees: ${summary.get('total_fees', 0):.2f}")
        lines.append(f"Buy & hold: final ${summary.get('buy_hold_final_equity', 0):.2f}   return {summary.get('buy_hold_return_pct', 0):.2f}%   max DD ${summary.get('buy_hold_max_drawdown', 0):.2f} ({summary.get('buy_hold_max_drawdown_pct', 0):.2f}%)")
        lines.append(f"Strategy minus buy&hold return: {summary.get('strategy_minus_buy_hold_return_pct', 0):.2f} percentage points")
        lines.append(
            f"Sizing: max trade {summary['config'].get('max_trade_pct_equity', 0)}% equity, "
            f"max position {summary['config'].get('max_position_pct_equity', 0)}% equity, "
            f"sell {summary['config'].get('sell_position_pct', 100)}% of position on SELL, "
            f"workers {summary['config'].get('workers', 0)}"
        )
        lines.append(
            f"Defense: macro filter={summary['config'].get('macro_filter_enabled', False)}, "
            f"block MACRO_BEAR buys={summary['config'].get('block_buy_in_macro_bear', False)}, "
            f"block TREND_DOWN buys={summary['config'].get('block_buy_in_trend_down', False)}, "
            f"bull cap={summary['config'].get('macro_bull_max_position_pct_equity', 0)}%, "
            f"trail stop={summary['config'].get('trailing_stop_bps', 0)}bps, "
            f"max hold={summary['config'].get('max_hold_minutes', 0)}m, "
            f"forced exits={summary.get('forced_exits', 0)}"
        )
        lines.append(f"Top decision reasons: {summary.get('top_decision_reasons', {})}")
        lines.append(f"Top approval reasons: {summary.get('top_approval_reasons', {})}")
        lines.append(f"Local regimes: {summary.get('regimes', {})}")
        lines.append(f"Macro regimes: {summary.get('macro_regimes', {})}")
        lines.append(f"Saved: {RESULTS_PATH.name}, {CLOSED_TRADES_PATH.name}, {REGIME_REPORT_PATH.name}, {MACRO_REPORT_PATH.name}, {CYCLE_REPORT_PATH.name}, {BENCHMARK_REPORT_PATH.name}")
        self.set_summary("\n".join(lines))

        self.populate_decision_tree(results)
        self.populate_tree_from_df(self.closed_tree, reports.get("closed_trades", pd.DataFrame()))
        self.populate_tree_from_df(self.regime_tree, reports.get("pnl_by_regime", pd.DataFrame()))
        self.populate_tree_from_df(self.macro_tree, reports.get("pnl_by_macro_regime", pd.DataFrame()))
        self.populate_tree_from_df(self.cycle_tree, reports.get("pnl_by_cycle_bucket", pd.DataFrame()))

    def populate_decision_tree(self, results: pd.DataFrame):
        for item in self.tree.get_children():
            self.tree.delete(item)
        view = results.tail(300).copy()
        fills = results[results["fill_side"] != ""].tail(100)
        if not fills.empty:
            view = pd.concat([view, fills]).drop_duplicates("ts").sort_values("ts").tail(300)
        for _, r in view.iterrows():
            reason = r["decision_reason"] if r["decision"] == "HOLD" else r["approval_reason"]
            self.tree.insert("", "end", values=(
                r["timestamp"], r["decision"], str(bool(r["approved"])), r["fill_side"],
                f"{float(r['equity']):.2f}", f"{float(r['position_usd']):.2f}",
                f"{float(r['max_trade_usd_effective']):.2f}", f"{float(r['max_position_usd_effective']):.2f}",
                f"{float(r['fill_realized_pnl']):.4f}", str(r.get("regime", "")), str(r.get("macro_regime", "")),
                f"{float(r['cycle_minutes']):.1f}", f"{float(r['amplitude_bps']):.2f}", reason,
            ))

    def run_walk_forward_threaded(self):
        threading.Thread(target=self.run_walk_forward, daemon=True).start()

    def run_walk_forward(self):
        try:
            self.set_summary("Running two-segment walk-forward test...\n")
            cfg = self.read_strategy_config()
            symbol = self.vars["symbol"].get().strip() or "BTC-USD"
            quotes, diag = engine.load_csv_quotes(self.csv_path_var.get(), symbol=symbol)
            wf = engine.run_walk_forward(quotes, cfg, segments=2)
            wf.to_csv(WALK_FORWARD_PATH, index=False)
            self.after(0, lambda: self.show_walk_forward_results(diag, wf))
        except Exception:
            err = traceback.format_exc()
            self.after(0, lambda: self.set_summary(err))

    def show_walk_forward_results(self, diag: Dict[str, Any], wf: pd.DataFrame):
        lines = []
        lines.append(f"Walk-forward split for: {diag['start_utc']} to {diag['end_utc']}")
        if wf.empty:
            lines.append("No walk-forward rows produced.")
        else:
            for _, r in wf.iterrows():
                lines.append(
                    f"Segment {int(r['segment'])}: {r['start_utc']} to {r['end_utc']} | "
                    f"strategy {float(r['strategy_return_pct']):.2f}% | buy&hold {float(r['buy_hold_return_pct']):.2f}% | "
                    f"max DD {float(r['strategy_max_drawdown_pct_start']):.2f}% | trades {int(r['filled_trades'])} | "
                    f"time in market {float(r['time_in_market_pct']):.2f}%"
                )
            lines.append(f"Saved to: {WALK_FORWARD_PATH}")
        self.set_summary("\n".join(lines))
        self.populate_tree_from_df(self.walk_tree, wf)

    def load_latest_reports(self):
        try:
            self.populate_tree_from_df(self.closed_tree, pd.read_csv(CLOSED_TRADES_PATH) if CLOSED_TRADES_PATH.exists() else pd.DataFrame())
            self.populate_tree_from_df(self.regime_tree, pd.read_csv(REGIME_REPORT_PATH) if REGIME_REPORT_PATH.exists() else pd.DataFrame())
            self.populate_tree_from_df(self.macro_tree, pd.read_csv(MACRO_REPORT_PATH) if MACRO_REPORT_PATH.exists() else pd.DataFrame())
            self.populate_tree_from_df(self.cycle_tree, pd.read_csv(CYCLE_REPORT_PATH) if CYCLE_REPORT_PATH.exists() else pd.DataFrame())
            self.populate_tree_from_df(self.walk_tree, pd.read_csv(WALK_FORWARD_PATH) if WALK_FORWARD_PATH.exists() else pd.DataFrame())
        except Exception as exc:
            messagebox.showerror("Load reports failed", str(exc))

    def set_summary(self, text: str):
        self.summary_text.delete("1.0", "end")
        self.summary_text.insert("1.0", text)

    def log(self, text: str):
        self.api_output.insert("end", text + "\n")
        self.api_output.see("end")

    def paper_log(self, text: str):
        self.paper_output.insert("end", text + "\n")
        self.paper_output.see("end")

    def generate_keypair(self):
        try:
            import base64
            from nacl.signing import SigningKey
            sk = SigningKey.generate()
            private_b64 = base64.b64encode(bytes(sk)).decode("utf-8")
            public_b64 = base64.b64encode(bytes(sk.verify_key)).decode("utf-8")
            self.private_key_text.delete("1.0", "end")
            self.private_key_text.insert("1.0", private_b64)
            self.log("Generated keypair. Paste this PUBLIC key into Robinhood when creating the API key:")
            self.log(public_b64)
            self.log("Private key was placed in the private-key box. Do not share it.")
        except Exception:
            self.log(traceback.format_exc())

    def make_rh_client(self):
        return engine.RobinhoodQuoteClient(
            api_key=self.api_key_var.get().strip(),
            base64_private_key=self.private_key_text.get("1.0", "end").strip(),
        )

    def test_quote_threaded(self):
        threading.Thread(target=self.test_quote, daemon=True).start()

    def test_quote(self):
        try:
            self.log("Testing quote...")
            q = self.make_rh_client().get_best_bid_ask(self.test_symbol_var.get().strip() or "BTC-USD")
            self.log(f"Quote OK: {q['symbol']} bid={q['bid']} ask={q['ask']}")
            self.log(json.dumps(q["raw"], indent=2)[:3000])
        except Exception:
            self.log(traceback.format_exc())

    def reload_live_settings(self):
        """Apply current strategy settings to Live Paper without clearing quote history."""
        try:
            cfg = self.read_strategy_config()
            try:
                poll = max(1.0, float(self.paper_poll_var.get()))
            except Exception:
                poll = 10.0
            with self.live_cfg_lock:
                self.live_cfg = cfg
                self.live_poll_seconds = poll
            self.paper_log(
                "Applied live settings without clearing samples: "
                f"poll={poll:.1f}s history={cfg.history_minutes:g}m "
                f"min_samples={cfg.min_samples} cycle={cfg.min_cycle_minutes:g}-{cfg.max_cycle_minutes:g}m "
                f"eval={cfg.evaluate_seconds:g}s max_spread={cfg.max_spread_bps:g}bps"
            )
            return True
        except Exception:
            self.paper_log("ERROR applying live settings:\n" + traceback.format_exc())
            return False

    def get_live_settings_snapshot(self):
        with self.live_cfg_lock:
            cfg = self.live_cfg
            poll = self.live_poll_seconds
        if cfg is None:
            cfg = self.read_strategy_config()
        return cfg, poll

    def update_paper_dashboard(self, data: Dict[str, Any]):
        if not hasattr(self, "paper_status_vars"):
            return
        for key, value in data.items():
            if key in self.paper_status_vars:
                self.paper_status_vars[key].set(str(value))

    def reset_live_paper_account(self):
        if self.live_thread and self.live_thread.is_alive():
            self.paper_reset_requested.set()
            self.paper_log("Paper account reset requested. Quote history will be preserved.")
        else:
            self.paper_log("Paper account reset requested. It will apply when Live Paper starts.")
            self.paper_reset_requested.set()
            self.update_paper_dashboard({
                "status": "reset pending",
                "cash": "$0.00",
                "position_qty": "0.00000000",
                "position_usd": "$0.00",
                "avg_cost": "$0.00",
                "latest_mid": "$0.00",
                "equity": "$0.00",
                "realized_pnl": "$0.00",
                "unrealized_pnl": "$0.00",
                "total_pnl": "$0.00",
                "total_return": "0.00%",
                "fees": "$0.00",
                "trades": "0",
                "last_signal": "",
                "last_fill": "",
                "window": "0.0m",
            })

    def ensure_live_trade_log_header(self):
        if LIVE_PAPER_TRADES_PATH.exists() and LIVE_PAPER_TRADES_PATH.stat().st_size > 0:
            return
        with LIVE_PAPER_TRADES_PATH.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=[
                "timestamp", "symbol", "side", "qty", "price", "notional", "fee",
                "realized_pnl", "cash", "position_qty", "equity", "total_pnl",
                "signal_reason", "cycle_minutes", "amplitude_bps", "spread_bps",
            ])
            writer.writeheader()

    def append_live_trade_log(self, row: Dict[str, Any]):
        self.ensure_live_trade_log_header()
        with LIVE_PAPER_TRADES_PATH.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=[
                "timestamp", "symbol", "side", "qty", "price", "notional", "fee",
                "realized_pnl", "cash", "position_qty", "equity", "total_pnl",
                "signal_reason", "cycle_minutes", "amplitude_bps", "spread_bps",
            ])
            writer.writerow(row)

    def start_live_paper(self):
        if self.live_thread and self.live_thread.is_alive():
            self.paper_log("Live paper is already running. Use 'Apply Settings While Running' to change settings without resetting samples.")
            return
        if not self.reload_live_settings():
            return
        self.live_stop.clear()
        self.live_thread = threading.Thread(target=self.live_paper_loop, daemon=True)
        self.live_thread.start()

    def stop_live_paper(self):
        self.live_stop.set()
        self.paper_log("Stop requested.")

    def live_paper_loop(self):
        symbol = self.paper_symbol_var.get().strip() or "BTC-USD"
        client = self.make_rh_client()
        cfg, poll = self.get_live_settings_snapshot()
        portfolio = engine.PaperPortfolio(cfg.initial_cash, fee_bps=cfg.estimated_fee_bps)
        self.paper_starting_cash = float(cfg.initial_cash)
        hist_rows = []
        last_eval_ts = 0.0
        trade_count = 0
        last_fill_text = ""
        self.paper_reset_requested.clear()

        def dashboard_snapshot(status: str, bid: float = 0.0, ask: float = 0.0, last_signal: str = "") -> Dict[str, Any]:
            mid = (bid + ask) / 2.0 if bid > 0 and ask > 0 else 0.0
            position_usd = portfolio.position_usd(bid, ask) if mid > 0 else 0.0
            equity = portfolio.equity(bid, ask) if mid > 0 else portfolio.cash
            unrealized = 0.0
            if portfolio.qty > 0 and mid > 0:
                unrealized = portfolio.qty * (mid - portfolio.avg_cost_per_unit)
            total_pnl = equity - self.paper_starting_cash
            total_return = (total_pnl / self.paper_starting_cash * 100.0) if self.paper_starting_cash else 0.0
            window_minutes = ((hist_rows[-1]["ts"] - hist_rows[0]["ts"]) / 60.0) if len(hist_rows) >= 2 else 0.0
            return {
                "status": status,
                "cash": f"${portfolio.cash:,.2f}",
                "position_qty": f"{portfolio.qty:.8f}",
                "position_usd": f"${position_usd:,.2f}",
                "avg_cost": f"${portfolio.avg_cost_per_unit:,.2f}",
                "latest_mid": f"${mid:,.2f}",
                "equity": f"${equity:,.2f}",
                "realized_pnl": f"${portfolio.realized_pnl:,.2f}",
                "unrealized_pnl": f"${unrealized:,.2f}",
                "total_pnl": f"${total_pnl:,.2f}",
                "total_return": f"{total_return:.2f}%",
                "fees": f"${portfolio.realized_fees:,.2f}",
                "trades": str(trade_count),
                "last_signal": last_signal,
                "last_fill": last_fill_text,
                "window": f"{window_minutes:.1f}m",
            }

        self.after(0, lambda: self.paper_log(f"Started live paper for {symbol}. Quote buffer will be preserved while settings are reloaded."))
        self.after(0, lambda: self.update_paper_dashboard(dashboard_snapshot("running")))

        while not self.live_stop.is_set():
            cfg, poll = self.get_live_settings_snapshot()
            portfolio.fee_bps = float(cfg.estimated_fee_bps)

            if self.paper_reset_requested.is_set():
                portfolio = engine.PaperPortfolio(cfg.initial_cash, fee_bps=cfg.estimated_fee_bps)
                self.paper_starting_cash = float(cfg.initial_cash)
                trade_count = 0
                last_fill_text = "paper account reset"
                self.paper_reset_requested.clear()
                self.after(0, lambda: self.paper_log("Paper account reset applied. Quote history preserved."))

            try:
                quote = client.get_best_bid_ask(symbol)
                ts = time.time()
                bid = float(quote["bid"])
                ask = float(quote["ask"])
                mid = (bid + ask) / 2.0
                spread_bps = (ask - bid) / mid * 10000.0

                hist_rows.append({"ts": ts, "symbol": symbol, "bid": bid, "ask": ask, "mid": mid, "spread_bps": spread_bps})

                keep_minutes = max(float(cfg.history_minutes), float(cfg.max_cycle_minutes) * 3.0, 5.0)
                min_ts = ts - keep_minutes * 60.0
                hist_rows = [r for r in hist_rows if r["ts"] >= min_ts]

                should_eval = (ts - last_eval_ts) >= max(1.0, float(cfg.evaluate_seconds))
                last_signal_text = "waiting"
                if should_eval:
                    last_eval_ts = ts
                    hist = pd.DataFrame(hist_rows)
                    strat = engine.SpectralCycleStrategy(cfg)
                    signal = strat.analyze(hist)
                    row = pd.Series({"bid": bid, "ask": ask, "mid": mid, "spread_bps": spread_bps})
                    checker = engine.Backtester(cfg)
                    approved, approval_reason = checker.risk_check(signal, row, portfolio)
                    equity, max_trade_usd, max_position_usd = checker.current_limits(portfolio, bid, ask, signal.macro_regime)

                    fill = None
                    if approved and signal.decision == "BUY":
                        current_pos_usd = portfolio.position_usd(bid, ask)
                        allowed_notional = max(0.0, min(max_trade_usd, max_position_usd - current_pos_usd))
                        fill = portfolio.buy(ask, allowed_notional)
                    elif approved and signal.decision == "SELL":
                        if signal.force_exit:
                            sell_notional = portfolio.position_usd(bid, ask)
                        else:
                            sell_notional = portfolio.position_usd(bid, ask) * max(0.0, min(100.0, cfg.sell_position_pct)) / 100.0
                        fill = portfolio.sell(bid, sell_notional)

                    if fill is not None:
                        trade_count += 1
                        current_equity = portfolio.equity(bid, ask)
                        total_pnl = current_equity - self.paper_starting_cash
                        last_fill_text = (
                            f"{fill.side} ${fill.notional:,.2f} @ ${fill.price:,.2f} "
                            f"fee=${fill.fee:.2f} realized=${fill.realized_pnl:.2f}"
                        )
                        self.append_live_trade_log({
                            "timestamp": pd.Timestamp(ts, unit="s", tz="UTC").isoformat(),
                            "symbol": symbol,
                            "side": fill.side,
                            "qty": f"{fill.qty:.12f}",
                            "price": f"{fill.price:.8f}",
                            "notional": f"{fill.notional:.8f}",
                            "fee": f"{fill.fee:.8f}",
                            "realized_pnl": f"{fill.realized_pnl:.8f}",
                            "cash": f"{portfolio.cash:.8f}",
                            "position_qty": f"{portfolio.qty:.12f}",
                            "equity": f"{current_equity:.8f}",
                            "total_pnl": f"{total_pnl:.8f}",
                            "signal_reason": signal.reason,
                            "cycle_minutes": f"{signal.cycle_minutes:.6f}",
                            "amplitude_bps": f"{signal.amplitude_bps:.6f}",
                            "spread_bps": f"{spread_bps:.6f}",
                        })
                        self.after(0, lambda m="PAPER FILL: " + last_fill_text: self.paper_log(m))

                    last_signal_text = f"{signal.decision} / {signal.reason} / {approval_reason}"
                    msg = (
                        f"{time.strftime('%H:%M:%S')} {symbol} bid={bid:.2f} ask={ask:.2f} "
                        f"spread={spread_bps:.1f}bps decision={signal.decision} approved={approved} approval={approval_reason} "
                        f"reason={signal.reason} cycle={signal.cycle_minutes:.1f}m amp={signal.amplitude_bps:.2f}bps "
                        f"phase={signal.phase_position:.2f} samples={signal.samples} "
                        f"window={(hist_rows[-1]['ts'] - hist_rows[0]['ts'])/60.0:.1f}m "
                        f"equity={portfolio.equity(bid, ask):.2f}"
                    )
                    self.after(0, lambda m=msg: self.paper_log(m))

                self.after(0, lambda d=dashboard_snapshot("running", bid, ask, last_signal_text): self.update_paper_dashboard(d))

            except Exception as exc:
                self.after(0, lambda e=str(exc): self.paper_log("ERROR: " + e))
                self.after(0, lambda: self.update_paper_dashboard({"status": "error"}))

            self.live_stop.wait(poll)

        self.after(0, lambda: self.update_paper_dashboard({"status": "stopped"}))
        self.after(0, lambda: self.paper_log("Live paper stopped."))


if __name__ == "__main__":
    App().mainloop()
