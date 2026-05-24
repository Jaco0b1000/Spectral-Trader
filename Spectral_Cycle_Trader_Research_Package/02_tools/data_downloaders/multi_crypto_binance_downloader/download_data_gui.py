
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
from download_multi_crypto_data import DownloadRequest, app_symbol_from_binance_symbol, download_dataset

COMMON_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "ADAUSDT", "XRPUSDT",
    "DOGEUSDT", "LINKUSDT", "LTCUSDT", "AVAXUSDT", "MATICUSDT", "DOTUSDT",
    "TRXUSDT", "ATOMUSDT", "UNIUSDT",
]

PRESETS = {
    "2022 crypto winter: Nov 2021-Dec 2022": (2021, 11, 2022, 12),
    "Full 2022 downturn": (2022, 1, 2022, 12),
    "Long test: 2020-Apr 2026": (2020, 1, 2026, 4),
    "2021 bull-to-crash transition": (2021, 1, 2022, 6),
    "2024 bull market comparison": (2024, 1, 2024, 12),
}

class DownloaderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Multi-Crypto Binance Historical Data Downloader")
        self.geometry("960x640")
        self._build_ui()

    def _build_ui(self):
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)
        form = ttk.LabelFrame(outer, text="Dataset settings", padding=10)
        form.pack(fill=tk.X)

        self.symbol_var = tk.StringVar(value="BTCUSDT")
        self.app_symbol_var = tk.StringVar(value="BTC-USD")
        self.interval_var = tk.StringVar(value="1m")
        self.start_year_var = tk.StringVar(value="2021")
        self.start_month_var = tk.StringVar(value="11")
        self.end_year_var = tk.StringVar(value="2022")
        self.end_month_var = tk.StringVar(value="12")

        ttk.Label(form, text="Binance symbol").grid(row=0, column=0, sticky="w")
        symbol_box = ttk.Combobox(form, textvariable=self.symbol_var, values=COMMON_SYMBOLS, width=16)
        symbol_box.grid(row=0, column=1, sticky="w", padx=6)
        symbol_box.bind("<<ComboboxSelected>>", self._symbol_changed)
        symbol_box.bind("<FocusOut>", self._symbol_changed)

        ttk.Label(form, text="App symbol").grid(row=0, column=2, sticky="w")
        ttk.Entry(form, textvariable=self.app_symbol_var, width=16).grid(row=0, column=3, sticky="w", padx=6)

        ttk.Label(form, text="Interval").grid(row=0, column=4, sticky="w")
        ttk.Combobox(form, textvariable=self.interval_var, values=["1m", "3m", "5m", "15m", "30m", "1h"], width=8).grid(row=0, column=5, sticky="w", padx=6)

        labels = [("Start year", self.start_year_var), ("Start month", self.start_month_var), ("End year", self.end_year_var), ("End month", self.end_month_var)]
        for i, (label, var) in enumerate(labels):
            ttk.Label(form, text=label).grid(row=1, column=i*2, sticky="w", pady=(10,0))
            ttk.Entry(form, textvariable=var, width=10).grid(row=1, column=i*2+1, sticky="w", padx=6, pady=(10,0))

        preset_frame = ttk.LabelFrame(outer, text="Useful presets", padding=10)
        preset_frame.pack(fill=tk.X, pady=(10, 0))
        for c, (name, values) in enumerate(PRESETS.items()):
            ttk.Button(preset_frame, text=name, command=lambda v=values: self._set_preset(v)).grid(row=0, column=c, sticky="w", padx=4, pady=3)

        action_frame = ttk.Frame(outer)
        action_frame.pack(fill=tk.X, pady=(10, 0))
        self.download_button = ttk.Button(action_frame, text="Download / Build CSV", command=self._start_download)
        self.download_button.pack(side=tk.LEFT)
        ttk.Button(action_frame, text="Open Output Folder", command=self._open_folder).pack(side=tk.LEFT, padx=8)

        notes = (
            "For downturn testing, start with Nov 2021-Dec 2022 or Full 2022. "
            "Try BTCUSDT, ETHUSDT, SOLUSDT, ADAUSDT, DOGEUSDT, XRPUSDT, LINKUSDT. "
            "Not every symbol existed for every month; missing months are skipped."
        )
        ttk.Label(outer, text=notes, wraplength=900).pack(anchor="w", pady=(10, 0))

        log_frame = ttk.LabelFrame(outer, text="Log", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        self.log = tk.Text(log_frame, height=22, wrap=tk.WORD)
        self.log.pack(fill=tk.BOTH, expand=True)
        self._log("Ready.")
        self._log("Default period is Nov 2021-Dec 2022, a useful crypto downturn window.")

    def _symbol_changed(self, event=None):
        self.app_symbol_var.set(app_symbol_from_binance_symbol(self.symbol_var.get()))

    def _set_preset(self, values):
        sy, sm, ey, em = values
        self.start_year_var.set(str(sy)); self.start_month_var.set(str(sm)); self.end_year_var.set(str(ey)); self.end_month_var.set(str(em))

    def _log(self, msg: str):
        self.log.insert(tk.END, msg + "\n")
        self.log.see(tk.END)
        self.update_idletasks()

    def _open_folder(self):
        import os
        os.startfile(Path(__file__).resolve().parent)

    def _request(self) -> DownloadRequest:
        symbol = self.symbol_var.get().strip().upper()
        return DownloadRequest(
            symbol=symbol,
            app_symbol=self.app_symbol_var.get().strip() or app_symbol_from_binance_symbol(symbol),
            interval=self.interval_var.get().strip(),
            start_year=int(self.start_year_var.get()),
            start_month=int(self.start_month_var.get()),
            end_year=int(self.end_year_var.get()),
            end_month=int(self.end_month_var.get()),
        )

    def _start_download(self):
        try:
            req = self._request()
        except Exception as exc:
            messagebox.showerror("Invalid settings", str(exc)); return
        self.download_button.config(state=tk.DISABLED)
        self._log("\nStarting download...")
        def worker():
            try:
                path = download_dataset(req, log=lambda msg: self.after(0, self._log, msg))
                self.after(0, self._log, f"Finished: {path.name}")
                self.after(0, messagebox.showinfo, "Finished", f"CSV created:\n{path}")
            except Exception as exc:
                self.after(0, self._log, f"ERROR: {exc}")
                self.after(0, messagebox.showerror, "Download failed", str(exc))
            finally:
                self.after(0, lambda: self.download_button.config(state=tk.NORMAL))
        threading.Thread(target=worker, daemon=True).start()

if __name__ == "__main__":
    DownloaderApp().mainloop()
