"""4h: rejim filtrelerini gevşetmek işlem sayısını ne kadar artırıyor?

TrendRider'da **üç** filtre var:
  1. Kırılım (40 mum) — sinyal tetikleyici
  2. EMA50 > EMA200 (coinin kendi rejimi)
  3. ADX > 18 (hareket var mı)
Ayrıca bot seviyesinde **BTC > EMA200** (piyasa rejimi) filtresi var.

Önceki taramada kırılım/ADX gevşetmek işlem sayısını %8'den fazla artırmadı.
Şimdi asıl "korumacı" katmanları test ediyoruz: rejim filtreleri.

Üç ayrı yılda, aynı tarih aralığında.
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
RISK = {"stop_atr": 3, "trail_atr": 6, "trail_after_pct": 10,
        "breakeven_pct": 20, "profit_exit_donchian": 10, "cooldown": 5,
        "risk_per_trade_pct": 4.0}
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


class TrendVariant:
    """TrendRider + seçilebilir rejim filtresi."""

    id = "variant"
    version = 1

    def __init__(self, breakout=40, adx_min=18, use_regime=True, lookback=10):
        self.breakout = int(breakout)
        self.adx_min = float(adx_min)
        self.use_regime = bool(use_regime)
        self.lookback = int(lookback)
        self.warmup = max(210, self.breakout + 12)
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
        ema_f = Indikator.EMA(close, 50)
        ema_s = Indikator.EMA(close, 200)
        adx = Indikator.ADX(high, low, close)
        for i in range(n):
            if i < 2:
                continue
            px = close[i]
            hi_box, lo_box = prior_high.iloc[i], prior_low.iloc[i]
            ef = ema_f[i] if i < len(ema_f) else None
            es = ema_s[i] if i < len(ema_s) else None
            a = adx[i] if i < len(adx) else None
            if ef is None or es is None or a is None or pd.isna(hi_box) or pd.isna(lo_box):
                continue
            up = ef > es
            start = max(0, i - self.lookback)
            recent_below = any(
                (not pd.isna(prior_high.iloc[k])) and close[k] <= prior_high.iloc[k]
                for k in range(start, i)
            )
            regime_ok = up if self.use_regime else True
            if px > hi_box and recent_below and regime_ok and a > self.adx_min:
                out[i] = "BUY"
            elif px < lo_box or (self.use_regime and not up):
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


# (etiket, strateji_kurulumu, btc_filtresi)
VARIANTS = [
    ("mevcut: EMA50>200 + BTC>200", dict(use_regime=True), True),
    ("coin rejimi kapalı (sadece BTC)", dict(use_regime=False), True),
    ("BTC filtresi kapalı (sadece EMA)", dict(use_regime=True), False),
    ("ikisi de kapalı (saf kırılım)", dict(use_regime=False), False),
    ("ADX 14 + ikisi kapalı", dict(use_regime=False, adx_min=14), False),
    ("kırılım 30 + ikisi kapalı", dict(use_regime=False, breakout=30), False),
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

    print(f"\n{'Varyant':32} {'boğa':>18} {'yatay':>18} {'ayı':>18}")
    results = []
    for name, kwargs, btc_filter in VARIANTS:
        pbt.build_evaluator = (
            lambda spec, allow_archived=False, k=kwargs: TrendVariant(**k)
        )
        cells = []
        for label, data, btc in prepared:
            result = pbt.run_portfolio({
                "coins": COINS, "period": "4h", "limit": 8000, "cash": 1000,
                "risk": dict(RISK), "portfolio": dict(PORT),
                "strategy": {"type": "builtin", "name": "TrendRider"},
                "filters": {"btc_regime": btc_filter},
                "_data": data, "_btc_data": btc,
            })
            m = result["metrics"]
            cells.append((m["trade_count"], m["total_return_pct"],
                          m["max_drawdown_pct"]))
        results.append({"variant": name, "kwargs": kwargs,
                        "btc_filter": btc_filter, "cells": cells})
        row = "  ".join(f"{c[0]:3}işl {c[1]:+8.1f}% D{c[2]:4.1f}" for c in cells)
        print(f"{name:32} {row}", flush=True)

    print(f"\n{'Varyant':32} {'ort. işlem':>10} {'artış':>7} {'ort. getiri':>12} "
          f"{'en kötü':>9} {'en kötü DD':>11}")
    base_trades = st.mean([c[0] for c in results[0]["cells"]])
    for r in results:
        t = [c[0] for c in r["cells"]]
        ret = [c[1] for c in r["cells"]]
        dd = [c[2] for c in r["cells"]]
        pct = (st.mean(t) - base_trades) / base_trades * 100
        print(f"{r['variant']:32} {st.mean(t):10.0f} {pct:+6.0f}% "
              f"{st.mean(ret):11.1f}% {min(ret):8.1f}% {max(dd):10.1f}%")

    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        print(f"\nYazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
