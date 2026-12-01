#!/usr/bin/env python3
"""Portföy walk-forward: +%98 gerçek mi, seçim yanlılığı mı?

Nasıl çalışır
-------------
Her yıl için:
  1. **Önceki** yıllarda küçük bir parametre ızgarasını dene.
  2. En iyi ortalamayı veren ayarı seç.
  3. O ayarı **sonraki** (görülmemiş) yılda test et.

Sonuç: her yılın "gerçek out-of-sample" getirisi. Eğitimde parlayıp testte
çöken bir yapı overfit işaretidir.

Kullanım:
    python scripts/walk_forward_portfolio.py
    python scripts/walk_forward_portfolio.py --coins 16 --years 4
"""

from __future__ import annotations

import argparse
import itertools
import json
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
# Izgara: gerçekçi aralıklar (aşırı ince tarama = overfit)
GRID = {
    "profit_exit_donchian": [20, 30],
    "trail_atr": [6, 8],
    "breakeven_pct": [15, 20],
    "max_positions": [10, 12],
}
BASE_RISK = {"stop_atr": 3, "trail_after_pct": 10, "cooldown": 5,
             "risk_per_trade_pct": 5.0}
BASE_PORT = {"max_exposure_pct": 100, "reserve_pct": 0,
             "conviction_sizing": True, "conviction_min_mult": 0.85,
             "conviction_max_mult": 1.15, "min_conviction": 0.45,
             "vol_targeting": True, "target_atr_pct": 2.5,
             "correlation_guard": True, "max_correlation": 0.85,
             "allocation_pct": 12}


def _data(start, end):
    data = {}
    for coin in ELITE:
        try:
            data[coin], _ = jr._history(None, coin, "4h", 8000,
                                        source="binance", start=start, end=end)
        except Exception:  # noqa: BLE001
            continue
    btc, _ = jr._history(None, "BTCUSDT", "4h", 8000, source="binance",
                         start=start, end=end)
    return data, btc


def run(data, btc, params):
    return pbt.run_portfolio({
        "coins": list(data.keys()), "period": "4h", "limit": 8000,
        "cash": 1000,
        "risk": {**BASE_RISK, "profit_exit_donchian":
                 params["profit_exit_donchian"],
                 "trail_atr": params["trail_atr"],
                 "breakeven_pct": params["breakeven_pct"]},
        "portfolio": {**BASE_PORT, "max_positions": params["max_positions"]},
        "strategy": {"type": "builtin", "name": "TrendRider"},
        "filters": {"btc_regime": True},
        "_data": data, "_btc_data": btc,
    })["metrics"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    print("Veri hazırlanıyor (4 yıl)…", flush=True)
    prepared = {}
    for start, end, label in YEARS:
        prepared[label] = _data(start, end)
        print(f"  {label}: {len(prepared[label][0])} coin", flush=True)

    combos = [dict(zip(GRID.keys(), vals))
              for vals in itertools.product(*GRID.values())]
    print(f"\n{len(combos)} parametre kombinasyonu · 4 yıl\n")

    oos_returns = []      # out-of-sample (gerçek) yıllık getiriler
    train_best = []
    chosen = []
    for i in range(1, len(YEARS)):
        # Eğitim: bu yıla kadar olan tüm yıllar
        train_labels = [YEARS[j][2] for j in range(i)]
        test_label = YEARS[i][2]

        best = None
        for params in combos:
            scores = []
            for label in train_labels:
                data, btc = prepared[label]
                scores.append(run(data, btc, params)["total_return_pct"])
            score = st.mean(scores)
            if best is None or score > best[0]:
                best = (score, params)

        test_data, test_btc = prepared[test_label]
        test_ret = run(test_data, test_btc, best[1])["total_return_pct"]
        oos_returns.append(test_ret)
        train_best.append(best[0])
        chosen.append(best[1])
        print(f"Eğitim {train_labels} → seçilen {best[1]} "
              f"(eğitim {best[0]:+.1f}%) → TEST {test_label}: "
              f"{test_ret:+.1f}%", flush=True)

    print(f"\n=== Walk-forward sonucu ===")
    print(f"Eğitim ortalaması : {st.mean(train_best):+.1f}%")
    print(f"Test ortalaması   : {st.mean(oos_returns):+.1f}%  (gerçekçi beklenti)")
    print(f"Oran              : {st.mean(oos_returns) / st.mean(train_best) * 100:.0f}%")
    print(f"Pozitif test yılı : {sum(1 for r in oos_returns if r > 0)}"
          f"/{len(oos_returns)}")
    print(f"Test yılları      : {[round(r, 1) for r in oos_returns]}")
    print(f"Seçilen ayarlar   : {len({str(c) for c in chosen})} farklı "
          f"({len(chosen)} yıl)")

    ratio = st.mean(oos_returns) / st.mean(train_best) * 100
    if ratio >= 60:
        verdict = "SAĞLAM — ölçüm gerçek, canlıya geçilebilir."
    elif ratio >= 35:
        verdict = "KISMEN SAĞLAM — beklentiyi düşür (yarıya indir)."
    else:
        verdict = "OVERFIT RİSKİ — sonuçlar seçim yanlılığı içeriyor."
    print(f"\nDeğerlendirme: {verdict}")

    if args.json:
        Path(args.json).write_text(json.dumps({
            "train_mean": round(st.mean(train_best), 1),
            "test_mean": round(st.mean(oos_returns), 1),
            "test_years": [round(r, 1) for r in oos_returns],
            "ratio_pct": round(ratio, 0),
            "chosen": chosen,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Yazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
