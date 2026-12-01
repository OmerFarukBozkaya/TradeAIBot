#!/usr/bin/env python3
"""Monte Carlo dayanıklılık testi.

Tek bir backtest eğrisi "iyi şans" olabilir. Bu betik işlemleri yerine
koyarak (bootstrap) binlerce alternatif sıra üretir ve şu soruları yanıtlar:

* En kötü %5 senaryoda drawdown ne olur?
* Hesabın yarısını kaybetme (ruin) olasılığı nedir?
* Aynı ortalama getiriyle ne kadar farklı yol mümkün?

Kullanım:
    python scripts/monte_carlo.py --coin BTCUSDT
    python scripts/monte_carlo.py --coin SOLUSDT --runs 5000 --bars 12000
    python scripts/monte_carlo.py --from-json trades.json   # hazır işlem listesi

Risk yüzdesi sabit olduğundan her işlem **R cinsinden** modellenir:
kayıp = -1R, kazanç = (getiri / stop mesafesi). Bu, canlı motordaki
`risk_per_trade_pct` davranışıyla aynı varsayımdır.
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

DEFAULT_RISK = {
    "stop_atr": 3, "trail_atr": 6, "trail_after_pct": 10,
    "breakeven_pct": 20, "profit_exit_donchian": 10, "cooldown": 5,
    "risk_per_trade_pct": 1.0,  # 1R = %1 özkaynak (ölçek bağımsız)
}


def load_trades_from_backtest(coin: str, period: str, bars: int) -> list[float]:
    result = jr.run_backtest({
        "strategy": {"type": "builtin", "name": "TrendRider"},
        "coin": coin, "period": period, "cash": 100.0, "limit": bars,
        "risk": dict(DEFAULT_RISK), "source": "binance", "asset_class": "crypto",
        "filters": {"btc_regime": True},
    })
    return [float(t.get("pnl_pct") or 0.0) for t in (result.get("trades") or [])]


def simulate(returns_r: list[float], runs: int, risk_pct: float, seed: int = 42):
    """İşlemleri bootstrap ile yeniden sıralayıp equity eğrileri üretir."""
    rng = random.Random(seed)
    n = len(returns_r)
    finals, max_dds = [], []
    for _ in range(runs):
        equity = 1.0
        peak = 1.0
        worst = 0.0
        for _ in range(n):
            r = returns_r[rng.randrange(n)]
            equity *= 1.0 + r * risk_pct / 100.0
            if equity <= 0:
                equity = 0.0
                break
            peak = max(peak, equity)
            worst = min(worst, equity / peak - 1.0)
        finals.append(equity)
        max_dds.append(-worst * 100.0)
    return finals, max_dds


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1)))))
    return ordered[index]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--coin", default="BTCUSDT")
    ap.add_argument("--period", default="4h")
    ap.add_argument("--bars", type=int, default=12000)
    ap.add_argument("--runs", type=int, default=2000)
    ap.add_argument("--risk", type=float, default=1.0,
                    help="İşlem başına risk %% (1R = bu yüzde)")
    ap.add_argument("--from-json", default="",
                    help="Hazır işlem listesi (JSON: [{pnl_pct}, ...])")
    args = ap.parse_args()

    if args.from_json:
        payload = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        pnls = [float(item.get("pnl_pct", item)) for item in payload]
    else:
        print(f"{args.coin} {args.period} {args.bars} mum verisi çekiliyor...", flush=True)
        pnls = load_trades_from_backtest(args.coin, args.period, args.bars)
    if len(pnls) < 10:
        print("Hata: en az 10 işlem gerekli", file=sys.stderr)
        return 2

    # R'ye çevir: kayıplar ~ -1R, kazançlar kaybın katı.
    losses = [p for p in pnls if p < 0]
    avg_loss = abs(st.mean(losses)) if losses else 1.0
    returns_r = [p / avg_loss for p in pnls]
    wins = [r for r in returns_r if r > 0]
    print(f"\n{len(returns_r)} işlem · kazanma %{len(wins) / len(returns_r) * 100:.1f} · "
          f"ortalama R {st.mean(returns_r):+.2f} · en iyi {max(returns_r):.1f}R · "
          f"en kötü {min(returns_r):.1f}R")

    finals, dds = simulate(returns_r, args.runs, args.risk)
    ruined = sum(1 for f in finals if f <= 0.5) / len(finals) * 100
    losing = sum(1 for f in finals if f < 1.0) / len(finals) * 100

    print(f"\n{args.runs} simülasyon (işlem riski %{args.risk:g}):")
    print(f"  Bitiş çarpanı  : medyan {st.median(finals):.2f}× · "
          f"%5'lik {percentile(finals, 5):.2f}× · %95'lik {percentile(finals, 95):.2f}×")
    print(f"  Maks. düşüş    : medyan %{st.median(dds):.1f} · "
          f"%95'lik %{percentile(dds, 95):.1f} · en kötü %{max(dds):.1f}")
    print(f"  Zararla biten  : %{losing:.1f}")
    print(f"  Yarısını kaybetme (ruin): %{ruined:.2f}")

    verdict = "SAĞLAM" if percentile(dds, 95) < 45 and ruined < 1 else "RİSKLİ"
    print(f"\nDeğerlendirme: {verdict} "
          f"(%95 drawdown < %45 ve ruin < %1 olmalı)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
