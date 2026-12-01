"""Dinamik sermaye dağıtımı ve inanç tabanlı boyutlandırma."""

from __future__ import annotations

import pytest

from app import portfolio as pf


# --- Yapılandırma ---------------------------------------------------------
def test_defaults_match_legacy_behaviour():
    cfg = pf.portfolio_config({})
    assert cfg["max_positions"] == 1
    assert cfg["allocation_pct"] == 100.0
    assert pf.is_portfolio(cfg) is False
    assert pf.conviction_multiplier(0.9, cfg) == 1.0


def test_config_clamps_dangerous_values():
    cfg = pf.portfolio_config(
        {
            "max_positions": 999,
            "allocation_pct": 500,
            "max_exposure_pct": -5,
            "reserve_pct": 99,
            "min_conviction": 3,
            "conviction_min_mult": 0.01,
            "conviction_max_mult": 0.2,
        }
    )
    assert cfg["max_positions"] == 50
    assert cfg["allocation_pct"] == 100
    assert cfg["max_exposure_pct"] == 1
    assert cfg["reserve_pct"] == 95
    assert cfg["min_conviction"] == 1
    assert cfg["conviction_min_mult"] == 0.05
    # Üst çarpan 1,0'ın altına inemez (küçültme yalnızca min çarpanla yapılır).
    assert cfg["conviction_max_mult"] == 1.0
    assert cfg["conviction_max_mult"] >= cfg["conviction_min_mult"]


def test_is_portfolio_detects_partial_allocation():
    assert pf.is_portfolio(pf.portfolio_config({"allocation_pct": 25})) is True
    assert pf.is_portfolio(pf.portfolio_config({"conviction_sizing": True})) is True
    assert pf.is_portfolio(pf.portfolio_config({"max_positions": 4})) is True


# --- Inanç puanı ----------------------------------------------------------
def test_conviction_is_monotonic_in_adx():
    low = pf.conviction_score(adx=18)
    mid = pf.conviction_score(adx=30)
    high = pf.conviction_score(adx=45)
    assert low < mid < high


def test_conviction_strong_setup_beats_weak_setup():
    strong = pf.conviction_score(
        adx=42, volume_ratio=2.4, relative_strength_pct=12,
        price_above_ema50=True, ema50_above_ema200=True,
    )
    weak = pf.conviction_score(
        adx=19, volume_ratio=0.9, relative_strength_pct=-4,
        price_above_ema50=False, ema50_above_ema200=False,
    )
    assert strong > 0.8
    assert weak < 0.25
    assert strong > weak


def test_conviction_bounds_and_missing_inputs():
    assert 0.0 <= pf.conviction_score() <= 1.0
    assert pf.conviction_score() == pytest.approx(0.5)
    assert pf.conviction_score(adx=1000, volume_ratio=100,
                               relative_strength_pct=1000) <= 1.0


def test_conviction_multiplier_scales_between_bounds():
    cfg = pf.portfolio_config(
        {"conviction_sizing": True, "conviction_min_mult": 0.4,
         "conviction_max_mult": 1.6}
    )
    assert pf.conviction_multiplier(0.0, cfg) == pytest.approx(0.4)
    assert pf.conviction_multiplier(1.0, cfg) == pytest.approx(1.6)
    mid = pf.conviction_multiplier(0.5, cfg)
    assert 0.4 < mid < 1.6


# --- Ödül / risk ----------------------------------------------------------
def test_reward_risk_basic():
    # Giriş 100, stop 95 (risk 5), hedef 120 (ödül 20) → 4.0
    assert pf.reward_risk(100, 95, 120) == pytest.approx(4.0)


def test_reward_risk_rejects_invalid():
    assert pf.reward_risk(100, 105, 120) is None  # stop girişin üstünde
    assert pf.reward_risk(100, 95, 90) is None  # hedef girişin altında
    assert pf.reward_risk(0, 95, 120) is None
    assert pf.reward_risk(100, None, 120) is None


