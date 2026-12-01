"""Pyramiding: kazanan pozisyona kademeli ekleme."""

from __future__ import annotations

import pytest

from app import portfolio as pf
from app import portfolio_backtest as pbt


DATA = {"opendate": [], "open": [], "high": [], "low": [], "close": []}
N = 500


def _series(prices):
    """Verilen fiyat yolundan OHLCV üretir."""
    return {
        "opendate": [i * 14_400_000 for i in range(len(prices))],
        "open": prices,
        "high": [p * 1.005 for p in prices],
        "low": [p * 0.995 for p in prices],
        "close": prices,
        "volume_usdt": [1_000_000.0] * len(prices),
    }


class AlwaysBuy:
    """İlk mumdan sonra hep BUY, hiç SELL yok (trend testi)."""

    id = "buy"
    version = 1
    warmup = 210

    def prepare(self, data):
        n = len(data["close"])
        self._signals = [None] * n
        for i in range(self.warmup, n):
            self._signals[i] = "BUY"

    def evaluate_at(self, data, idx, detail=False):
        sig = self._signals[idx] if idx < len(self._signals) else False
        return {
            "strategy_id": self.id, "version": 1, "candle_index": idx,
            "candle_time": data["opendate"][idx],
            "buy": sig == "BUY" and idx > 0 and self._signals[idx - 1] != "BUY",
            "sell": False, "buy_detail": None, "sell_detail": None,
            "warmup_ok": idx >= self.warmup,
        }


def _run(portfolio_over, prices):
    """Tek coin, sabit yükselen fiyat; pyramiding açık/kapalı."""
    data = _series(prices)
    btc = _series(prices)
    pbt.build_evaluator = lambda spec, allow_archived=False: AlwaysBuy()
    try:
        return pbt.run_portfolio({
            "coins": ["TESTUSDT"], "period": "4h", "limit": len(prices),
            "cash": 1000,
            "risk": {"stop_atr": 3, "trail_atr": 100,  # çıkış yok
                     "trail_after_pct": 0, "breakeven_pct": 0,
                     "profit_exit_donchian": 0, "cooldown": 0,
                     "risk_per_trade_pct": 0},
            "portfolio": {
                "max_positions": 1, "allocation_pct": 20,
                "max_exposure_pct": 100, "reserve_pct": 0,
                "conviction_sizing": False, "vol_targeting": False,
                "correlation_guard": False, "min_conviction": 0,
                **portfolio_over,
            },
            "strategy": {"type": "builtin", "name": "X"},
            "filters": {"btc_regime": False},
            "_data": {"TESTUSDT": data},
            "_btc_data": btc,
        })
    finally:
        from app.strategies.service import build_evaluator as real

        pbt.build_evaluator = real


def test_pyramiding_adds_to_winner():
    """Yükselen trendde pyramiding daha büyük pozisyon açar."""
    prices = [100.0 + i * 0.5 for i in range(N)]
    without = _run({}, prices)
    with_pyr = _run({"pyramid_atr": 2.0, "pyramid_max": 2,
                     "pyramid_fraction": 0.5}, prices)
    assert with_pyr["metrics"]["total_return_pct"] >= \
        without["metrics"]["total_return_pct"]
    # Pyramiding daha fazla sermaye kullandığı için exposure artmalı.
    assert with_pyr["metrics"]["avg_exposure_pct"] >= \
        without["metrics"]["avg_exposure_pct"]


def test_pyramiding_not_triggered_without_profit():
    """Yatay/düşen piyasada ekleme yapılmamalı (zarar büyümesin)."""
    prices = [100.0 - i * 0.1 for i in range(N)]
    without = _run({}, prices)
    with_pyr = _run({"pyramid_atr": 2.0, "pyramid_max": 3,
                     "pyramid_fraction": 0.5}, prices)
    assert with_pyr["metrics"]["total_return_pct"] == pytest.approx(
        without["metrics"]["total_return_pct"], abs=0.5
    )


def test_pyramid_config_is_sanitized():
    cfg = pf.portfolio_config({"pyramid_atr": 500, "pyramid_max": 999,
                               "pyramid_fraction": 99})
    assert cfg["pyramid_atr"] == 50.0
    assert cfg["pyramid_max"] == 10
    assert cfg["pyramid_fraction"] == 2.0


def test_pyramid_defaults_are_off():
    cfg = pf.portfolio_config({})
    assert cfg["pyramid_atr"] == 0.0
    assert cfg["pyramid_max"] == 0


def test_pyramid_never_exceeds_cash():
    """Pyramiding nakdi aşmamalı."""
    prices = [100.0 + i * 1.0 for i in range(N)]
    result = _run({"pyramid_atr": 1.0, "pyramid_max": 10,
                   "pyramid_fraction": 2.0}, prices)
    assert result["metrics"]["final_cash"] >= 0
