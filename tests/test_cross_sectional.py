"""Yatay kesit momentum ve mutlak momentum filtresi."""

from __future__ import annotations

import pytest

from app import portfolio as pf
from app import portfolio_backtest as pbt


def _series(prices):
    return {
        "opendate": [i * 14_400_000 for i in range(len(prices))],
        "open": prices,
        "high": [p * 1.01 for p in prices],
        "low": [p * 0.99 for p in prices],
        "close": prices,
        "volume_usdt": [1_000_000.0] * len(prices),
    }


class OneEntry:
    """Tek mumda giriş sinyali (test için)."""

    id = "one"
    version = 1
    warmup = 210

    def __init__(self):
        self._signals = []

    def prepare(self, data):
        n = len(data["close"])
        self._signals = [None] * n
        self._signals[220] = "BUY"

    def evaluate_at(self, data, idx, detail=False):
        sig = self._signals[idx] if idx < len(self._signals) else False
        return {"strategy_id": self.id, "version": 1, "candle_index": idx,
                "candle_time": data["opendate"][idx],
                "buy": sig == "BUY", "sell": sig == "SELL",
                "buy_detail": None, "sell_detail": None,
                "warmup_ok": idx >= self.warmup}


def _run(portfolio_over, datasets):
    pbt.build_evaluator = lambda spec, allow_archived=False: OneEntry()
    try:
        btc = list(datasets.values())[0]
        return pbt.run_portfolio({
            "coins": list(datasets.keys()), "period": "4h",
            "limit": len(btc["close"]), "cash": 1000,
            "risk": {"stop_atr": 3, "trail_atr": 100, "trail_after_pct": 0,
                     "breakeven_pct": 0, "profit_exit_donchian": 0,
                     "cooldown": 0, "risk_per_trade_pct": 0},
            "portfolio": {"max_positions": 3, "allocation_pct": 30,
                          "max_exposure_pct": 100, "reserve_pct": 0,
                          "conviction_sizing": False, "vol_targeting": False,
                          "correlation_guard": False, "min_conviction": 0,
                          **portfolio_over},
            "strategy": {"type": "builtin", "name": "X"},
            "filters": {"btc_regime": False},
            "_data": datasets, "_btc_data": btc,
        })
    finally:
        from app.strategies.service import build_evaluator as real

        pbt.build_evaluator = real


def test_cross_sectional_limits_entries():
    """CS top 1 → yalnızca en güçlü momentumlu coin açılır."""
    # Yükseliş **girişten önce** başlamalı ki momentum sıralaması anlamlı olsun.
    strong = [100.0 + i * 0.3 for i in range(230)]
    weak = [100.0 + i * 0.02 for i in range(230)]
    datasets = {"AAAUSDT": _series(weak), "BBBUSDT": _series(strong)}
    result = _run({"cross_sectional_top": 1,
                   "cross_sectional_lookback": 30}, datasets)
    opened = {t["coin"] for t in result["trades"]}
    assert opened == {"BBBUSDT"}, f"beklenmeyen coinler: {opened}"


def test_cross_sectional_disabled_allows_all():
    strong = [100.0 + i * 0.3 for i in range(230)]
    weak = [100.0 + i * 0.02 for i in range(230)]
    datasets = {"AAAUSDT": _series(weak), "BBBUSDT": _series(strong)}
    result = _run({}, datasets)
    opened = {t["coin"] for t in result["trades"]}
    assert len(opened) == 2


def test_momentum_filter_blocks_falling_coin():
    """Düşen coinde momentum filtresi girişi engellemeli."""
    falling = [100.0 - i * 0.1 for i in range(230)]
    result = _run({"momentum_lookback": 20, "momentum_min_pct": 0},
                  {"AAAUSDT": _series(falling)})
    assert result["metrics"]["trade_count"] == 0


def test_momentum_filter_allows_rising_coin():
    rising = [100.0 + i * 0.2 for i in range(230)]
    result = _run({"momentum_lookback": 20, "momentum_min_pct": 0},
                  {"AAAUSDT": _series(rising)})
    assert result["metrics"]["trade_count"] > 0


def test_momentum_config_sanitized():
    cfg = pf.portfolio_config({
        "momentum_lookback": 9999, "cross_sectional_top": 999,
        "cross_sectional_lookback": 1, "momentum_min_pct": -9999,
    })
    assert cfg["momentum_lookback"] == 500
    assert cfg["cross_sectional_top"] == 50
    assert cfg["cross_sectional_lookback"] == 5
    assert cfg["momentum_min_pct"] == -100.0


def test_momentum_defaults_off():
    cfg = pf.portfolio_config({})
    assert cfg["cross_sectional_top"] == 0
    assert cfg["momentum_lookback"] == 0
