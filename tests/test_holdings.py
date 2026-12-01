"""Borsadaki varlıkları okuma ve başlangıçta nakde çevirme (saf mantık)."""

from __future__ import annotations

from app import holdings as h


BALANCES = {
    "BTC": {"free": 0.0521, "locked": 0.0},
    "XRP": {"free": 500.0, "locked": 0.0},
    "USDT": {"free": 3.5, "locked": 0.0},
    "ETH": {"free": 0.0, "locked": 0.0},
    "DOGE": {"free": 10000.0, "locked": 0.0},  # fiyatı yok → atlanır
    "BNB": {"free": 0.001, "locked": 0.0},  # toz
}
PRICES = {"BTCUSDT": 59000.0, "XRPUSDT": 0.94, "BNBUSDT": 550.0}


def test_asset_and_coin_conversion():
    assert h.asset_of("BTCUSDT") == "BTC"
    assert h.asset_of("XRPUSDT") == "XRP"
    assert h.asset_of("ETHBTC") == "ETH"
    assert h.coin_of("BTC") == "BTCUSDT"


def test_holdings_lists_only_priced_non_stable_assets():
    rows = h.spot_holdings(BALANCES, PRICES)
    coins = [row["coin"] for row in rows]
    assert coins == ["BTCUSDT", "XRPUSDT", "BNBUSDT"]
    assert "USDT" not in coins
    btc = next(row for row in rows if row["coin"] == "BTCUSDT")
    assert btc["quantity"] == 0.0521
    assert btc["value_usdt"] == round(0.0521 * 59000.0, 2)


def test_holdings_sorted_by_value():
    rows = h.spot_holdings(BALANCES, PRICES)
    values = [row["value_usdt"] for row in rows]
    assert values == sorted(values, reverse=True)


def test_holdings_can_be_limited_to_coin_list():
    rows = h.spot_holdings(BALANCES, PRICES, coins=["XRPUSDT"])
    assert [row["coin"] for row in rows] == ["XRPUSDT"]


def test_min_value_filters_dust():
    rows = h.spot_holdings(BALANCES, PRICES, min_value=10.0)
    assert [row["coin"] for row in rows] == ["BTCUSDT", "XRPUSDT"]


def test_liquidation_targets_skips_dust_and_locked():
    holdings = [
        {"coin": "BTCUSDT", "free": 0.05, "price": 59000.0, "value_usdt": 2950.0},
        {"coin": "XRPUSDT", "free": 500.0, "price": 0.94, "value_usdt": 470.0},
        {"coin": "BNBUSDT", "free": 0.001, "price": 550.0, "value_usdt": 0.55},
        {"coin": "SOLUSDT", "free": 0.0, "locked": 2.0, "price": 70.0,
         "value_usdt": 140.0},
    ]
    targets = h.liquidation_targets(holdings)
    coins = [row["coin"] for row in targets]
    assert coins == ["BTCUSDT", "XRPUSDT"]
    assert targets[0]["sell_quantity"] == 0.05


def test_liquidation_targets_empty_when_nothing_to_sell():
    assert h.liquidation_targets([]) == []
    assert h.liquidation_targets([{"coin": "BTCUSDT", "free": 0.0}]) == []


def test_total_value():
    rows = h.spot_holdings(BALANCES, PRICES)
    assert h.total_value(rows) == round(sum(r["value_usdt"] for r in rows), 2)
    assert h.total_value([]) == 0.0


def test_unknown_asset_is_ignored():
    rows = h.spot_holdings({"XXX": {"free": 5.0}}, {})
    assert rows == []
