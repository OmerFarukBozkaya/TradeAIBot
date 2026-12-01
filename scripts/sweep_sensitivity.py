"""4h işlem sayısını artırmak: hangi parametre gerçekten işe yarıyor?

TrendRider'ın giriş koşulları:
  1. 40 mumluk zirve kırılımı
  2. EMA50 > EMA200 (rejim)
  3. ADX > 18
  4. son 10 mumda bant altında kalmış ("taze kırılım")

Bu koşullar işlem sayısını **kasıtlı** olarak düşürüyor. Hangisini gevşetmek
işlem sayısını artırır ama kârı korur? Üç ayrı yılda, aynı tarih aralığında.

Kullanım:
    python scripts/sweep_sensitivity.py
    python scripts/sweep_sensitivity.py --start 2024-06-01 --end 2025-06-01
"""

from __future__ import annotations

import argparse
import datetime as dt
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
        "risk_per_trade_trade_pct": 4.0, "risk_per_trade_pct": 4.0}
PORT = {"max_positions": 6, "allocation_pct": 16, "max_exposure_pct": 100,
        "reserve_pct": 0, "conviction_sizing": True,
        "conviction_min_mult": 0.85, "conviction_max_mult": 1.15,
        "min_conviction": 0.45, "vol_targeting": True, "target_atr_pct": 2.5,
        "correlation_guard": True, "max_correlation": 0.85}


class ParametrizedTrend:
    """TrendRider'ın parametreli sürümü (canlı motorla aynı sinyal mantığı)."""

    id = "param"
    version = 1

    def __init__(self, **params):
        self.breakout = int(params.get("breakout", 40))
        self.adx_min = float(params.get("adx_min", 18))
        self.lookback = int(params.get("lookback", 10))
        self.regime = bool(params.get("regime", True))
        self.warmup = max(210, self.breakout + 12, int(params.get("adx_min", 18)))
        self._signals = []

    def prepare(self, data):
        close = data["close"]
        high = data["high"]
        low = data["low"]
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
            hi_box = prior_high.iloc[i]
            lo_box = prior_low.iloc[i]
            ef = ema_f[i] if i < len(ema_f) else None
            es = ema_s[i] if i < len(ema_s) else None
            a = adx[i] if i < len(adx) else None
            if (
                ef is None or es is None or a is None
                or pd.isna(hi_box) or pd.isna(lo_box)
            ):
                out[i] = None
                continue
            up = ef > es
            start = max(0, i - self.lookback)
            recent_below = any(
                (not pd.isna(prior_high.iloc[k])) and close[k] <= prior_high.iloc[k]
                for k in range(start, i)
            )
            breakout = px > hi_box and recent_below
            regime_ok = up if self.regime else True
            if breakout and regime_ok and a > self.adx_min:
                out[i] = "BUY"
            elif px < lo_box or (self.regime and not up):
                out[i] = "SELL"
            else:
                out[i] = False
        self._signals = out

    def evaluate_at(self, data, idx, detail=False):
        time = (data.get("opendate") or [None] * (idx + 1))[idx]
        sig = self._signals[idx] if idx < len(self._signals) else False
        return {
            "strategy_id": self.id, "version": 1, "candle_index": idx,
            "candle_time": time, "buy": sig == "BUY", "sell": sig == "SELL",
            "buy_detail": None, "sell_detail": None, "warmup_ok": idx >= self.warmup,
        }


VARIANTS = {
    "mevcut (40/18/cd5/look10)": {"breakout": 40, "adx_min": 18, "lookback": 10},
    "kırılım 30": {"breakout": 30, "adx_min": 18, "lookback": 10},
    "kırılım 25": {"breakout": 25, "adx_min": 18, "lookback": 10},
    "ADX 15": {"breakout": 40, "adx_min": 15, "lookback": 10},
    "ADX 12": {"breakout": 40, "adx_min": 12, "lookback": 10},
    "lookback 20 (taze kırılım gevşek)": {"breakout": 40, "adx_min": 18, "lookback": 20},
    "kırılım 30 + ADX 15": {"breakout": 30, "adx_min": 15, "lookback": 10},
    "kırılım 25 + ADX 15 + look20": {"breakout": 25, "adx_min": 15, "lookback": 20},
    "35/16/look15 (ılımlı)": {"breakout": 35, "adx_min": 16, "lookback": 15},
}

WINDOWS = [
    ("2023-01-01", "2024-01-01", "boğa"),
    ("2024-06-01", "2025-06-01", "yatay"),
    ("2025-11-30", "2026-11-30", "ayı"),
]


def run_variant(params, start, end, data, btc):
    pbt.build_evaluator = lambda spec, allow_archived=False: ParametrizedTrend(**params)
    return pbt.run_portfolio({
        "coins": COINS, "period": "4h", "limit": 8000, "cash": 1000,
        "risk": dict(RISK), "portfolio": dict(PORT),
        "strategy": {"type": "builtin", "name": "TrendRider"},
        "filters": {"btc_regime": True},
        "_data": data, "_btc_data": btc,
    })


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--windows", default="all", help="all | 1 | 2 | 3")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    windows = WINDOWS if args.windows == "all" else [WINDOWS[int(args.windows) - 1]]

    prepared = []
    for start, end, label in windows:
        print(f"Veri: {start} → {end} ({label})", flush=True)
        data = {}
        for coin in COINS:
            loaded, _ = jr._history(None, coin, "4h", 8000, source="binance",
                                    start=start, end=end)
            data[coin] = loaded
        btc, _ = jr._history(None, "BTCUSDT", "4h", 8000, source="binance",
                             start=start, end=end)
        prepared.append((label, data, btc))

    print(f"\n{'Varyant':32} " + "  ".join(f"{lbl:>22}" for lbl, _d, _b in prepared))
    results = []
    for name, params in VARIANTS.items():
        cells = []
        for label, data, btc in prepared:
            m = run_variant(params, None, None, data, btc)["metrics"]
            cells.append((m["trade_count"], m["total_return_pct"],
                          m["max_drawdown_pct"]))
        results.append({"variant": name, "params": params, "cells": cells})
        row = "  ".join(
            f"{c[0]:3}işl {c[1]:+7.1f}% DD{c[2]:4.1f}" for c in cells
        )
        print(f"{name:32} {row}", flush=True)

    if results:
        print(f"\n{'Varyant':32} {'ort. işlem':>10} {'ort. getiri':>12} "
              f"{'en kötü':>9} {'en kötü DD':>11}")
        for r in results:
            trades = [c[0] for c in r["cells"]]
            rets = [c[1] for c in r["cells"]]
            dds = [c[2] for c in r["cells"]]
            print(f"{r['variant']:32} {st.mean(trades):10.0f} {st.mean(rets):11.1f}% "
                  f"{min(rets):8.1f}% {max(dds):10.1f}%")

    if args.json:
        import json

        Path(args.json).write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nYazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