def test_expected_target_uses_trailing_when_no_take_profit():
    risk = {"take_profit": False, "trail_atr": 6}
    # 100 + 6 × 2 = 112
    assert pf.expected_target(100, 2, risk) == pytest.approx(112)


def test_expected_target_prefers_take_profit_when_enabled():
    risk = {"take_profit": True, "take_profit_atr": 3, "trail_atr": 6}
    assert pf.expected_target(100, 2, risk) == pytest.approx(106)
    assert pf.expected_target(100, 2, {"take_profit": False}) is None


# --- Bütçe dağıtımı -------------------------------------------------------
def _cfg(**kwargs):
    return pf.portfolio_config({"max_positions": 4, "allocation_pct": 25, **kwargs})


def test_budget_is_fraction_of_equity_per_trade():
    cfg = _cfg()
    budget = pf.plan_budget(
        equity=1000, cash=1000, open_value=0, open_count=0, cfg=cfg
    )
    assert budget == pytest.approx(250)


def test_budget_respects_max_positions():
    cfg = _cfg()
    assert pf.plan_budget(
        equity=1000, cash=1000, open_value=750, open_count=4, cfg=cfg
    ) == 0


def test_budget_respects_total_exposure_cap():
    cfg = _cfg(max_exposure_pct=50)
    budget = pf.plan_budget(
        equity=1000, cash=500, open_value=450, open_count=2, cfg=cfg
    )
    assert budget == pytest.approx(50)


def test_budget_keeps_cash_reserve():
    cfg = _cfg(reserve_pct=30)
    budget = pf.plan_budget(
        equity=1000, cash=350, open_value=650, open_count=3, cfg=cfg
    )
    # harcanabilir = 350 − 300 = 50
    assert budget == pytest.approx(50)


def test_conviction_sizing_changes_budget():
    cfg = _cfg(conviction_sizing=True, conviction_min_mult=0.5,
               conviction_max_mult=1.5, max_exposure_pct=100)
    cheap = pf.plan_budget(
        equity=1000, cash=1000, open_value=0, open_count=0,
        cfg=cfg, conviction=0.1,
    )
    rich = pf.plan_budget(
        equity=1000, cash=1000, open_value=0, open_count=0,
        cfg=cfg, conviction=0.9,
    )
    assert rich > cheap
    assert cheap == pytest.approx(250 * 0.6)
    assert rich == pytest.approx(250 * 1.4)


def test_regime_multiplier_reduces_budget_in_high_volatility():
    base = dict(equity=1000, cash=1000, open_value=0, open_count=0, cfg=_cfg())
    normal = pf.plan_budget(**base, regime_mult=1.0)
    stressed = pf.plan_budget(**base, regime_mult=0.4)
    assert stressed == pytest.approx(normal * 0.4)


def test_plan_budget_never_negative():
    cfg = _cfg()
    assert pf.plan_budget(
        equity=1000, cash=0, open_value=0, open_count=0, cfg=cfg
    ) == 0


# --- Rejim ----------------------------------------------------------------
def test_regime_blocks_when_btc_risk_off():
    assert pf.regime_multiplier(btc_risk_on=False) == 0.0


def test_regime_scales_down_in_volatility_spike():
    assert pf.regime_multiplier(atr_pct=1.0, baseline_atr_pct=1.0) == 1.0
    assert pf.regime_multiplier(atr_pct=1.8, baseline_atr_pct=1.0) == 0.7
    assert pf.regime_multiplier(atr_pct=3.0, baseline_atr_pct=1.0) == 0.4


def test_regime_handles_missing_data():
    assert pf.regime_multiplier() == 1.0
    assert pf.regime_multiplier(atr_pct=None, baseline_atr_pct=1.0) == 1.0


