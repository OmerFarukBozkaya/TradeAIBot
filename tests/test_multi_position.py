"""Çoklu pozisyon motoru: durum taşıma, coin bazlı çıkış, dinamik dağıtım."""

from __future__ import annotations

import pytest

from app import bot_state, db
from app.engine import TradingEngine
from app.paths import paths


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "db", tmp_path / "test.db")
    # Bot durumu gerçek `state/` klasörüne yazılmasın: testler arasında
    # pozisyon sızmasın (aynı bot kimliği kullanılıyor).
    monkeypatch.setattr(bot_state, "STATE_DIR", tmp_path / "state")
    db.init_db()
    yield


def _config(**risk):
    return {
        "period": "4h",
        "strategies": [{"type": "builtin", "name": "TrendRider"}],
        "coins": ["AAAUSDT", "BBBUSDT", "CCCUSDT"],
        "cash": 1000.0,
        "risk": {
            "stop_atr": 3,
            "trail_atr": 6,
            "trail_after_pct": 10,
            "breakeven_pct": 20,
            "profit_exit_donchian": 10,
            "cooldown": 5,
            "risk_per_trade_pct": 4.0,
            **risk,
        },
        "max_position_pct": 100,
    }


def _engine(**risk) -> TradingEngine:
    return TradingEngine("bot_test", _config(**risk), "paper")


def _series(n=260, price=100.0):
    close = [price] * n
    return {
        "open": close, "high": [p * 1.01 for p in close],
        "low": [p * 0.99 for p in close], "close": close,
        "opendate": [i * 14_400_000 for i in range(n)],
        "volume_usdt": [1_000_000.0] * n,
    }


def test_legacy_single_position_is_migrated(temp_db):
    engine = _engine()
    legacy = {"coin": "AAAUSDT", "quantity": 1.0, "entry_price": 100.0}
    state = {"position": legacy, "cash": 900.0}
    engine._migrate_positions(state)
    assert state["positions"]["AAAUSDT"] is legacy
    assert state["pending_exits"] == {}


def test_primary_position_is_earliest_opened(temp_db):
    engine = _engine(max_positions=4)
    engine.state["positions"] = {
        "AAAUSDT": {"coin": "AAAUSDT", "opened_at": "2026-01-02T00:00:00+00:00"},
        "BBBUSDT": {"coin": "BBBUSDT", "opened_at": "2026-01-01T00:00:00+00:00"},
    }
    engine._sync_primary_position()
    assert engine.state["position"]["coin"] == "BBBUSDT"


def test_mark_to_market_sums_all_positions(temp_db):
    engine = _engine(max_positions=4)
    engine.state["cash"] = 500.0
    engine.state["positions"] = {
        "AAAUSDT": {"coin": "AAAUSDT", "quantity": 2.0, "last_price": 100.0},
        "BBBUSDT": {"coin": "BBBUSDT", "quantity": 1.0, "last_price": 50.0},
    }
    assert engine._mark_to_market() == pytest.approx(750.0)


def test_cooldown_is_per_coin_in_portfolio_mode(temp_db):
    engine = _engine(max_positions=4)
    engine.state["candle_seq"] = 10
    engine._apply_cooldown(-8.0, coin="AAAUSDT")
    assert engine._in_cooldown("AAAUSDT") is True
    assert engine._in_cooldown("BBBUSDT") is False


def test_cooldown_stays_global_in_single_position_mode(temp_db):
    engine = _engine()
    engine.state["candle_seq"] = 10
    engine._apply_cooldown(-8.0, coin="AAAUSDT")
    assert engine._in_cooldown("BBBUSDT") is True


def test_pending_exit_migration_keeps_coin(temp_db):
    engine = _engine()
    engine.state["positions"] = {"AAAUSDT": {"coin": "AAAUSDT"}}
    engine.state["pending_exit"] = {"reason": "stop", "attempts": 1}
    pendings = engine._pending_exits()
    assert pendings["AAAUSDT"]["reason"] == "stop"


# --- Dinamik dağıtım ------------------------------------------------------
def _fake_hit(engine: TradingEngine, coin: str, conviction: float) -> dict:
    return {
        "coin": coin,
        "data": _series(),
        "evaluator": engine.evaluators[0],
        "result": {"buy": True, "buy_detail": None},
        "metrics": {
            "adx": 30, "volume_ratio": 1.5, "relative_strength_pct": 3,
            "price_above_ema50": True, "ema50_above_ema200": True,
            "atr_pct": 1.0, "atr_baseline_pct": 1.0,
        },
        "conviction": conviction,
    }


def test_budget_is_fraction_of_equity(temp_db, monkeypatch):
    engine = _engine(
        max_positions=4, allocation_pct=16, conviction_sizing=False,
        vol_targeting=False,
    )
    monkeypatch.setattr(engine, "_data", lambda coin: _series())
    monkeypatch.setattr(engine, "_atr_value", lambda data: 2.0)
    engine._open_position("AAAUSDT", _series(), engine.evaluators[0],
                          {"buy": True}, _fake_hit(engine, "AAAUSDT", 0.7))
    position = engine._position_by_coin("AAAUSDT")
    assert position is not None
    # 1000 × %16 = 160 USDT bütçe (risk bütçesi daha büyük olduğu için bağlayıcı).
    assert position["budget"] == pytest.approx(160, abs=1)


