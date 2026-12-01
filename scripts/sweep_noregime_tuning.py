"""4h: coin rejimi gevşetmesinin riskini kâr koruma ile dengele.

Bulgular (3 pencere, aynı tarih aralığı):
  * Coin rejimi kapalı → işlem +%30, ortalama getiri +%37 (en iyi), ama ayı
    penceresinde +%4,2 ve DD %20,4 (mevcuttan kötü).
  * Kâr koruma Donchian 15 → işlem −%8 ama getiri +%48.

İkisini birlikte kullanmak "daha çok işlem + daha iyi koruma" verir mi?
Ayrıca trailing/breakeven'i de gevşetip işlem ömrünü uzatmayı deniyoruz.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402
from app import portfolio_backtest as pbt  # noqa: E402
from core import Indikator  # noqa: E402

COINS = ["BTCUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
         "SUIUSDT", "ENAUSDT", "WLDUSDT", "PEPEUSDT"]
PORT = {"max_positions": 6, "allocation_pct": 16, "max_exposure_pct": 100,
        "reserve_pct": 0, "conviction_sizing": True,
        "conviction_min_mult": 0.85, "conviction_max_mult": 1.15,
        "min_conviction": 0.45, "vol_targeting": True, "target_atr_pct": 2.5,
        "correlation_guard": True, "max_correlation": 0.85}
WINDOWS = [
    ("2023-01-01", "2024-01-01", "boğa"),
    ("2024-06-01", "2025-06-01", "yatay"),
    ("2025-11-30", "2026-11-30", "ayı"),
]
BASE_RISK = {"stop_atr": 3, "trail_atr": 6, "trail_after_pct": 10,
             "breakeven_pct": 20, "profit_exit_donchian": 10, "cooldown": 5,
             "risk_per_trade_pct": 4.0}


class TrendNoRegime:
    """Kırılım + ADX; coinin kendi EMA rejim filtresi yok."""

    id = "noregime"
    version = 1
    warmup = 220

    def __init__(self, breakout=40, adx_min=18, lookback=10):
        self.breakout = int(breakout)
        self.adx_min = float(adx_min)
        self.lookback = int(lookback)
        self._signals = []

    def prepare(self, data):
        close, high, low = data["close"], data["high"], data["low"]
        n = len(close)
        out = [None] * n
        if n < self.warmup:
            self._signals = out
            return
        closes = pd.Series(close, dtype="float64")
        prior_high = closes.rolling(self.breakout).max().shift(1)
        prior_low = closes.rolling(self.breakout).min().shift(1)
        adx = Indikator.ADX(high, low, close)
        for i in range(n):
            if i < 2:
                continue
            px = close[i]
            hi_box, lo_box = prior_high.iloc[i], prior_low.iloc[i]
            a = adx[i] if i < len(adx) else None
            if a is None or pd.isna(hi_box) or pd.isna(lo_box):
                continue
            start = max(0, i - self.lookback)
            recent_below = any(
                (not pd.isna(prior_high.iloc[k])) and close[k] <= prior_high.iloc[k]
                for k in range(start, i)
            )
            if px > hi_box and recent_below and a > self.adx_min:
                out[i] = "BUY"
            elif px < lo_box:
                out[i] = "SELL"
            else:
                out[i] = False
        self._signals = out

    def evaluate_at(self, data, idx, detail=False):
        time = (data.get("opendate") or [None] * (idx + 1))[idx]
        sig = self._signals[idx] if idx < len(self._signals) else False
        return {"strategy_id": self.id, "version": 1, "candle_index": idx,
                "candle_time": time, "buy": sig == "BUY", "sell": sig == "SELL",
                "buy_detail": None, "sell_detail": None,
                "warmup_ok": idx >= self.warmup}


# (etiket, risk override, rejim kapalı mı)
VARIANTS = [
    ("mevcut (rejim açık, koruma 10)", {}, False),
    ("rejim kapalı, koruma 10", {}, True),
    ("rejim kapalı, koruma 15", {"profit_exit_donchian": 15}, True),
    ("rejim kapalı, koruma 20", {"profit_exit_donchian": 20}, True),
    ("rejim kapalı, trail 8 (%12'de)", {"trail_atr": 8,
                                        "trail_after_pct": 12}, True),
    ("rejim kapalı, koruma 15 + trail 8", {"profit_exit_donchian": 15,
                                           "trail_atr": 8,
                                           "trail_after_pct": 12}, True),
    ("rejim kapalı, stop 3.5", {"stop_atr": 3.5}, True),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    prepared = []
    for start, end, label in WINDOWS:
        print(f"Veri: {start} → {end} ({label})", flush=True)
        data = {}
        for coin in COINS:
            data[coin], _ = jr._history(None, coin, "4h", 8000,
                                        source="binance", start=start, end=end)
        btc, _ = jr._history(None, "BTCUSDT", "4h", 8000, source="binance",
                             start=start, end=end)
        prepared.append((label, data, btc))

    print(f"\n{'Varyant':38} {'boğa':>19} {'yatay':>19} {'ayı':>19}")
    results = []
    for name, risk_over, no_regime in VARIANTS:
        if no_regime:
            pbt.build_evaluator = (
                lambda spec, allow_archived=False: TrendNoRegime()
            )
        else:
            from app.strategies.service import build_evaluator as real

            pbt.build_evaluator = real
        cells = []
        for label, data, btc in prepared:
            result = pbt.run_portfolio({
                "coins": COINS, "period": "4h", "limit": 8000, "cash": 1000,
                "risk": {**BASE_RISK, **risk_over},
                "portfolio": dict(PORT),
                "strategy": {"type": "builtin", "name": "TrendRider"},
                "filters": {"btc_regime": True},
                "_data": data, "_btc_data": btc,
            })
            m = result["metrics"]
            cells.append((m["trade_count"], m["total_return_pct"],
                          m["max_drawdown_pct"], m["profit_factor"]))
        results.append({"variant": name, "cells": cells})
        row = "  ".join(f"{c[0]:3}işl {c[1]:+8.1f}% D{c[2]:4.1f} PF{c[3]:4.2f}"
                        for c in cells)
        print(f"{name:38} {row}", flush=True)

    print(f"\n{'Varyant':38} {'ort.işlem':>9} {'ort.getiri':>11} "
          f"{'en kötü':>9} {'en kötü DD':>11} {'ort.PF':>8}")
    for r in results:
        t = [c[0] for c in r["cells"]]
        ret = [c[1] for c in r["cells"]]
        dd = [c[2] for c in r["cells"]]
        pf = [c[3] for c in r["cells"]]
        print(f"{r['variant']:38} {st.mean(t):9.0f} {st.mean(ret):10.1f}% "
              f"{min(ret):8.1f}% {max(dd):10.1f}% {st.mean(pf):8.2f}")

    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        print(f"\nYazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
