"""Periyot karşılaştırması — AYNI TARİH ARALIĞI (mum sayısı değil).

Önceki karşılaştırma hatalıydı: 15m için 25.000 mum (~260 gün), 1h/2h/4h için
~547 gün kullanılmıştı. Bu, 15m'yi yarı sürede ölçüp yanıltıcı sonuç veriyordu.

Bu betik tüm periyotları **birebir aynı başlangıç ve bitiş tarihiyle** koşar.
Mum sayıları periyoda göre farklı olur (15m'de 4 kat fazla) — doğrusu budur,
çünkü piyasa koşulları ve fiyat hareketleri aynı olur.

Kullanım:
    python scripts/bench_periods.py --start 2024-06-01 --end 2026-06-01
    python scripts/bench_periods.py --days 365
"""

from __future__ import annotations

import argparse
import datetime as dt
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402
from app import portfolio_backtest as pbt  # noqa: E402

COINS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
         "DOGEUSDT", "ADAUSDT", "LINKUSDT"]
PERIODS = ["15m", "1h", "2h", "4h"]
MINUTES = {"15m": 15, "1h": 60, "2h": 120, "4h": 240}
ATR_TARGET = {"15m": 0.6, "1h": 1.2, "2h": 2.0, "4h": 2.5}
RISK = {
    "stop_atr": 3, "trail_atr": 5, "trail_after_pct": 5,
    "breakeven_pct": 12, "profit_exit_donchian": 10, "cooldown": 5,
    "risk_per_trade_pct": 1.5,
}


def bars_for(days: float, period: str) -> int:
    """Aynı takvim aralığındaki mum sayısı."""
    per_day = 24 * 60 / MINUTES[period]
    return int(days * per_day) + 210  # +210: EMA200 ısınma payı


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="", help="YYYY-MM-DD (boş: --days kullan)")
    ap.add_argument("--end", default="", help="YYYY-MM-DD (boş: bugün)")
    ap.add_argument("--days", type=int, default=540,
                    help="Başlangıç verilmezse: bugünden geriye kaç gün")
    ap.add_argument("--coins", default=",".join(COINS))
    ap.add_argument("--max-positions", type=int, default=4)
    ap.add_argument("--allocation", type=float, default=25.0)
    ap.add_argument("--min-conviction", type=float, default=0.6)
    args = ap.parse_args()

    # Tarih aralığını **tek kez** belirle; tüm periyotlar bunu kullanır.
    end = args.end or dt.date.today().isoformat()
    if args.start:
        start = args.start
    else:
        start = (dt.date.fromisoformat(end) - dt.timedelta(days=args.days)).isoformat()
    days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days
    print(f"Tarih aralığı: {start} → {end}  ({days} gün, TÜM periyotlar için aynı)")
    print(f"Coinler: {len(args.coins.split(','))} · pozisyon {args.max_positions} × "
          f"%{args.allocation:g} · inanç eşiği {args.min_conviction}\n")

    coins = [c.strip().upper() for c in args.coins.split(",") if c.strip()]
    header = (f"{'periyot':8} {'mum':>7} {'işlem':>6} {'sıklık':>18} "
              f"{'getiri':>9} {'DD':>7} {'kazanma':>8} {'PF':>6} {'sharpe':>7}")
    print(header)

    rows = []
    for period in PERIODS:
        limit = bars_for(days, period)
        data = {}
        for coin in coins:
            try:
                loaded, _meta = jr._history(
                    None, coin, period, limit, source="binance",
                    start=start, end=end,
                )
                data[coin] = loaded
            except Exception as exc:  # noqa: BLE001
                print(f"{period} {coin} veri hatası: {exc}")
        if not data:
            continue

        # Gerçek kapsanan aralığı doğrula (veri kısa olabilir).
        spans = []
        for d in data.values():
            if d.get("opendate"):
                spans.append((d["opendate"][0], d["opendate"][-1]))
        first = min(s[0] for s in spans)
        last = max(s[1] for s in spans)
        covered = (last - first) / 86_400_000
        bh = [(d["close"][-1] / d["close"][0] - 1) * 100 for d in data.values()]

        # BTC rejim filtresi için BTC verisi de **aynı aralıkta** olmalı.
        btc_data = None
        try:
            btc_data, _ = jr._history(
                None, "BTCUSDT", period, limit, source="binance",
                start=start, end=end,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"{period} BTC verisi alınamadı: {exc}")

        port = {
            "max_positions": args.max_positions,
            "allocation_pct": args.allocation,
            "max_exposure_pct": 100,
            "reserve_pct": 0,
            "conviction_sizing": False,
            "vol_targeting": True,
            "target_atr_pct": ATR_TARGET[period],
            "correlation_guard": True,
            "max_correlation": 0.85,
            "min_conviction": args.min_conviction,
        }
        result = pbt.run_portfolio({
            "coins": list(data.keys()), "period": period, "limit": limit,
            "cash": 1000, "risk": dict(RISK), "portfolio": port,
            "strategy": {"type": "builtin", "name": "TrendRider"},
            "filters": {"btc_regime": True},
            "_data": data, "_btc_data": btc_data,
        })
        m = result["metrics"]
        per_coin_bars = st.median([len(d["close"]) for d in data.values()])
        waits = per_coin_bars / max(m["trade_count"], 1)
        hours = waits * MINUTES[period] / 60
        print(f"{period:8} {per_coin_bars:7.0f} {m['trade_count']:6} "
              f"{hours:7.1f} sa ({hours / 24:4.1f} gün) "
              f"{m['total_return_pct']:8.1f}% {m['max_drawdown_pct']:6.1f}% "
              f"{m['win_rate']:7.1f}% {str(m['profit_factor']):>6} "
              f"{str(m['sharpe']):>7}", flush=True)
        rows.append({
            "period": period, "bars": per_coin_bars,
            "covered_days": round(covered, 1),
            "buy_hold_median": round(st.median(bh), 1),
            **m,
        })

    if rows:
        print(f"\n{'periyot':8} {'kapsanan':>10} {'al-tut medyan':>14}")
        for row in rows:
            print(f"{row['period']:8} {row['covered_days']:9.0f}g "
                  f"{row['buy_hold_median']:13.1f}%")
        best = max(rows, key=lambda r: r["total_return_pct"])
        print(f"\nEn yüksek getiri: {best['period']} ({best['total_return_pct']:+.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
