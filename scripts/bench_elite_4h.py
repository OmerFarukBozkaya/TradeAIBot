#!/usr/bin/env python3
"""Kabul edilen 4h Seçkin yapısını yıllık olarak yeniden ölçer.

Panelin "4h Seçkin → Tek portföy botu" ayarının **birebir** CLI karşılığı:
16 coin, TrendRider, Donchian 30, 12 pozisyon × %12, BTC rejim filtresi.

Kullanım
--------
    python scripts/bench_elite_4h.py                  # 2022-2025
    python scripts/bench_elite_4h.py --years 2024 2025
    python scripts/bench_elite_4h.py --risk 2         # daha düşük risk
    python scripts/bench_elite_4h.py --risk 2 --json r2.json
    python scripts/bench_elite_4h.py --standalone     # her coin ayrı bot

Notlar
------
* Veri her çalıştırmada Binance'ten çekilir (yerel mum önbelleği yok);
  4 yıl × 16 coin yaklaşık 15-25 dakika sürer.
* `--standalone` panelin "Her coin ayrı bot" kurulumunu taklit eder:
  sermaye coinlere bölünür, her coin kendi botunda işlem görür.
* Çıktıdaki `DD` gerçekleşen en kötü düşüştür; planlamada bunu esas al.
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
from scripts.walk_forward_portfolio import (  # noqa: E402
    BASE_PORT,
    BASE_RISK,
    ELITE,
    YEARS,
)

# Walk-forward ızgarası bu üç değeri değiştirir; kabul edilen sabit yapı:
ACCEPTED_RISK = {
    **BASE_RISK,
    "trail_atr": 6,
    "breakeven_pct": 20,
    "profit_exit_donchian": 30,
}
ACCEPTED_PORT = {**BASE_PORT, "max_positions": 12}


def _load(coins, start, end):
    data, failed = {}, []
    for coin in coins:
        try:
            data[coin], _ = jr._history(
                None, coin, "4h", 8000, source="binance", start=start, end=end
            )
        except Exception:  # noqa: BLE001 - bir coin düşerse ölçüm devam eder
            failed.append(coin)
    btc, _ = jr._history(
        None, "BTCUSDT", "4h", 8000, source="binance", start=start, end=end
    )
    return data, btc, failed


def _spec(name: str):
    """CLI strateji adı → motor referansı (hazır veya özel kimlik)."""
    if name.startswith("custom_"):
        return {"type": "custom", "id": name}
    return {"type": "builtin", "name": name}


def portfolio(data, btc, risk_pct, positions, allocation, btc_regime,
              strategy="TrendRider"):
    return pbt.run_portfolio({
        "coins": list(data.keys()), "period": "4h", "limit": 8000,
        "cash": 1000,
        "risk": {**ACCEPTED_RISK, "risk_per_trade_pct": risk_pct},
        "portfolio": {**ACCEPTED_PORT, "max_positions": positions,
                      "allocation_pct": allocation},
        "strategy": _spec(strategy),
        "filters": {"btc_regime": btc_regime},
        "_data": data, "_btc_data": btc,
    })["metrics"]


def standalone(data, btc, risk_pct, btc_regime, strategy="TrendRider"):
    """Panelin 'her coin ayrı bot' kurulumu: eşit bölünmüş sermaye."""
    cash_each = 1000.0 / max(1, len(data))
    returns, dds = [], []
    for coin, series in data.items():
        res = jr.run_backtest({
            "strategy": _spec(strategy),
            "coin": coin, "period": "4h", "cash": cash_each, "limit": 8000,
            "risk": {**ACCEPTED_RISK, "risk_per_trade_pct": risk_pct},
            "filters": {"btc_regime": btc_regime},
            "source": "binance", "asset_class": "crypto",
            "_data": series, "_btc_data": btc,
        })
        metrics = res["metrics"]
        returns.append(float(metrics["total_return_pct"]))
        dds.append(float(metrics["max_drawdown_pct"]))
    return {
        "total_return_pct": st.mean(returns),
        "max_drawdown_pct": max(dds),
        "trade_count": 0,
        "avg_exposure_pct": 0.0,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--years", nargs="*", default=None,
                    help="Ölçülecek yıllar (varsayılan: hepsi)")
    ap.add_argument("--risk", type=float,
                    default=ACCEPTED_RISK["risk_per_trade_pct"],
                    help="İşlem başına risk %% (kabul edilen: 5)")
    ap.add_argument("--positions", type=int,
                    default=ACCEPTED_PORT["max_positions"])
    ap.add_argument("--allocation", type=float,
                    default=ACCEPTED_PORT["allocation_pct"])
    ap.add_argument("--standalone", action="store_true",
                    help="Her coin ayrı bot (portföy yerine)")
    ap.add_argument("--no-btc-regime", action="store_true")
    ap.add_argument("--strategy", default="TrendRider",
                    help="Hazır strateji adı veya custom_ kimliği")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    years = [y for y in YEARS if not args.years or y[2] in args.years]
    if not years:
        print("Bilinmeyen yıl. Seçenekler: " + ", ".join(y[2] for y in YEARS))
        return 2

    print(f"Yapı: {args.strategy} · Donchian 30 · "
          f"{'her coin ayrı bot' if args.standalone else f'{args.positions} poz × %{args.allocation:g}'}"
          f" · risk %{args.risk:g} · BTC rejim "
          f"{'kapalı' if args.no_btc_regime else 'açık'}\n", flush=True)

    rows = []
    for start, end, label in years:
        print(f"Veri: {start} → {end} ({label})", flush=True)
        data, btc, failed = _load(ELITE, start, end)
        if failed:
            print(f"  atlanan coin: {', '.join(failed)}", flush=True)
        if not data:
            print("  veri yok, atlandı", flush=True)
            continue
        try:
            if args.standalone:
                m = standalone(data, btc, args.risk, not args.no_btc_regime,
                               args.strategy)
            else:
                m = portfolio(data, btc, args.risk, args.positions,
                              args.allocation, not args.no_btc_regime,
                              args.strategy)
        except Exception as exc:  # noqa: BLE001
            print(f"  hata: {exc}", flush=True)
            continue
        row = {
            "year": label,
            "coins": len(data),
            "return_pct": round(float(m["total_return_pct"]), 1),
            "max_dd_pct": round(float(m["max_drawdown_pct"]), 1),
            "trades": int(m.get("trade_count") or 0),
            "exposure_pct": round(float(m.get("avg_exposure_pct") or 0), 1),
        }
        rows.append(row)
        print(f"  {row['return_pct']:+7.1f}%  DD {row['max_dd_pct']:5.1f}%  "
              f"{row['trades']:4d} işlem  yatırımda %{row['exposure_pct']:.0f}",
              flush=True)

    if not rows:
        print("\nÖlçüm üretilemedi.")
        return 1

    mean = st.mean(r["return_pct"] for r in rows)
    worst = min(r["return_pct"] for r in rows)
    print(f"\nOrtalama : {mean:+.1f}%")
    print(f"En kötü  : {worst:+.1f}%")
    print(f"Maks. DD : {max(r['max_dd_pct'] for r in rows):.1f}%")
    print(f"Pozitif  : {sum(1 for r in rows if r['return_pct'] > 0)}/{len(rows)}")

    if args.json:
        payload = {"structure": {
            "strategy": args.strategy, "profit_exit_donchian": 30,
            "risk_pct": args.risk, "positions": args.positions,
            "allocation_pct": args.allocation, "portfolio": not args.standalone,
            "btc_regime": not args.no_btc_regime,
        }, "rows": rows, "mean_pct": round(mean, 1), "worst_pct": round(worst, 1)}
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        print(f"Yazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


