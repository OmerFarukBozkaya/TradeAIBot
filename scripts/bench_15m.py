#!/usr/bin/env python3
"""15m strateji taraması: hangi aday ayakta kalıyor?

15m'de komisyon+kayma küçük hareketleri yer. Bu betik adayları **geniş bir
coin setinde** ölçer; veri bir kez çekilip paylaşılır.

Kullanım:
    python scripts/bench_15m.py
    python scripts/bench_15m.py --bars 50000 --coins BTCUSDT,ETHUSDT
    python scripts/bench_15m.py --json out.json

Çıktı: strateji başına medyan/ortalama getiri, pozitif coin sayısı, drawdown,
işlem sayısı. Tek bir coinin şansına bakmamak için **medyan** esas alınır.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402

DEFAULT_COINS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
    "DOGEUSDT", "ADAUSDT", "LINKUSDT", "SUIUSDT", "TRXUSDT",
    "LTCUSDT", "AVAXUSDT",
]
RISK = {
    "stop_atr": 3.0, "trail_atr": 5.0, "trail_after_pct": 5.0,
    "breakeven_pct": 12.0, "profit_exit_donchian": 10, "cooldown": 5,
    "risk_per_trade_pct": 1.5,
}


def candidates() -> dict:
    """Hazır + özel 15m adayları (özel olanlar yoksa atlanır)."""
    specs = {
        "TrendRider": {"type": "builtin", "name": "TrendRider"},
        "Super_Trend": {"type": "builtin", "name": "Super_Trend"},
    }
    try:
        from app.strategies import service

        for item in service.list_custom():
            if "15m" in str(item.get("name") or "").lower():
                specs[item["name"]] = {"type": "custom", "id": item["id"]}
    except Exception:  # noqa: BLE001 - DB yoksa yalnızca hazır stratejiler
        pass
    return specs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bars", type=int, default=25000)
    ap.add_argument("--coins", default=",".join(DEFAULT_COINS))
    ap.add_argument("--risk-pct", type=float, default=1.5)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    coins = [c.strip().upper() for c in args.coins.split(",") if c.strip()]
    risk = {**RISK, "risk_per_trade_pct": args.risk_pct}

    print(f"Veri çekiliyor ({len(coins)} coin × {args.bars} mum)…", flush=True)
    data = {}
    for coin in coins:
        try:
            data[coin], _ = jr._history(None, coin, "15m", args.bars)
        except Exception as exc:  # noqa: BLE001
            print(f"  {coin}: HATA {exc}", flush=True)
    if not data:
        print("Hata: veri alınamadı", file=sys.stderr)
        return 2

    # Al-tut referansı: stratejinin neyi geçmesi gerektiğini gösterir.
    bh = [(d["close"][-1] / d["close"][0] - 1) * 100 for d in data.values()]
    print(f"\nAl-tut medyan: {st.median(bh):+.1f}% "
          f"(en iyi {max(bh):+.1f}% / en kötü {min(bh):+.1f}%)\n")

    rows = []
    print(f"{'Strateji':24} {'medyan':>9} {'ort':>9} {'pozitif':>8} "
          f"{'DD':>7} {'işlem':>6} {'kazanma':>8}")
    for label, spec in candidates().items():
        t0 = time.time()
        per = []
        for coin, d in data.items():
            try:
                m = jr.run_backtest({
                    "strategy": spec, "coin": coin, "period": "15m",
                    "cash": 100.0, "limit": args.bars, "risk": dict(risk),
                    "asset_class": "crypto", "_data": d,
                })["metrics"]
            except Exception as exc:  # noqa: BLE001
                print(f"  {label} {coin} HATA {str(exc)[:60]}", flush=True)
                continue
            per.append({
                "coin": coin,
                "return_pct": round(float(m["total_return_pct"]), 1),
                "drawdown_pct": round(float(m["max_drawdown_pct"]), 1),
                "trades": int(m["trade_count"]),
                "win_rate": round(float(m["win_rate"] or 0), 1),
            })
        if not per:
            continue
        rets = [p["return_pct"] for p in per]
        row = {
            "strategy": label,
            "median": round(st.median(rets), 1),
            "mean": round(st.mean(rets), 1),
            "positive": sum(1 for r in rets if r > 0),
            "count": len(rets),
            "drawdown": round(st.mean([p["drawdown_pct"] for p in per]), 1),
            "trades": round(st.mean([p["trades"] for p in per]), 0),
            "win_rate": round(st.mean([p["win_rate"] for p in per]), 1),
            "per_coin": per,
        }
        rows.append(row)
        print(f"{label[:24]:24} {row['median']:8.1f}% {row['mean']:8.1f}% "
              f"{row['positive']:4}/{row['count']:<3} {row['drawdown']:6.1f}% "
              f"{row['trades']:6.0f} {row['win_rate']:7.1f}%  ({time.time()-t0:.0f}s)",
              flush=True)

    best = max(rows, key=lambda r: r["median"]) if rows else None
    if best:
        verdict = "POZİTİF" if best["median"] > 0 else "NEGATİF"
        print(f"\nEn iyi aday: {best['strategy']} · medyan {best['median']:+.1f}% "
              f"→ {verdict}")
        if best["median"] <= 0:
            print("15m bu maliyetlerle kârlı değil. Bkz. docs/STRATEGY_15M.md")

    if args.json:
        Path(args.json).write_text(
            json.dumps({"bars": args.bars, "buy_hold_median": round(st.median(bh), 1),
                        "rows": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Yazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
