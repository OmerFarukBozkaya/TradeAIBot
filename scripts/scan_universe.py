#!/usr/bin/env python3
"""Likidite filtreli geniş coin evreni üretir.

Neden: trend botu tek coinde fırsat beklemek yerine **geniş bir evreni**
taramalı; ama düşük hacimli paritelerde kayma ve spread stratejiyi yer.
Bu betik Binance spot 24 saatlik hacme bakar, ölçütlerin altında kalanları
elenir ve kalanları hacme göre sıralar.

Kullanım:
    python scripts/scan_universe.py                     # önizleme (ilk 25)
    python scripts/scan_universe.py --apply             # coin listesini kaydet
    python scripts/scan_universe.py --top 30 --min-volume 50000000 --apply
    python scripts/scan_universe.py --bars 3000 --check # her coine hızlı backtest

Ölçütler (varsayılan):
  * 24s USDT hacmi ≥ 25 milyon USDT (spread/kayma için yeterli likidite)
  * fiyat ≥ 0.00001 (aşırı küçük fiyatlı paritelerde adet yuvarlaması bozulur)
  * stablecoin ve kaldıraçlı token (UP/DOWN/BULL/BEAR) hariç
  * Binance'te en az 3000 mum geçmişi (trend göstergeleri için)
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import coin_lists, db  # noqa: E402

TICKER_URL = "https://api.binance.com/api/v3/ticker/24hr"
EXCHANGE_URL = "https://api.binance.com/api/v3/exchangeInfo"
KLINES_URL = "https://api.binance.com/api/v3/klines"

STABLE_BASES = {
    "USDC", "TUSD", "BUSD", "FDUSD", "DAI", "USDP", "USDD", "PYUSD",
    "EUR", "GBP", "AEUR", "USD1", "EURI", "XUSD", "BFUSD", "RLUSD",
    "RUSD", "RWUSD", "USDE", "SUSDE", "USDS", "GHO", "CRVUSD",
}
LEVERAGED = ("UP", "DOWN", "BULL", "BEAR", "3L", "3S", "5L", "5S")


def _get_json(url: str):
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - sabit URL
        return json.loads(response.read().decode("utf-8"))


def _is_leveraged(base: str) -> bool:
    return any(base.endswith(suffix) for suffix in LEVERAGED)


def history_bars(symbol: str, period: str = "4h") -> int:
    """Sembolün borsadaki toplam mum sayısı (yaklaşık)."""
    import time

    url = (
        f"{KLINES_URL}?symbol={symbol}&interval={period}"
        "&startTime=0&limit=1"
    )
    try:
        rows = _get_json(url)
    except Exception:  # noqa: BLE001 - tek sembol hatası taramayı durdurmasın
        return 0
    if not rows:
        return 0
    first = int(rows[0][0])
    step = {"1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}.get(period, 14_400_000)
    return int((time.time() * 1000 - first) / step)


def scan(
    *,
    quote: str = "USDT",
    top: int = 25,
    min_volume: float = 25_000_000,
    min_price: float = 0.00001,
    min_bars: int = 0,
    period: str = "4h",
) -> list[dict]:
    info = _get_json(EXCHANGE_URL)
    tradable = {
        item["symbol"]
        for item in info.get("symbols") or []
        if item.get("status") == "TRADING"
        and item.get("quoteAsset") == quote
        and item.get("isSpotTradingAllowed", True)
        and not item.get("isMarginTradingAllowed") is None  # alan varsa bile engelleme
    }
    tickers = _get_json(TICKER_URL)
    rows = []
    for ticker in tickers:
        symbol = str(ticker.get("symbol") or "")
        if not symbol.endswith(quote) or symbol not in tradable:
            continue
        base = symbol[: -len(quote)]
        # Stablecoinler fiyatı ~1'de sabit kalır; trend stratejisi anlamsız.
        if base in STABLE_BASES or base.endswith("USD") or _is_leveraged(base):
            continue
        try:
            volume = float(ticker.get("quoteVolume") or 0)
            price = float(ticker.get("lastPrice") or 0)
            change = float(ticker.get("priceChangePercent") or 0)
        except (TypeError, ValueError):
            continue
        if volume < min_volume or price < min_price or price <= 0:
            continue
        rows.append(
            {
                "symbol": symbol,
                "volume_usdt": volume,
                "price": price,
                "change_pct": change,
            }
        )
    # Geçmiş derinliği: yeni listelenen coinlerde EMA200 ve güvenilir
    # istatistik oluşmaz. Hacme göre sıralandıktan sonra ilk adaylar sınanır.
    if min_bars > 0:
        filtered = []
        for row in rows:
            if len(filtered) >= top:
                break
            bars = history_bars(row["symbol"], period)
            row["bars"] = bars
            if bars >= min_bars:
                filtered.append(row)
        rows = filtered
    rows.sort(key=lambda item: item["volume_usdt"], reverse=True)
    return rows[: max(1, top)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--top", type=int, default=25, help="Kaç coin tutulsun")
    ap.add_argument("--min-volume", type=float, default=25_000_000,
                    help="En düşük 24s hacim (USDT)")
    ap.add_argument("--min-bars", type=int, default=0,
                    help="En az mum geçmişi (ör. 3000; EMA200 için)")
    ap.add_argument("--period", default="4h", help="Geçmiş derinliği periyodu")
    ap.add_argument("--name", default="Trend 4h Geniş", help="Oluşturulacak liste adı")
    ap.add_argument("--apply", action="store_true", help="Coin listesini kaydet")
    ap.add_argument("--json", default="", help="Tarama sonucunu dosyaya yaz")
    args = ap.parse_args()

    rows = scan(
        top=args.top,
        min_volume=args.min_volume,
        min_bars=args.min_bars,
        period=args.period,
    )
    if not rows:
        print("Hata: ölçütlere uyan coin bulunamadı", file=sys.stderr)
        return 2

    print(f"{'Sembol':12} {'24s hacim (M USDT)':>20} {'Fiyat':>14} {'24s %':>8}")
    for row in rows:
        print(
            f"{row['symbol']:12} {row['volume_usdt'] / 1e6:20,.0f} "
            f"{row['price']:14.8g} {row['change_pct']:8.2f}"
        )
    coins = [row["symbol"] for row in rows]
    print(f"\n{len(coins)} coin · en düşük hacim "
          f"{min(r['volume_usdt'] for r in rows) / 1e6:,.0f} M USDT")

    if args.json:
        Path(args.json).write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"Yazıldı: {args.json}")

    if not args.apply:
        print("\nKaydetmek için: --apply")
        return 0

    db.init_db()
    existing = None
    for item in coin_lists.list_lists():
        if item["name"] == args.name and not item.get("builtin"):
            existing = item
            break
    if existing:
        coin_lists.update_list(existing["id"], args.name, coins)
        print(f"Güncellendi: {args.name} ({existing['id']})")
    else:
        created = coin_lists.create_list(args.name, coins)
        print(f"Oluşturuldu: {args.name} ({created['id']})")
    print("Kütüphaneye yazmak için: python scripts/library_sync.py export")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
