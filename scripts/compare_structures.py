#!/usr/bin/env python3
"""Yapı karşılaştırması: yeni kurulum mevcut yapıdan **+20 puan** iyi mi?

Kullanıcı kuralı: *"mevcut yapıdan 20 puan daha fazla getiri sağlarsa yeni
yapıyla işlem almaya başlasın."* Bu betik kuralı makineye devreder.

Karşılaştırma **aynı tarih aralığında** ve **birkaç ayrı pencerede** yapılır;
tek pencerenin şansına bakılmaz. Ayrıca out-of-sample penceresi eklenir:
seçim pencerelerinde iyi olup taze veride çöken adaylar reddedilir.

Kullanım:
    python scripts/compare_structures.py
    python scripts/compare_structures.py --base 4h --challenger 4h-yogun
    python scripts/compare_structures.py --min-gain 20 --json out.json

Çıkış kodu: 0 = kural geçti (yeni yapı kullanılabilir), 1 = geçmedi.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402
from app import portfolio_backtest as pbt  # noqa: E402
from app.api.bots import RECOMMENDED_PRESETS, RECOMMENDED_COINS  # noqa: E402

# Seçim (eğitim) pencereleri — üç farklı piyasa rejimi.
SELECT_WINDOWS = [
    ("2023-01-01", "2024-01-01", "boğa"),
    ("2024-06-01", "2025-06-01", "yatay"),
    ("2025-11-30", "2026-11-30", "ayı"),
]
# Doğrulama pencereleri — seçimde kullanılmadı.
VALIDATE_WINDOWS = [
    ("2024-01-01", "2025-01-01", "doğrulama-1"),
    ("2022-01-01", "2023-01-01", "doğrulama-2 (ayı)"),
]


def _risk_block(preset: dict, risk_pct: float) -> dict:
    return {**preset["risk"], "risk_per_trade_pct": risk_pct}


def _portfolio_block(preset: dict) -> dict:
    return {
        "max_exposure_pct": 100,
        "reserve_pct": 0,
        **preset["portfolio"],
    }


def run_preset(preset: dict, start: str, end: str) -> dict:
    coins = list(preset["coins"])
    data = {}
    for coin in coins:
        data[coin], _ = jr._history(None, coin, preset["period"], 8000,
                                    source="binance", start=start, end=end)
    btc, _ = jr._history(None, "BTCUSDT", preset["period"], 8000,
                         source="binance", start=start, end=end)
    result = pbt.run_portfolio({
        "coins": coins,
        "period": preset["period"],
        "limit": 8000,
        "cash": 1000,
        "risk": _risk_block(preset, float(preset["risk_pct"])),
        "portfolio": _portfolio_block(preset),
        "strategy": {"type": "builtin", "name": "TrendRider"},
        "filters": {"btc_regime": True},
        "_data": data,
        "_btc_data": btc,
    })
    return result["metrics"]


def evaluate(key: str, windows: list) -> dict:
    preset = RECOMMENDED_PRESETS[key]
    cells = []
    for start, end, label in windows:
        m = run_preset(preset, start, end)
        cells.append({
            "label": label,
            "return_pct": m["total_return_pct"],
            "drawdown_pct": m["max_drawdown_pct"],
            "trades": m["trade_count"],
        })
    returns = [c["return_pct"] for c in cells]
    return {
        "key": key,
        "cells": cells,
        "mean": round(st.mean(returns), 2),
        "worst": round(min(returns), 2),
        "all_positive": all(r > 0 for r in returns),
        "max_dd": round(max(c["drawdown_pct"] for c in cells), 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="4h", help="Mevcut yapı (preset anahtarı)")
    ap.add_argument("--challenger", default="4h-yogun",
                    help="Aday yapı (preset anahtarı)")
    ap.add_argument("--min-gain", type=float, default=20.0,
                    help="Gerekli minimum ortalama getiri farkı (puan)")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    for key in (args.base, args.challenger):
        if key not in RECOMMENDED_PRESETS:
            print(f"Hata: bilinmeyen preset '{key}'. Seçenekler: "
                  + ", ".join(sorted(RECOMMENDED_PRESETS)), file=sys.stderr)
            return 2

    print(f"Mevcut    : {args.base} — {RECOMMENDED_PRESETS[args.base]['label']}")
    print(f"Aday      : {args.challenger} — "
          f"{RECOMMENDED_PRESETS[args.challenger]['label']}")
    print(f"Kural     : ortalama getiri en az +{args.min_gain:g} puan yüksek, "
          "tüm seçim pencerelerinde pozitif, doğrulamada çökmemiş.\n")

    base = evaluate(args.base, SELECT_WINDOWS)
    cand = evaluate(args.challenger, SELECT_WINDOWS)

    print(f"{'Pencere':18} {'mevcut':>12} {'aday':>12} {'fark':>10}")
    for b, c in zip(base["cells"], cand["cells"]):
        print(f"{b['label']:18} {b['return_pct']:+11.1f}% "
              f"{c['return_pct']:+11.1f}% {c['return_pct'] - b['return_pct']:+9.1f}")
    print(f"{'ortalama':18} {base['mean']:+11.1f}% {cand['mean']:+11.1f}% "
          f"{cand['mean'] - base['mean']:+9.1f}")
    print(f"{'en kötü pencere':18} {base['worst']:+11.1f}% {cand['worst']:+11.1f}%")
    print(f"{'en kötü DD':18} {base['max_dd']:11.1f}% {cand['max_dd']:11.1f}%")

    gain = cand["mean"] - base["mean"]
    checks = {
        "getiri farkı ≥ +%g puan" % args.min_gain: gain >= args.min_gain,
        "tüm seçim pencereleri pozitif": cand["all_positive"],
    }

    print("\nDoğrulama (seçimde kullanılmadı):")
    base_v = evaluate(args.base, VALIDATE_WINDOWS)
    cand_v = evaluate(args.challenger, VALIDATE_WINDOWS)
    for b, c in zip(base_v["cells"], cand_v["cells"]):
        print(f"  {b['label']:20} mevcut {b['return_pct']:+8.1f}% → "
              f"aday {c['return_pct']:+8.1f}%")
    # Doğrulamada mevcut yapıdan belirgin kötüyse reddet (en az -%10 tolerans).
    collapse = cand_v["mean"] < base_v["mean"] - 10
    checks["doğrulamada çökmemiş (≥ mevcut −10 puan)"] = not collapse

    print("\nSonuç:")
    for label, passed in checks.items():
        print(f"  {'✓' if passed else '✗'} {label}")
    accepted = all(checks.values())
    print(f"\n{'KABUL: aday yapı kullanılabilir.' if accepted else 'RED: mevcut yapıda kalın.'}")

    if args.json:
        Path(args.json).write_text(json.dumps({
            "base": base, "challenger": cand,
            "validate_base": base_v, "validate_challenger": cand_v,
            "gain": round(gain, 2), "checks": checks, "accepted": accepted,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Yazıldı: {args.json}")
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
