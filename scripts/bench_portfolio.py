"""Portföy (dinamik dağıtım) backtest karşılaştırması.

Üç kurulum aynı veri, komisyon ve kaymayla ölçülür:

1. **8 ayrı bot** (sermayenin 1/8'i her coinde, risk %4) — mevcut öneri.
2. **Tek portföy botu**, aynı 8 coin, fırsat başına özkaynak %25, 4 pozisyon.
3. **Tek portföy botu**, geniş evren, aynı ayarlar.

Kullanım:
    python scripts/bench_portfolio.py --bars 12000
    python scripts/bench_portfolio.py --bars 12000 --coins-file universe_4h.json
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
from app import portfolio_backtest as pbt  # noqa: E402

NARROW = [
    "BTCUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
    "SUIUSDT", "ENAUSDT", "WLDUSDT", "PEPEUSDT",
]
RISK = {
    "stop_atr": 3, "trail_atr": 6, "trail_after_pct": 10,
    "breakeven_pct": 20, "profit_exit_donchian": 10, "cooldown": 5,
    "risk_per_trade_pct": 4.0,
}


def independent(coins, bars, cash_each) -> dict:
    """Her coin bağımsız (8 ayrı bot) — portföy sonuçlarının toplamı."""
    rets, dds = [], []
    for coin in coins:
        res = jr.run_backtest({
            "strategy": {"type": "builtin", "name": "TrendRider"},
            "coin": coin, "period": "4h", "cash": cash_each, "limit": bars,
            "risk": dict(RISK), "source": "binance", "asset_class": "crypto",
        })
        m = res["metrics"]
        rets.append((coin, float(m["total_return_pct"]), float(m["max_drawdown_pct"])))
    total_return = st.mean(r[1] for r in rets)
    return {
        "label": "8 ayrı bot (her coin bağımsız)",
        "return_pct": round(total_return, 1),
        "median": round(st.median([r[1] for r in rets]), 1),
        "worst": round(min(r[1] for r in rets), 1),
        "dd": round(st.mean([r[2] for r in rets]), 1),
        "per_coin": [(r[0], round(r[1], 1)) for r in rets],
    }


def portfolio(coins, bars, cash, allocation, max_positions, mirror) -> dict:
    t0 = time.time()
    result = pbt.run_portfolio({
        "coins": coins,
        "period": "4h",
        "limit": bars,
        "cash": cash,
        "risk": {**RISK, "risk_per_trade_pct": 4.0},
        "portfolio": {
            "max_positions": max_positions,
            "allocation_pct": allocation,
            "max_exposure_pct": mirror,
            "reserve_pct": 0,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "min_conviction": 0.45,
            "min_rr": 0,
        },
        "strategy": {"type": "builtin", "name": "TrendRider"},
    })
    m = result["metrics"]
    trades = result["trades"]
    conv_hi = [t["pnl_pct"] for t in trades if (t.get("conviction") or 0) >= 0.6]
    conv_lo = [t["pnl_pct"] for t in trades if (t.get("conviction") or 0) < 0.6]
    return {
        "label": f"Portföy · {len(coins)} coin · %{allocation}/işlem · {max_positions} poz",
        "return_pct": m["total_return_pct"],
        "dd": m["max_drawdown_pct"],
        "trades": m["trade_count"],
        "win": m["win_rate"],
        "pf": m["profit_factor"],
        "sharpe": m["sharpe"],
        "avg_trade": m["avg_trade_pct"],
        "high_conviction": (round(st.mean(conv_hi), 2), len(conv_hi)) if conv_hi else None,
        "low_conviction": (round(st.mean(conv_lo), 2), len(conv_lo)) if conv_lo else None,
        "seconds": round(time.time() - t0, 0),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bars", type=int, default=12000)
    ap.add_argument("--cash", type=float, default=1000.0)
    ap.add_argument("--allocation", type=float, default=16.0,
                    help="İşlem başına özkaynak yüzdesi")
    ap.add_argument("--max-positions", type=int, default=6)
    ap.add_argument("--coins-file", default="", help="Geniş evren JSON (scan_universe)")
    ap.add_argument("--json", default="", help="Sonuçları dosyaya yaz")
    args = ap.parse_args()

    wide = NARROW
    if args.coins_file and Path(args.coins_file).exists():
        rows = json.loads(Path(args.coins_file).read_text(encoding="utf-8"))
        wide = [row["symbol"] for row in rows]
    wide = [c for c in wide if c != "BTCUSDT"][:20]

    rows = []
    print(f"Veri: 4h · {args.bars} mum · sermaye {args.cash:g}\n")

    narrow_independent = independent(NARROW, args.bars, args.cash / len(NARROW))
    rows.append(narrow_independent)
    print(f"{narrow_independent['label']:46} getiri {narrow_independent['return_pct']:7.1f}%  "
          f"dd {narrow_independent['dd']:5.1f}%", flush=True)

    for label, coins in (("dar (8 coin)", NARROW), ("geniş evren", wide)):
        row = portfolio(coins, args.bars, args.cash, args.allocation, args.max_positions, 100)
        row["label"] = f"Portföy · {label} · %{args.allocation:g}/işlem · {args.max_positions} poz"
        rows.append(row)
        print(f"{row['label']:46} getiri {row['return_pct']:7.1f}%  "
              f"dd {row['dd']:5.1f}%  işlem {row['trades']:3}  kazanma {row['win']:4.1f}%  "
              f"pf {row['pf']}  sharpe {row['sharpe']}  ({row['seconds']:.0f}s)", flush=True)
        if row["high_conviction"]:
            print(f"{'':46} yüksek inanç ort. {row['high_conviction'][0]}% "
                  f"({row['high_conviction'][1]} işlem) · düşük inanç "
                  f"{row['low_conviction'][0] if row['low_conviction'] else '—'}% "
                  f"({row['low_conviction'][1] if row['low_conviction'] else 0} işlem)",
                  flush=True)

    if args.json:
        Path(args.json).write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nYazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
