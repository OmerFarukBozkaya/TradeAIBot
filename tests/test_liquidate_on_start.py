"""Başlangıç likidasyonu: eldeki coinleri satıp nakdi sermaye yapma."""

from __future__ import annotations

import pytest

from app import db
from app.engine import TradingEngine
from app.paths import paths


class FakeClient:
    def __init__(self, balances):
        self._balances = balances
        self.orders = {}

    def get_account(self):
        return {"balances": self._balances}

    def get_order(self, symbol=None, orderId=None):
        return self.orders.get(int(orderId))


class FakeBinance:
    def __init__(self, balances, sell_error=None):
        self.client = FakeClient(balances)
        self.sell_error = sell_error
        self.sell_calls = []
        self.filters = {
            "symbol": "X", "step_size": 0.00000001, "min_qty": 0.0,
            "max_qty": None, "market_max_qty": None, "min_notional": 5.0,
            "tick_size": 0.0, "found": True,
        }

    def get_coin_filters(self, coin):
        return dict(self.filters)

    def get_coin_minQTY(self, coin):
        return 0.0

    def mevcut_adedim(self, coin):
        return 0.0

    def market_sell(self, coin, adet, client_order_id=None):
        self.sell_calls.append((coin, adet))
        if self.sell_error:
            raise self.sell_error
        return {
            "orderId": 1,
            "executedQty": str(adet),
            "cummulativeQuoteQty": str(float(adet) * 100.0),
            "status": "FILLED",
        }

    def open_orders(self, coin):
        return []

    def cancel_open_orders(self, coin):
        return []


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "db", tmp_path / "test.db")
    db.init_db()
    yield


def _bal(asset, free=0.0, locked=0.0):
    return {"asset": asset, "free": str(free), "locked": str(locked)}


def _engine(binance, *, liquidate=True, coins=("BTCUSDT",), **config):
    engine = TradingEngine(
        "bot_liq",
        {
            "period": "4h",
            "strategies": [{"type": "builtin", "name": "TrendRider"}],
            "coins": list(coins),
            "cash": 0.0,
            "liquidate_on_start": liquidate,
            **config,
        },
        "live",
    )
    engine.binance = binance
    engine.state = {
        "bot_id": "bot_liq",
        "cash": 0.0,
        "initial_cash": 0.0,
        "position": None,
        "positions": {},
        "total_realized_pnl": 0.0,
        "trade_count": 0,
        "candle_seq": 0,
    }
    engine._save_state = lambda: None
    engine._log = lambda *a, **k: None
    engine._last_price = lambda coin: 100.0
    return engine


def test_liquidates_holdings_and_sets_cash(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5), _bal("USDT", 50.0)])
    engine = _engine(binance)

    engine._liquidate_on_start()

    assert binance.sell_calls and binance.sell_calls[0][0] == "BTCUSDT"
    assert binance.sell_calls[0][1] == pytest.approx(0.5)
    # Nakit borsadaki gerçek USDT'den yazılır (satış 50 + mevcut 50).
    assert engine.state["cash"] == pytest.approx(50.0)
    assert engine.state["liquidation_done"] is True
    report = engine.state["liquidation_report"]
    assert report["total_usdt"] == pytest.approx(50.0)
    assert report["sold"][0]["coin"] == "BTCUSDT"


def test_first_run_resets_initial_cash(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5), _bal("USDT", 50.0)])
    engine = _engine(binance)
    engine._liquidate_on_start()
    # İlk çalıştırmada K/Z başlangıcı satış sonrası nakit olmalı.
    assert engine.state["initial_cash"] == pytest.approx(50.0)


def test_skips_when_disabled(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5), _bal("USDT", 0.0)])
    engine = _engine(binance, liquidate=False)
    engine._liquidate_on_start()
    assert binance.sell_calls == []
    assert engine.state.get("liquidation_done") is None


def test_runs_only_once(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5), _bal("USDT", 50.0)])
    engine = _engine(binance)
    engine._liquidate_on_start()
    engine._liquidate_on_start()
    assert len(binance.sell_calls) == 1


def test_ignores_coins_outside_bot_universe(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5), _bal("XRP", 100.0)])
    engine = _engine(binance, coins=("BTCUSDT",))
    engine._liquidate_on_start()
    coins = [coin for coin, _qty in binance.sell_calls]
    assert coins == ["BTCUSDT"], "botun evrenindeki coin satılmalı"


def test_no_holdings_marks_done_without_selling(temp_db):
    binance = FakeBinance([_bal("USDT", 200.0)])
    engine = _engine(binance)
    engine._liquidate_on_start()
    assert binance.sell_calls == []
    assert engine.state["liquidation_done"] is True
    assert engine.state["liquidation_report"]["total_usdt"] == 0.0


def test_sell_failure_does_not_crash(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5), _bal("USDT", 10.0)],
                          sell_error=RuntimeError("emir reddedildi"))
    engine = _engine(binance)
    engine._liquidate_on_start()
    assert engine.state["liquidation_done"] is True
    assert engine.state["liquidation_report"]["sold"] == []
    # Nakit yine borsadaki gerçek bakiyeden yazılır.
    assert engine.state["cash"] == pytest.approx(10.0)


def test_dust_is_not_sold(temp_db):
    # 0.00001 BTC ≈ 0.001 USDT → toz, satılmaz.
    binance = FakeBinance([_bal("BTC", 0.00001), _bal("USDT", 5.0)])
    engine = _engine(binance)
    engine._liquidate_on_start()
    assert binance.sell_calls == []


def test_dry_run_mode_does_nothing(temp_db):
    binance = FakeBinance([_bal("BTC", 0.5)])
    engine = _engine(binance)
    engine.mode = "paper"
    engine._liquidate_on_start()
    assert binance.sell_calls == []