# --- Oynaklık hedefleme ---------------------------------------------------
def test_vol_scale_shrinks_volatile_and_grows_calm():
    # Hedef %2,5: sakin coin (%1,25) 2× ister → 1,5 tavanına kırpılır.
    assert pf.volatility_scale(1.25, 2.5) == pytest.approx(1.5)
    # Oynak coin (%6,25) 0,4× ister → alt sınıra iner.
    assert pf.volatility_scale(6.25, 2.5) == pytest.approx(0.4)
    assert pf.volatility_scale(2.5, 2.5) == pytest.approx(1.0)
    # %5 oynaklık tam 0,5× (sınır içinde).
    assert pf.volatility_scale(5.0, 2.5) == pytest.approx(0.5)


def test_vol_scale_missing_data_is_neutral():
    assert pf.volatility_scale(None) == 1.0
    assert pf.volatility_scale(0) == 1.0
    assert pf.volatility_scale(2.5, 0) == 1.0


def test_vol_scale_respects_custom_bounds():
    assert pf.volatility_scale(1.0, 2.5, max_scale=1.1) == pytest.approx(1.1)
    assert pf.volatility_scale(100.0, 2.5, min_scale=0.9) == pytest.approx(0.9)


def test_plan_budget_applies_vol_scale():
    cfg = pf.portfolio_config(
        {"max_positions": 4, "allocation_pct": 25, "vol_targeting": False}
    )
    base = pf.plan_budget(equity=1000, cash=1000, open_value=0, open_count=0, cfg=cfg)
    calm = pf.plan_budget(
        equity=1000, cash=1000, open_value=0, open_count=0, cfg=cfg, vol_scale=0.5
    )
    assert calm == pytest.approx(base * 0.5)


# --- Korelasyon -----------------------------------------------------------
def test_correlation_of_identical_series_is_one():
    series = [0.01, -0.02, 0.03, 0.005, -0.01, 0.02, 0.015, -0.005, 0.01, 0.02,
              0.01, -0.01]
    assert pf.correlation(series, series) == pytest.approx(1.0, abs=1e-6)


def test_correlation_of_opposite_series_is_minus_one():
    a = [0.01, -0.02, 0.03, 0.005, -0.01, 0.02, 0.015, -0.005, 0.01, 0.02]
    b = [-v for v in a]
    assert pf.correlation(a, b) == pytest.approx(-1.0, abs=1e-6)


def test_correlation_needs_enough_data():
    assert pf.correlation([0.01, 0.02], [0.01, 0.02]) is None


def test_correlation_blocked_detects_clone():
    base = [0.01, -0.02, 0.03, 0.005, -0.01, 0.02, 0.015, -0.005, 0.01, 0.02,
            0.012, -0.008, 0.004, 0.011, -0.003, 0.007, 0.002, -0.004, 0.009,
            0.006]
    blocked = pf.correlation_blocked(base, {"AAAUSDT": base}, threshold=0.85)
    assert blocked is not None
    assert blocked[0] == "AAAUSDT"
    assert blocked[1] >= 0.85


def test_correlation_blocked_allows_diversified():
    a = [0.01, -0.02, 0.03, 0.005, -0.01, 0.02, 0.015, -0.005, 0.01, 0.02,
         0.012, -0.008, 0.004, 0.011, -0.003, 0.007, 0.002, -0.004, 0.009, 0.006]
    b = [-v for v in a]
    assert pf.correlation_blocked(a, {"BBBUSDT": b}, threshold=0.85) is None


def test_correlation_blocked_empty_positions():
    assert pf.correlation_blocked([0.01] * 20, {}, threshold=0.85) is None


def test_returns_from_closes_builds_series():
    closes = [100, 110, 99, 108.9]
    values = pf.returns_from_closes(closes, length=10)
    assert len(values) == 3
    assert values[0] == pytest.approx(0.10)


def test_returns_from_closes_handles_short_input():
    assert pf.returns_from_closes([100]) == []
    assert pf.returns_from_closes([]) == []