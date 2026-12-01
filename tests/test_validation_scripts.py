"""Walk-forward ve Monte Carlo yardımcıları."""

from __future__ import annotations

import pytest

from scripts.monte_carlo_portfolio import percentile


def test_percentile_bounds():
    values = [1, 2, 3, 4, 5]
    assert percentile(values, 0) == 1
    assert percentile(values, 100) == 5
    assert percentile(values, 50) == 3


def test_percentile_empty():
    assert percentile([], 50) == 0.0


def test_percentile_single_value():
    assert percentile([7.5], 0) == 7.5
    assert percentile([7.5], 100) == 7.5


def test_percentile_monotonic():
    values = list(range(100))
    assert percentile(values, 10) <= percentile(values, 50)
    assert percentile(values, 50) <= percentile(values, 90)


def test_elite_universe_is_16_coins():
    from scripts.walk_forward_portfolio import ELITE
    assert len(ELITE) == 16
    assert len(set(ELITE)) == 16
    assert all(c.endswith("USDT") for c in ELITE)


def test_walk_forward_grid_is_small():
    """Izgara overfit'e yol açmayacak kadar küçük olmalı."""
    from scripts.walk_forward_portfolio import GRID
    total = 1
    for values in GRID.values():
        total *= len(values)
    assert total <= 32, f"ızgara çok geniş: {total} kombinasyon"
