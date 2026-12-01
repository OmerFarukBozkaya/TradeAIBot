"""bench_elite_4h: panel preset'i ile CLI ölçümü aynı yapıyı mı kullanıyor?"""

from __future__ import annotations

from app.api.bots import RECOMMENDED_PRESETS
from scripts.bench_elite_4h import ACCEPTED_PORT, ACCEPTED_RISK, ELITE


def test_elite_universe_matches_preset():
    preset = RECOMMENDED_PRESETS["4h-seckin"]
    assert set(ELITE) == set(preset["coins"])
    assert len(ELITE) == 16


def test_cli_matches_preset_exit_rules():
    preset = RECOMMENDED_PRESETS["4h-seckin"]
    for key in ("stop_atr", "trail_atr", "trail_after_pct", "breakeven_pct",
                "profit_exit_donchian", "cooldown"):
        assert ACCEPTED_RISK[key] == preset["risk"][key], key
    assert ACCEPTED_RISK["risk_per_trade_pct"] == preset["risk_pct"]


def test_cli_matches_preset_portfolio():
    preset = RECOMMENDED_PRESETS["4h-seckin"]["portfolio"]
    for key in ("max_positions", "allocation_pct", "min_conviction",
                "conviction_sizing", "conviction_min_mult",
                "conviction_max_mult", "vol_targeting", "target_atr_pct",
                "correlation_guard", "max_correlation"):
        assert ACCEPTED_PORT[key] == preset[key], key


def test_preset_period_is_4h():
    assert RECOMMENDED_PRESETS["4h-seckin"]["period"] == "4h"
