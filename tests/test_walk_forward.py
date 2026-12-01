"""Walk-forward pencere yardımcıları ve Monte Carlo simülasyonu."""

from __future__ import annotations

import pytest

from app.job_runner import _to_ms
from scripts.monte_carlo import percentile, simulate


def test_to_ms_accepts_epoch_and_iso():
    assert _to_ms(1_700_000_000_000) == 1_700_000_000_000
    assert _to_ms("1700000000000") == 1_700_000_000_000
    assert _to_ms("2026-01-01") == 1_767_225_600_000
    assert _to_ms("2026-01-01T00:00:00Z") == 1_767_225_600_000


def test_to_ms_returns_none_for_empty_or_garbage():
    assert _to_ms(None) is None
    assert _to_ms("") is None
    assert _to_ms("bozuk") is None


def test_percentile_interpolates_edges():
    values = [1, 2, 3, 4, 5]
    assert percentile(values, 0) == 1
    assert percentile(values, 100) == 5
    assert percentile(values, 50) == 3
    assert percentile([], 50) == 0


def test_monte_carlo_positive_edge_grows():
    # Her işlem +0.5R: kesin kazanç, drawdown olmamalı.
    finals, dds = simulate([0.5] * 50, runs=20, risk_pct=1.0, seed=1)
    assert all(f > 1.0 for f in finals)
    assert max(dds) == pytest.approx(0.0)


def test_monte_carlo_losing_edge_shrinks():
    finals, dds = simulate([-1.0] * 50, runs=20, risk_pct=1.0, seed=1)
    assert all(f < 1.0 for f in finals)
    # %1 risk × 50 işlem ≈ %39 kayıp
    assert 0.55 < finals[0] < 0.65


def test_monte_carlo_can_ruin_with_big_risk():
    # 4 işlemin hepsi kayıp, risk %25 → 0,75^4 ≈ 0,32 (yarısından fazlası gitti).
    finals, _dds = simulate([-1.0] * 4, runs=50, risk_pct=25.0, seed=7)
    assert all(f < 0.5 for f in finals), "yüksek riskte hesap yarıdan fazla erimeli"


def test_monte_carlo_never_returns_negative_equity():
    finals, _ = simulate([-20.0, 3.0], runs=100, risk_pct=50.0, seed=5)
    assert all(f >= 0.0 for f in finals)


def test_monte_carlo_symmetric_edge_is_roughly_flat():
    finals, _ = simulate([1.0, -1.0] * 10, runs=200, risk_pct=1.0, seed=3)
    middle = percentile(finals, 50)
    assert 0.95 < middle < 1.05
