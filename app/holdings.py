"""Borsadaki mevcut varlıkları okuma ve başlangıçta nakde çevirme yardımcıları.

Kullanıcı çoğu zaman hesabında **nakit değil coin** tutar (ör. 0.1 BTC + 500
XRP). Bot başlarken bu coinleri görmeli ve istenirse satıp elde ettiği nakdi
sermaye olarak kullanabilmelidir; aksi halde nakit 0 olduğu için hiç işlem
açamaz.

Bu modül **saftır**: bakiye sözlüğü ve fiyat sözlüğü alır, liste döndürür.
Ağ/borsa erişimi çağıran tarafta (motor, API) yapılır; böylece test edilebilir.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

# Çok küçük bakiyeler "toz" sayılır; satmaya değmez ve emir reddedilir.
DUST_USDT = 5.0

QUOTE_ASSETS = ("USDT", "BUSD", "FDUSD", "USDC", "TRY", "BTC", "ETH", "BNB")


def asset_of(coin: str) -> str:
    """``BTCUSDT`` → ``BTC``."""
    text = str(coin or "").upper()
    for quote in QUOTE_ASSETS:
        if text.endswith(quote) and len(text) > len(quote):
            return text[: -len(quote)]
    return text


def coin_of(asset: str, quote: str = "USDT") -> str:
    """``BTC`` → ``BTCUSDT``."""
    return f"{str(asset or '').upper()}{str(quote or 'USDT').upper()}"


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def spot_holdings(
    balances: Dict[str, Dict[str, Any]],
    prices: Dict[str, float],
    *,
    quote: str = "USDT",
    coins: Optional[Iterable[str]] = None,
    min_value: float = 0.0,
) -> List[Dict[str, Any]]:
    """Bakiyeleri okunabilir varlık listesine çevirir.

    ``balances``: ``{"BTC": {"free": 0.1, "locked": 0}}``
    ``prices``: ``{"BTCUSDT": 59000.0}``

    Dönen her satır: coin, asset, quantity, free, locked, price, value_usdt.
    Değeri ``min_value`` altında kalanlar (toz) listelenmez. Fiyatı bilinmeyen
    varlık atlanır (değeri hesaplanamaz). Stablecoin/nakit satırları **dahil
    edilmez**; onlar zaten nakittir.
    """
    wanted = {str(c).upper() for c in coins} if coins else None
    rows: List[Dict[str, Any]] = []
    for asset, entry in (balances or {}).items():
        asset = str(asset or "").upper()
        if not asset or asset == quote or asset in QUOTE_ASSETS[:1]:
            continue
        if asset in {"USDC", "BUSD", "FDUSD", "DAI", "TUSD"}:
            continue
        free = _num((entry or {}).get("free"))
        locked = _num((entry or {}).get("locked"))
        quantity = free + locked
        if quantity <= 0:
            continue
        coin = coin_of(asset, quote)
        if wanted is not None and coin not in wanted:
            continue
        price = _num(prices.get(coin))
        value = quantity * price
        if price <= 0 or value < max(0.0, min_value):
            continue
        rows.append(
            {
                "coin": coin,
                "asset": asset,
                "quantity": round(quantity, 12),
                "free": round(free, 12),
                "locked": round(locked, 12),
                "price": round(price, 10),
                "value_usdt": round(value, 2),
            }
        )
    rows.sort(key=lambda item: item["value_usdt"], reverse=True)
    return rows


def liquidation_targets(
    holdings: List[Dict[str, Any]],
    *,
    min_value: float = DUST_USDT,
) -> List[Dict[str, Any]]:
    """Satılacak varlıklar: serbest miktarı olan ve toz olmayanlar.

    Kilitli (açık emirde) miktar satılamaz; yalnızca ``free`` kullanılır.
    """
    targets: List[Dict[str, Any]] = []
    for row in holdings or []:
        free = _num(row.get("free"))
        price = _num(row.get("price"))
        if free <= 0 or price <= 0:
            continue
        if free * price < min_value:
            continue
        targets.append({**row, "sell_quantity": round(free, 12)})
    return targets


def total_value(holdings: List[Dict[str, Any]]) -> float:
    return round(sum(_num(row.get("value_usdt")) for row in holdings or []), 2)
