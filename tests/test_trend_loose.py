"""TrendRiderLoose: rejim filtresi kapalı sürümün doğru çalıştığını doğrular."""

from __future__ import annotations

from Stratejiler import Stratejiler
from app.strategies.builtin import BuiltinStrategy


def _series(n=600):
    """Konsolidasyon → geri çekilmeli yükseliş → düşüş (gerçekçi)."""
    close, high, low = [], [], []
    price = 100.0
    for i in range(n):
        if i < 260:
            price = 100.0 + ((i % 7) - 3) * 0.2
        elif i < 420:
            price *= 1.010 if (i % 7) < 5 else 0.985
        else:
            price *= 0.990 if (i % 7) < 5 else 1.004
        close.append(price)
        high.append(price * 1.008)
        low.append(price * 0.992)
    return high, low, close


def test_loose_is_registered_as_builtin():
    strat = BuiltinStrategy("TrendRiderLoose")
    assert strat.id == "TrendRiderLoose"


def test_loose_has_no_lookahead():
    high, low, close = _series()
    full = Stratejiler.TrendRiderLoose(high, low, close)
    cut = 300
    part = Stratejiler.TrendRiderLoose(high[:cut], low[:cut], close[:cut])
    assert full[:cut] == part[:cut]


def test_loose_produces_more_entries_than_strict():
    """Rejim filtresi kapalıyken aynı seride daha çok (veya eşit) alım olmalı."""
    high, low, close = _series(900)
    strict = Stratejiler.TrendRider(high, low, close)
    loose = Stratejiler.TrendRiderLoose(high, low, close)
    strict_buys = sum(1 for s in strict if s == "BUY")
    loose_buys = sum(1 for s in loose if s == "BUY")
    assert loose_buys >= strict_buys
    assert loose_buys > 0


def test_strict_and_loose_agree_while_regime_is_up():
    """Yükseliş rejiminde ikisi aynı sinyali üretmeli (fark yalnızca rejimde)."""
    high, low, close = _series(600)
    strict = Stratejiler.TrendRider(high, low, close)
    loose = Stratejiler.TrendRiderLoose(high, low, close)
    # Yükseliş bölgesi: 260–420. Burada ikisi de aynı olmalı.
    for i in range(300, 420):
        assert strict[i] == loose[i], f"mum {i}: {strict[i]} != {loose[i]}"


def test_loose_still_sells_on_lower_band_break():
    high, low, close = _series(600)
    loose = Stratejiler.TrendRiderLoose(high, low, close)
    # Düşüş bölgesinde (420+) satış sinyalleri olmalı.
    assert any(s == "SELL" for s in loose[420:])


def test_loose_returns_none_before_two_bars():
    """İlk iki mumda sinyal yok (kırılım bandı henüz oluşmaz)."""
    high, low, close = _series(300)
    loose = Stratejiler.TrendRiderLoose(high, low, close)
    assert loose[0] is None and loose[1] is None
    assert loose == Stratejiler._trend_rider(high, low, close, require_regime=False)


def test_loose_handles_short_input():
    assert Stratejiler.TrendRiderLoose([1.0] * 10, [1.0] * 10, [1.0] * 10) == [None] * 10
