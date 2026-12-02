"""Dashboard: önerilen botları tek tıkla oluşturma (portföy ve ayrı botlar)."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from app import coin_lists, db
from app.api import bots as bots_api
from app.api.bots import RecommendedBotsBody, create_recommended_bots
from app.paths import paths

COINS = ["BTCUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
         "SUIUSDT", "ENAUSDT", "WLDUSDT", "PEPEUSDT"]


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "db", tmp_path / "test.db")
    db.init_db()
    yield


def _create(**kwargs):
    return asyncio.run(create_recommended_bots(RecommendedBotsBody(**kwargs)))


# --- Portföy (varsayılan) -------------------------------------------------
def test_portfolio_creates_single_bot_with_all_coins(temp_db):
    coin_lists.create_list("Trend 4h", COINS)

    result = _create(cash=1000, risk=4)

    assert result["portfolio"] is True
    assert result["period"] == "4h"
    assert len(result["created"]) == 1
    assert result["coins"] == COINS
    rows = db.rows("SELECT * FROM bots")
    assert len(rows) == 1
    config = json.loads(rows[0]["config_json"])
    assert config["coins"] == COINS
    assert config["period"] == "4h"
    assert rows[0]["status"] == "stopped"
    assert config["risk"]["max_positions"] == 6
    assert config["risk"]["allocation_pct"] == 16.0
    assert config["risk"]["conviction_sizing"] is True
    assert config["risk"]["min_conviction"] == 0.45
    assert config["filters"] == {"btc_regime": True}


def test_portfolio_respects_requested_position_count(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    result = _create(cash=1000, max_positions=20, allocation_pct=10)
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    # Coin sayısından fazla pozisyon olamaz.
    assert config["risk"]["max_positions"] == len(COINS)
    assert result["risk"]["allocation_pct"] == 10


def test_portfolio_live_adds_daily_loss_limit(temp_db, monkeypatch):
    coin_lists.create_list("Trend 4h", COINS)
    monkeypatch.setattr(bots_api, "_live_gate", lambda: None)

    _create(cash=1000, mode="live", risk=2.5)

    risk = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])["risk"]
    assert risk["daily_loss_limit_pct"] == 3.0
    assert risk["risk_per_trade_pct"] == 2.5


def test_portfolio_is_idempotent(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    first = _create(cash=1000)
    second = _create(cash=1000)
    assert len(first["created"]) == 1
    assert second["created"] == []
    assert len(second["skipped"]) == 1
    assert len(db.rows("SELECT id FROM bots")) == 1


def test_portfolio_accepts_zero_cash_when_liquidating(temp_db):
    """Nakit yoksa ama coinler satılacaksa sermaye 0 kabul edilmeli."""
    coin_lists.create_list("Trend 4h", COINS)

    result = _create(cash=0, liquidate_on_start=True)

    assert len(result["created"]) == 1
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["liquidate_on_start"] is True


def test_portfolio_rejects_zero_cash_without_liquidation(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    with pytest.raises(HTTPException):
        _create(cash=0)


def test_liquidate_flag_is_not_stored_when_false(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    _create(cash=1000)
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert "liquidate_on_start" not in config


# --- Klasik: her coin ayrı bot -------------------------------------------
def test_separate_bots_split_cash(temp_db):
    coin_lists.create_list("Trend 4h", COINS)

    result = _create(cash=800, portfolio=False, risk=4)

    assert result["portfolio"] is False
    assert len(result["created"]) == 8
    assert result["per_bot"] == 100
    rows = db.rows("SELECT * FROM bots ORDER BY name")
    assert len(rows) == 8
    for row in rows:
        config = json.loads(row["config_json"])
        assert len(config["coins"]) == 1
        assert config["strategies"][0]["name"] == "TrendRider"
        # Ayrı botlarda dinamik dağıtım yok: tek pozisyon (varsayılan).
        assert config["risk"].get("max_positions", 1) == 1


def test_separate_bots_require_min_cash(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    with pytest.raises(HTTPException):
        _create(cash=20, portfolio=False)


# --- Doğrulama ------------------------------------------------------------
def test_live_mode_requires_gate(temp_db, monkeypatch):
    coin_lists.create_list("Trend 4h", COINS)

    def blocked():
        raise HTTPException(403, "Canlı işlem anahtarı kapalı")

    monkeypatch.setattr(bots_api, "_live_gate", blocked)

    with pytest.raises(HTTPException) as exc:
        _create(mode="live")
    assert exc.value.status_code == 403
    assert db.rows("SELECT id FROM bots") == []


def test_rejects_invalid_risk(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    with pytest.raises(HTTPException):
        _create(cash=1000, risk=20)
    with pytest.raises(HTTPException):
        _create(cash=5)


def test_falls_back_to_fixed_list_without_coin_list(temp_db):
    result = _create(cash=1000)
    assert result["coins"] == COINS
    assert len(result["created"]) == 1


def test_aggressive_uses_loose_strategy(temp_db):
    """Agresif mod coinin kendi rejim filtresini kaldırır (daha çok işlem)."""
    coin_lists.create_list("Trend 4h", COINS)

    result = _create(cash=1000, aggressive=True)

    assert result["strategy"] == "TrendRiderLoose"
    assert result["aggressive"] is True
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["strategies"][0]["name"] == "TrendRiderLoose"
    # BTC rejim filtresi agresif modda da açık kalır (ayı piyasası koruması).
    assert config["filters"] == {"btc_regime": True}


def test_normal_mode_uses_strict_strategy(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    result = _create(cash=1000)
    assert result["strategy"] == "TrendRider"
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["strategies"][0]["name"] == "TrendRider"


def test_aggressive_bot_name_is_distinct(temp_db):
    """Agresif ve normal portföy botu aynı anda var olabilmeli."""
    coin_lists.create_list("Trend 4h", COINS)
    first = _create(cash=1000)
    second = _create(cash=1000, aggressive=True)
    assert first["created"] and second["created"]
    assert len(db.rows("SELECT id FROM bots")) == 2


def test_aggressive_separate_bots_use_loose(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    _create(cash=800, portfolio=False, risk=4, aggressive=True)
    for row in db.rows("SELECT * FROM bots"):
        config = json.loads(row["config_json"])
        assert config["strategies"][0]["name"] == "TrendRiderLoose"


# --- Periyot presetleri ---------------------------------------------------
@pytest.mark.parametrize("period", ["4h", "2h", "1h", "15m"])
def test_each_period_preset_creates_valid_bot(temp_db, period):
    result = _create(cash=1000, period=period, risk=1)

    assert result["period"] == period
    row = db.rows("SELECT * FROM bots")[0]
    assert row["period"] == period
    config = json.loads(row["config_json"])
    assert config["period"] == period
    assert config["coins"], "coin listesi boş olmamalı"
    assert config["strategies"][0]["name"] == "TrendRider"
    # Periyoda özel stop tavanı uygulanmış olmalı (4h %8, 2h %7, 1h %6, 15m %4).
    caps = {"4h": 8.0, "2h": 7.0, "1h": 6.0, "15m": 4.0}
    assert config["risk"]["max_stop_pct"] <= caps[period]


def test_15m_preset_uses_its_own_coin_universe(temp_db):
    # Kayıtlı bir Trend 4h listesi olsa bile 15m kendi evrenini kullanmalı.
    coin_lists.create_list("Trend 4h", COINS)
    result = _create(cash=1000, period="15m", risk=1)
    assert "ETHUSDT" in result["coins"]
    assert "DOGEUSDT" in result["coins"]
    assert "PEPEUSDT" not in result["coins"]
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["risk"]["target_atr_pct"] == pytest.approx(0.6, abs=0.01)
    # 15m kendi evrenini kullandığı için coin listesi meta'sı eklenmemeli.
    assert "coin_list" not in config


def test_2h_preset_has_higher_conviction_threshold_than_4h(temp_db):
    _create(cash=1000, period="4h", risk=1)
    four = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    db.execute("DELETE FROM bots")
    _create(cash=1000, period="2h", risk=1)
    two = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert two["risk"]["min_conviction"] > four["risk"]["min_conviction"]


def test_unknown_period_is_rejected(temp_db):
    with pytest.raises(HTTPException) as exc:
        _create(cash=1000, period="7m")
    assert exc.value.status_code == 400


def test_elite_preset_uses_16_coin_list(temp_db):
    """Seçkin preset 16 coini kullanmalı (8'e sessizce düşmemeli)."""
    elite = [
        "INJUSDT", "PEPEUSDT", "RNDRUSDT", "SOLUSDT", "ADAUSDT",
        "XRPUSDT", "ALGOUSDT", "BTCUSDT", "AVAXUSDT", "SUIUSDT",
        "VETUSDT", "SEIUSDT", "WLDUSDT", "ENAUSDT", "DOGEUSDT",
        "SANDUSDT",
    ]
    coin_lists.create_list("Trend 4h Seçkin", elite)
    # Karışıklık testi: 8 coinlik liste de var.
    coin_lists.create_list("Trend 4h", COINS)

    result = _create(cash=1000, period="4h-seckin")

    assert result["period"] == "4h"
    assert len(result["coins"]) == 16
    assert "INJUSDT" in result["coins"]
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    # En iyi ölçülen yapı: 12 pozisyon × %12, Donchian 30.
    assert config["risk"]["max_positions"] == 12
    assert config["risk"]["allocation_pct"] == 12.0
    assert config["risk"]["profit_exit_donchian"] == 30
    assert config["coin_list"]["name"] == "Trend 4h Seçkin"
    assert config["coin_list"]["count"] == 16


def test_elite_preset_falls_back_to_its_own_coins_without_list(temp_db):
    """Kayıtlı liste yoksa preset'in sabit 16 coini kullanılmalı."""
    result = _create(cash=1000, period="4h-seckin")
    assert len(result["coins"]) == 16
    # coin_list meta'sı eklenmemeli (DB'de liste yok).
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert "coin_list" not in config


def test_base_preset_still_uses_8_coins(temp_db):
    """Temel 4h preset'i 8 coinde kalmalı."""
    result = _create(cash=1000, period="4h")
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert len(result["coins"]) == 8
    assert config["risk"]["max_positions"] == 6


# --- "4h-yogun" (yüksek getiri) preset'i ---------------------------------
def test_intensive_preset_uses_its_own_settings(temp_db):
    """Preset değerleri, çağıranın varsayılanlarını ezmemeli."""
    result = _create(cash=1000, period="4h-yogun")

    # Preset anahtarı ile gerçek periyot ayrı: bot 4h'de çalışır.
    assert result["period"] == "4h"
    row = db.rows("SELECT * FROM bots")[0]
    assert row["period"] == "4h"
    config = json.loads(row["config_json"])
    assert config["period"] == "4h"
    assert config["risk"]["max_positions"] == 5
    assert config["risk"]["allocation_pct"] == 28.0
    assert config["risk"]["profit_exit_donchian"] == 20
    assert config["risk"]["risk_per_trade_pct"] == 5.0


def test_intensive_preset_can_be_overridden(temp_db):
    result = _create(cash=1000, period="4h-yogun", risk=2, max_positions=3)
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["risk"]["risk_per_trade_pct"] == 2
    assert config["risk"]["max_positions"] == 3
    # Verilmeyen alan preset'ten gelir.
    assert config["risk"]["allocation_pct"] == 28.0
    assert result["period"] == "4h"


def test_intensive_bot_name_is_distinct_from_normal(temp_db):
    _create(cash=1000)
    _create(cash=1000, period="4h-yogun")
    names = {row["name"] for row in db.rows("SELECT name FROM bots")}
    assert any("Yoğun" in name for name in names)
    assert len(names) == 2


def test_baseline_preset_keeps_its_defaults(temp_db):
    """Varsayılan 4h preset'i eskisi gibi çalışmalı (6 × %16, don 10, risk 4)."""
    _create(cash=1000)
    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["risk"]["max_positions"] == 6
    assert config["risk"]["allocation_pct"] == 16.0
    assert config["risk"]["profit_exit_donchian"] == 10
    assert config["risk"]["risk_per_trade_pct"] == 4.0

def test_period_is_stored_in_bot_row(temp_db):
    coin_lists.create_list("Trend 4h", COINS)
    _create(cash=800, portfolio=False, risk=4, period="2h")
    rows = db.rows("SELECT * FROM bots")
    assert all(row["period"] == "2h" for row in rows)


# --- Özel (kullanıcı) stratejili preset ------------------------------------
def _simple_definition(name="Test Ozel"):
    ema = {"type": "indicator", "id": "EMA", "params": {"length": 20},
           "output": "value"}
    close = {"type": "price", "field": "close"}
    return {
        "name": name,
        "buy": {"logic": "AND", "conditions": [
            {"left": close, "op": "gt", "right": ema}]},
        "sell": {"logic": "AND", "conditions": [
            {"left": close, "op": "lt", "right": ema}]},
    }


def test_custom_preset_pins_strategy_spec(temp_db, monkeypatch):
    from app.strategies import service

    item = service.create_custom(_simple_definition())
    preset = dict(bots_api.RECOMMENDED_PRESETS["4h-seckin"])
    preset["strategy"] = {"type": "custom", "id": item["id"]}
    monkeypatch.setitem(bots_api.RECOMMENDED_PRESETS, "4h-ozel-test", preset)

    result = _create(cash=1000, period="4h-ozel-test")

    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    spec = config["strategies"][0]
    assert spec["type"] == "custom"
    assert spec["id"] == item["id"]
    assert spec["version"] == 1
    assert spec["name"] == "Test Ozel"
    assert result["strategy"] == "Test Ozel"


def test_custom_preset_without_strategy_is_rejected(temp_db, monkeypatch):
    preset = dict(bots_api.RECOMMENDED_PRESETS["4h-seckin"])
    preset["strategy"] = {"type": "custom", "id": "custom_yok"}
    monkeypatch.setitem(bots_api.RECOMMENDED_PRESETS, "4h-ozel-test", preset)

    with pytest.raises(HTTPException) as exc:
        _create(cash=1000, period="4h-ozel-test")
    assert exc.value.status_code == 400


def test_custom_preset_resolves_by_name_when_id_changed(temp_db, monkeypatch):
    """Kimlik değişse bile preset adla çalışır (kütüphane yeniden kurulumu)."""
    from app.strategies import service

    item = service.create_custom(_simple_definition("Adla Bulunan"))
    preset = dict(bots_api.RECOMMENDED_PRESETS["4h-seckin"])
    preset["strategy"] = {"type": "custom", "id": "custom_artik_yok",
                          "name": "Adla Bulunan"}
    monkeypatch.setitem(bots_api.RECOMMENDED_PRESETS, "4h-ozel-test", preset)

    result = _create(cash=1000, period="4h-ozel-test")

    config = json.loads(db.rows("SELECT * FROM bots")[0]["config_json"])
    assert config["strategies"][0]["id"] == item["id"]
    assert result["strategy"] == "Adla Bulunan"


def test_custom_preset_unknown_name_is_rejected(temp_db, monkeypatch):
    preset = dict(bots_api.RECOMMENDED_PRESETS["4h-seckin"])
    preset["strategy"] = {"type": "custom", "name": "Olmayan Strateji"}
    monkeypatch.setitem(bots_api.RECOMMENDED_PRESETS, "4h-ozel-test", preset)

    with pytest.raises(HTTPException) as exc:
        _create(cash=1000, period="4h-ozel-test")
    assert exc.value.status_code == 400
