#!/usr/bin/env python3
"""Walk-forward doğrulama.

Tek pencereye bakıp parametre seçmek **overfit** üretir. Walk-forward şunu
yapar:

1. Geçmişi ardışık pencerelere böler.
2. Her pencerede küçük bir parametre ızgarasını **eğitim** kısmında dener.
3. En iyi ayarı **sonraki** (görülmemiş) dönemde test eder.
4. Test sonuçlarını birleştirir: "seçim gerçekten işe yarıyor mu?"

Kullanım:
    python scripts/walk_forward.py
    python scripts/walk_forward.py --coins BTCUSDT,SOLUSDT --folds 4
    python scripts/walk_forward.py --bars 12000 --train 0.7

Çıktı: her kat için eğitim/test getirisi, seçilen ayar ve tutarlılık.
Sağlıklı bir sistemde test getirileri eğitimin çok altında ama **pozitif**
kalır; testte negatife dönen katlar overfit işaretidir.
"""

from __future__ import annotations

import argparse
import itertools
import statistics as st
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import job_runner as jr  # noqa: E402

DEFAULT_COINS = ["BTCUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "ENAUSDT"]

GRID = {
    "stop_atr": [2.5, 3.0],
    "trail_atr": [5.0, 6.0],
    "trail_after_pct": [8.0, 10.0],
    "breakeven_pct": [15.0, 20.0],
}


def run(coin: str, bars: int, risk: dict, end_ms: int | None = None) -> dict:
    """``end_ms`` verilirse backtest o ana kadar olan ``bars`` mumu kullanır."""
    result = jr.run_backtest({
        "strategy": {"type": "builtin", "name": "TrendRider"},
        "coin": coin, "period": "4h", "cash": 100.0, "limit": bars,
        "risk": dict(risk), "source": "binance", "asset_class": "crypto",
        "filters": {"btc_regime": True},
        "end": end_ms,
    })
    return result["metrics"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--coins", default=",".join(DEFAULT_COINS))
    ap.add_argument("--bars", type=int, default=12000)
    ap.add_argument("--folds", type=int, default=4)
    ap.add_argument("--train", type=float, default=0.7,
                    help="Her katın eğitim oranı (0.7 = yüzde 70 eğitim)")
    ap.add_argument("--risk-pct", type=float, default=4.0)
    args = ap.parse_args()

    coins = [c.strip().upper() for c in args.coins.split(",") if c.strip()]
    folds = max(1, args.folds)
    base = {
        "profit_exit_donchian": 10, "cooldown": 5,
        "risk_per_trade_pct": args.risk_pct,
    }

    # Kat başına toplam mum = eğitim + test. Katlar geriye doğru kaydırılır:
    # en yeni kat şimdiki zamanda biter, sonrakiler geçmişe gider. Böylece her
    # test penceresi eğitimden **sonra** gelen, görülmemiş veridir.
    fold_bars = max(400, args.bars // folds)
    train_bars = int(fold_bars * args.train)
    test_bars = fold_bars - train_bars
    if train_bars < 300 or test_bars < 100:
        print("Hata: --bars/--folds çok küçük (eğitim ≥300, test ≥100 mum)",
              file=sys.stderr)
        return 2

    combos = list(itertools.product(*GRID.values()))
    keys = list(GRID.keys())
    step_ms = fold_bars * 14_400_000
    now_ms = int(time.time() * 1000)
    print(f"{len(coins)} coin · {folds} kat · eğitim {train_bars} / test {test_bars} mum · "
          f"{len(combos)} parametre kombinasyonu\n")

    train_returns, test_returns, chosen = [], [], []
    for fold in range(folds):
        # Bu katın penceresi (geriye doğru).
        window_end = now_ms - fold * step_ms
        train_end = window_end - test_bars * 14_400_000

        best_score = None
        best = None
        for values in combos:
            risk = {**base, **dict(zip(keys, values))}
            scores = [
                run(coin, train_bars, risk, end_ms=train_end)["total_return_pct"]
                for coin in coins
            ]
            score = st.median(scores)
            if best_score is None or score > best_score:
                best_score, best = score, risk

        # Seçilen ayar, eğitimin **hemen ardından** gelen test penceresinde.
        test_scores = [
            run(coin, test_bars, best, end_ms=window_end)["total_return_pct"]
            for coin in coins
        ]
        train_returns.append(best_score)
        test_returns.append(st.median(test_scores))
        chosen.append({k: best[k] for k in keys})
        print(f"kat {fold + 1}: eğitim medyan {best_score:7.1f}%  →  test medyan "
              f"{st.median(test_scores):7.1f}%   {chosen[-1]}", flush=True)

    ratio = (
        st.mean(test_returns) / st.mean(train_returns)
        if train_returns and st.mean(train_returns) > 0
        else 0.0
    )
    positive = sum(1 for r in test_returns if r > 0)
    print(f"\nEğitim ortalaması : {st.mean(train_returns):+.1f}%")
    print(f"Test ortalaması   : {st.mean(test_returns):+.1f}%")
    print(f"Test/eğitim oranı : {ratio:.0%}  (sağlıklı: %40–%80)")
    print(f"Pozitif test katı : {positive}/{len(test_returns)}")
    distinct = len({str(item) for item in chosen})
    print(f"Farklı seçilen ayar: {distinct}/{len(chosen)} "
          f"({'kararlı' if distinct <= 2 else 'oynak — parametreler kararsız'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
