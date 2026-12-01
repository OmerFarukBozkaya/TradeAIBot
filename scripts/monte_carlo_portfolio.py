#!/usr/bin/env python3
"""Monte Carlo: en iyi yapının dayanıklılığı.

En iyi yapı (16 coin Seçkin, 12 poz × %12, Donchian 30) ile 4 yıllık işlemleri
toplar, bootstrap ile binlerce alternatif sıra üretir ve şunu yanıtlar:

  * %95 senaryoda drawdown ne olur?
  * Hesabın yarısını kaybetme (ruin) olasılığı var mı?
  * Aylık getiri dağılımı nasıl?

Kullanım:
    python scripts/monte_carlo_portfolio.py
    python scripts/monte_carlo_portfolio.py --runs 5000
"""

from __future__ import annotations

import argparse
import json
import random
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402
from app import portfolio_backtest as pbt  # noqa: E402

ELITE = ["INJUSDT", "PEPEUSDT", "RNDRUSDT", "SOLUSDT", "ADAUSDT", "XRPUSDT",
         "ALGOUSDT", "BTCUSDT", "AVAXUSDT", "SUIUSDT", "VETUSDT", "SEIUSDT",
         "WLDUSDT", "ENAUSDT", "DOGEUSDT", "SANDUSDT"]
YEARS = [
    ("2022-01-01", "2023-01-01", "2022"),
    ("2023-01-01", "2024-01-01", "2023"),
    ("2024-01-01", "2025-01-01", "2024"),
    ("2025-01-01", "2026-01-01", "2025"),
]
PORT = {"max_exposure_pct": 100, "reserve_pct": 0,
        "conviction_sizing": True, "conviction_min_mult": 0.85,
        "conviction_max_mult": 1.15, "min_conviction": 0.45,
        "vol_targeting": True, "target_atr_pct": 2.5,
        "correlation_guard": True, "max_correlation": 0.85,
        "max_positions": 12, "allocation_pct": 12}
RISK = {"stop_atr": 3, "trail_atr": 6, "trail_after_pct": 10,
        "breakeven_pct": 20, "profit_exit_donchian": 30, "cooldown": 5,
        "risk_per_trade_pct": 5.0}


def percentile(values, p):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    idx = max(0, min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1)))))
    return ordered[idx]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=int, default=3000)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    pnls = []
    print("4 yıl taranıyor…", flush=True)
    for start, end, label in YEARS:
        data = {}
        for coin in ELITE:
            try:
                data[coin], _ = jr._history(None, coin, "4h", 8000,
                                            source="binance", start=start, end=end)
            except Exception:  # noqa: BLE001
                continue
        btc, _ = jr._history(None, "BTCUSDT", "4h", 8000, source="binance",
                             start=start, end=end)
        result = pbt.run_portfolio({
            "coins": list(data.keys()), "period": "4h", "limit": 8000,
            "cash": 1000, "risk": dict(RISK), "portfolio": dict(PORT),
            "strategy": {"type": "builtin", "name": "TrendRider"},
            "filters": {"btc_regime": True},
            "_data": data, "_btc_data": btc,
        })
        trades = result["trades"]
        pnls.extend(float(t.get("pnl_pct") or 0) for t in trades)
        print(f"  {label}: {len(trades)} işlem, "
              f"{result['metrics']['total_return_pct']:+.1f}%", flush=True)

    losses = [p for p in pnls if p < 0]
    avg_loss = abs(st.mean(losses)) if losses else 1.0
    returns_r = [p / avg_loss for p in pnls]
    wins = [r for r in returns_r if r > 0]

    print(f"\n=== Toplanan işlemler ({len(returns_r)}) ===")
    print(f"Kazanma: %{len(wins) / len(returns_r) * 100:.1f} · "
          f"ortalama {st.mean(returns_r):+.2f}R · "
          f"en iyi {max(returns_r):.1f}R · en kötü {min(returns_r):.1f}R")

    rng = random.Random(42)
    n = len(returns_r)
    finals, dds = [], []
    for _ in range(args.runs):
        equity, peak, worst = 1.0, 1.0, 0.0
        for _ in range(n):
            r = returns_r[rng.randrange(n)]
            equity *= 1.0 + r * 0.01   # 1R = %1 özkaynak (ölçek bağımsız)
            if equity <= 0:
                equity = 0.0
                break
            peak = max(peak, equity)
            worst = min(worst, equity / peak - 1.0)
        finals.append(equity)
        dds.append(-worst * 100)

    ruined = sum(1 for f in finals if f <= 0.5) / len(finals) * 100
    losing = sum(1 for f in finals if f < 1.0) / len(finals) * 100

    print(f"\n=== Monte Carlo ({args.runs} simülasyon, 1R = %1) ===")
    print(f"Bitiş çarpanı : medyan {st.median(finals):.2f}× · "
          f"%5'lik {percentile(finals, 5):.2f}× · "
          f"%95'lik {percentile(finals, 95):.2f}×")
    print(f"Maks. düşüş   : medyan %{st.median(dds):.1f} · "
          f"%95'lik %{percentile(dds, 95):.1f} · en kötü %{max(dds):.1f}")
    print(f"Zararla biten : %{losing:.1f}")
    print(f"Yarısını kaybetme (ruin): %{ruined:.2f}")

    verdict = ("SAĞLAM" if percentile(dds, 95) < 50 and ruined < 1
               else "RİSKLİ")
    print(f"\nDeğerlendirme: {verdict} "
          "(%95 DD < %50 ve ruin < %1 olmalı)")

    if args.json:
        Path(args.json).write_text(json.dumps({
            "trades": len(returns_r),
            "win_rate": round(len(wins) / len(returns_r) * 100, 1),
            "expectancy_r": round(st.mean(returns_r), 2),
            "median_final": round(st.median(finals), 2),
            "p5_final": round(percentile(finals, 5), 2),
            "median_dd": round(st.median(dds), 1),
            "p95_dd": round(percentile(dds, 95), 1),
            "ruin_pct": round(ruined, 2),
            "verdict": verdict,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Yazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