def test_conviction_scales_position_size(temp_db, monkeypatch):
    sizes = {}
    for conviction in (0.1, 0.9):
        engine = _engine(
            max_positions=4, allocation_pct=16, conviction_sizing=True,
            conviction_min_mult=0.85, conviction_max_mult=1.15,
        )
        monkeypatch.setattr(engine, "_data", lambda coin: _series())
        monkeypatch.setattr(engine, "_atr_value", lambda data: 2.0)
        engine._open_position("AAAUSDT", _series(), engine.evaluators[0],
                              {"buy": True}, _fake_hit(engine, "AAAUSDT", conviction))
        sizes[conviction] = engine._position_by_coin("AAAUSDT")["budget"]
    assert sizes[0.9] > sizes[0.1]


def test_min_conviction_blocks_weak_signal(temp_db, monkeypatch):
    engine = _engine(max_positions=4, allocation_pct=16, min_conviction=0.9)
    monkeypatch.setattr(engine, "_data", lambda coin: _series())
    monkeypatch.setattr(engine, "_atr_value", lambda data: 2.0)
    engine._open_ranked([_fake_hit(engine, "AAAUSDT", 0.5)])
    assert engine._positions() == {}


def test_ranked_entry_opens_best_first_and_respects_max_positions(temp_db, monkeypatch):
    engine = _engine(max_positions=2, allocation_pct=16)
    monkeypatch.setattr(engine, "_data", lambda coin: _series())
    monkeypatch.setattr(engine, "_atr_value", lambda data: 2.0)
    hits = [
        _fake_hit(engine, "AAAUSDT", 0.30),
        _fake_hit(engine, "BBBUSDT", 0.95),
        _fake_hit(engine, "CCCUSDT", 0.70),
    ]
    engine._open_ranked(hits)
    opened = set(engine._positions().keys())
    assert opened == {"BBBUSDT", "CCCUSDT"}, "en yüksek inançlı iki sinyal açılmalı"


def test_correlation_guard_blocks_clone_position(temp_db):
    """Aynı seriyi izleyen iki coin aynı anda açılmamalı (çeşitlendirme yok)."""
    import pytest as _pytest

    engine = _engine(
        max_positions=4, allocation_pct=16, correlation_guard=True,
        max_correlation=0.85,
    )
    # Değişken fiyat serisi gerekir: sabit seride korelasyon tanımsızdır.
    moving = {"close": [100 + (i % 7) * 0.8 + (i % 3) for i in range(120)]}
    engine.state["positions"] = {
        "AAAUSDT": {"coin": "AAAUSDT", "quantity": 1.0, "entry_price": 100.0}
    }
    monkeypatch = _pytest.MonkeyPatch()
    monkeypatch.setattr(engine, "_data", lambda coin: moving)
    try:
        assert engine._correlation_ok("BBBUSDT", moving) is False
    finally:
        monkeypatch.undo()


def test_correlation_guard_off_by_default(temp_db):
    engine = _engine(max_positions=4, allocation_pct=16, correlation_guard=False)
    engine.state["positions"] = {
        "AAAUSDT": {"coin": "AAAUSDT", "quantity": 1.0, "entry_price": 100.0}
    }
    assert engine._correlation_ok("BBBUSDT", _series()) is True


def test_vol_targeting_scales_portfolio_budget(temp_db):
    """Sakin coin daha büyük pozisyon alır (oynaklık hedefi açıkken)."""
    import pytest as _pytest

    sizes = {}
    for atr_pct in (1.0, 5.0):
        engine = _engine(
            max_positions=4, allocation_pct=16, vol_targeting=True,
            target_atr_pct=2.5,
        )
        engine._data = lambda coin: _series()
        engine._atr_value = lambda data: 2.0
        hit = _fake_hit(engine, "AAAUSDT", 0.5)
        hit["metrics"]["atr_pct"] = atr_pct
        engine._open_position("AAAUSDT", _series(), engine.evaluators[0],
                              {"buy": True}, hit)
        sizes[atr_pct] = engine._position_by_coin("AAAUSDT")["budget"]
    assert sizes[1.0] > sizes[5.0]
    # Sakin coinin bütçesi belirgin biçimde daha büyük (risk tavanı devrede
    # olsa bile en az 2 kat).
    assert sizes[1.0] / sizes[5.0] >= 2.0


def test_min_rr_filter_skips_poor_trade(temp_db, monkeypatch):
    engine = _engine(max_positions=4, allocation_pct=16, min_rr=50)
    monkeypatch.setattr(engine, "_data", lambda coin: _series())
    monkeypatch.setattr(engine, "_atr_value", lambda data: 2.0)
    engine._open_position("AAAUSDT", _series(), engine.evaluators[0],
                          {"buy": True}, _fake_hit(engine, "AAAUSDT", 0.7))
    assert engine._positions() == {}
