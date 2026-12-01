"""4h: portföy ayarları işlem sayısını nasıl etkiliyor?

Sinyal eşiklerinden farklı bir kaldıraç: **kaç fırsatı aynı anda alabiliyoruz?**
Portföy botu 6 pozisyonla sınırlı; 7. sinyal geldiğinde sermaye yoksa atlanıyor.
`min_conviction` de zayıf sinyalleri eliyor.

Üç ayrı yılda, aynı tarih aralığında ölçülür.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402
from app import portfolio_backtest as pbt  # noqa: E402

COINS = ["BTCUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
         "SUIUSDT", "ENAUSDT", "WLDUSDT", "PEPEUSDT"]
RISK = {"stop_atr": 3, "trail_atr": 6, "trail_after_pct": 10,
        "breakeven_pct": 20, "profit_exit_donchian": 10, "cooldown": 5,
        "risk_per_trade_pct": 4.0}
BASE_PORT = {
    "max_positions": 6, "allocation_pct": 16, "max_exposure_pct": 100,
    "reserve_pct": 0, "conviction_sizing": True,
    "conviction_min_mult": 0.85, "conviction_max_mult": 1.15,
    "min_conviction": 0.45, "vol_targeting": True, "target_atr_pct": 2.5,
    "correlation_guard": True, "max_correlation": 0.85,
}
WINDOWS = [
    ("2023-01-01", "2024-01-01", "boğa"),
    ("2024-06-01", "2025-06-01", "yatay"),
    ("2025-11-30", "2026-11-30", "ayı"),
]

# (etiket, portfolio override, risk override)
VARIANTS = [
    ("mevcut (6 poz / inanç 0.45 / cd5)", {}, {}),
    ("8 pozisyon (tüm coinler)", {"max_positions": 8, "allocation_pct": 12.5}, {}),
    ("8 poz / %16", {"max_positions": 8}, {}),
    ("inanç eşiği 0.3", {"min_conviction": 0.3}, {}),
    ("inanç eşiği 0 (filtre yok)", {"min_conviction": 0.0}, {}),
    ("cooldown 2", {}, {"cooldown": 2}),
    ("cooldown 5 + kâr koruma 15", {}, {"profit_exit_donchian": 15}),
    ("korelasyon koruması kapalı", {"correlation_guard": False}, {}),
    ("8 poz + inanç 0.3 + cd2", {"max_positions": 8,
                                 "allocation_pct": 12.5,
                                 "min_conviction": 0.3}, {"cooldown": 2}),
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

    results = []
    for name, port_over, risk_over in VARIANTS:
        cells = []
        for label, data, btc in prepared:
            result = pbt.run_portfolio({
                "coins": COINS, "period": "4h", "limit": 8000, "cash": 1000,
                "risk": {**RISK, **risk_over},
                "portfolio": {**BASE_PORT, **port_over},
                "strategy": {"type": "builtin", "name": "TrendRider"},
                "filters": {"btc_regime": True},
                "_data": data, "_btc_data": btc,
            })
            m = result["metrics"]
            cells.append((m["trade_count"], m["total_return_pct"],
                          m["max_drawdown_pct"]))
        results.append({"variant": name, "cells": cells})
        row = "  ".join(f"{c[0]:3}işl {c[1]:+7.1f}% DD{c[2]:4.1f}" for c in cells)
        print(f"{name:34} {row}", flush=True)

    print(f"\n{'Varyant':34} {'ort. işlem':>10} {'ort. getiri':>12} "
          f"{'en kötü':>9} {'en kötü DD':>11}")
    for r in results:
        trades = [c[0] for c in r["cells"]]
        rets = [c[1] for c in r["cells"]]
        dds = [c[2] for c in r["cells"]]
        print(f"{r['variant']:34} {st.mean(trades):10.0f} {st.mean(rets):11.1f}% "
              f"{min(rets):8.1f}% {max(dds):10.1f}%")

    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        print(f"\nYazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
