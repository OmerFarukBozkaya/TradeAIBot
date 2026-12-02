"""HHV/LLV: kapanış zirvesi ve dibi indikatörleri."""

from __future__ import annotations

from app.strategies.compiler import compile_strategy
from app.strategies.registry import INDICATORS, IndicatorCache


def _data(closes):
    n = len(closes)
    return {
        "opendate": [i * 14_400_000 for i in range(n)],
        "open": list(closes),
        "high": list(closes),
        "low": list(closes),
        "close": list(closes),
        "volume_coin": [1.0] * n,
        "volume_usdt": [1_000.0] * n,
    }


def test_hhv_is_rolling_max_of_close():
    values = INDICATORS["HHV"]["fn"](_data([1, 2, 3, 4, 5, 4, 3]), {"length": 3})
    assert values["value"] == [None, None, 3, 4, 5, 5, 5]


def test_llv_is_rolling_min_of_close():
    values = INDICATORS["LLV"]["fn"](_data([5, 4, 3, 2, 1, 2, 3]), {"length": 3})
    assert values["value"] == [None, None, 3, 2, 1, 1, 1]


def test_hhv_minimum_length_is_two():
    values = INDICATORS["HHV"]["fn"](_data([1, 5, 2]), {"length": 1})
    assert values["value"] == [None, 5, 5]


def test_hhv_llv_in_catalog():
    assert INDICATORS["HHV"]["outputs"] == ["value"]
    assert INDICATORS["LLV"]["outputs"] == ["value"]
    assert INDICATORS["HHV"]["params"][0]["name"] == "length"


def _breakout_definition():
    hhv = {"type": "indicator", "id": "HHV", "params": {"length": 5},
           "output": "value"}
    return {
        "name": "HHV test",
        "buy": {"logic": "AND", "conditions": [
            {"left": {"type": "price", "field": "close"}, "op": "gt",
             "right": {"type": "offset", "shift": 1, "operand": hhv}},
        ]},
        "sell": {"logic": "AND", "conditions": [
            {"left": {"type": "price", "field": "close"}, "op": "lt",
             "right": {"type": "indicator", "id": "EMA",
                       "params": {"length": 3}, "output": "value"}},
        ]},
    }


def test_breakout_strategy_fires_on_new_high():
    closes = [10.0] * 10 + [11.0, 12.0, 13.0]
    data = _data(closes)
    strategy = compile_strategy(_breakout_definition(), "t")
    strategy.warmup = 0
    # Son kapanış önceki 5 kapanışın zirvesinin üzerinde → AL sinyali.
    result = strategy.evaluate_at(data, IndicatorCache(data), len(closes) - 1)
    assert result["buy"] is True


def test_breakout_strategy_quiet_inside_range():
    closes = [10.0] * 10 + [9.0, 9.5, 9.2]
    data = _data(closes)
    strategy = compile_strategy(_breakout_definition(), "t")
    strategy.warmup = 0
    result = strategy.evaluate_at(data, IndicatorCache(data), len(closes) - 1)
    assert result["buy"] is False
