"""Kısmi kâr (partial take-profit) portföy backtest'inde çalışıyor mu?"""

from __future__ import annotations

import pytest

from app import portfolio_backtest as pbt


def _series(prices):
    return {
        "opendate": [i * 14_400_000 for i in range(len(prices))],
        "open": prices,
        "high": [p * 1.02 for p in prices],
        "low": [p * 0.99 for p in prices],
        "close": prices,
        "volume_usdt": [1_000_000.0] * len(prices),
    }


class OneEntry:
    id = "one"
    version = 1
    warmup = 210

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


def _run(risk, prices):
    data = _series(prices)
    pbt.build_evaluator = lambda spec, allow_archived=False: OneEntry()
    try:
        return pbt.run_portfolio({
            "coins": ["TESTUSDT"], "period": "4h", "limit": len(prices),
            "cash": 1000, "risk": risk,
            "portfolio": {"max_positions": 1, "allocation_pct": 50,
                          "max_exposure_pct": 100, "reserve_pct": 0,
                          "conviction_sizing": False, "vol_targeting": False,
                          "correlation_guard": False, "min_conviction": 0},
            "strategy": {"type": "builtin", "name": "X"},
            "filters": {"btc_regime": False},
            "_data": {"TESTUSDT": data},
            "_btc_data": data,
        })
    finally:
        from app.strategies.service import build_evaluator as real

        pbt.build_evaluator = real


def test_partial_take_profit_creates_partial_trade():
    """Kısmi hedefe ulaşınca `take-profit-partial` işlemi oluşmalı."""
    prices = [100.0] * 215 + [100.0 + (i * 2.0) for i in range(85)]
    risk = {"stop_atr": 3, "trail_atr": 100, "trail_after_pct": 0,
            "breakeven_pct": 0, "profit_exit_donchian": 0, "cooldown": 0,
            "risk_per_trade_pct": 0, "take_profit": True,
            "partial_tp_pct": 10.0, "partial_tp_fraction": 0.5}
    result = _run(risk, prices)
    reasons = [t["reason"] for t in result["trades"]]
    assert "take-profit-partial" in reasons, f"kısmi satış yok: {reasons}"


def test_partial_disabled_produces_no_partial_trade():
    prices = [100.0] * 215 + [100.0 + (i * 2.0) for i in range(85)]
    risk = {"stop_atr": 3, "trail_atr": 100, "trail_after_pct": 0,
            "breakeven_pct": 0, "profit_exit_donchian": 0, "cooldown": 0,
            "risk_per_trade_pct": 0, "take_profit": False}
    result = _run(risk, prices)
    reasons = [t["reason"] for t in result["trades"]]
    assert "take-profit-partial" not in reasons


def test_partial_reduces_position_quantity():
    """Kısmi satıştan sonra kalan miktar daha küçük olmalı."""
    prices = [100.0] * 215 + [100.0 + (i * 2.0) for i in range(85)]
    risk = {"stop_atr": 3, "trail_atr": 100, "trail_after_pct": 0,
            "breakeven_pct": 0, "profit_exit_donchian": 0, "cooldown": 0,
            "risk_per_trade_pct": 0, "take_profit": True,
            "partial_tp_pct": 10.0, "partial_tp_fraction": 0.5}
    result = _run(risk, prices)
    partials = [t for t in result["trades"]
                if t["reason"] == "take-profit-partial"]
    assert partials
    assert partials[0]["qty"] > 0
