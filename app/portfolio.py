"""Dinamik sermaye dağıtımı ve "inanç" (conviction) tabanlı pozisyon boyutu.

Sorun
-----
Sermayeyi sabit N parçaya bölmek iki uçtan da kötü:

* Coin sayısı artınca her dilim küçülür, borsa minimum emir tutarının altına
  düşer ve hiç pozisyon açılamaz.
* Fırsat çıkmayan coinlerin dilimi boşta beklerken, fırsat çıkan coin
  sermayenin yalnızca 1/N'ini kullanabilir.

Çözüm
-----
Tek bir **bütçe havuzu** tutulur. Bot yalnızca sinyal gelen coine para ayırır:
her giriş, özkaynağın `allocation_pct` kadarı (ayarlanabilir) ile açılır ve
inanç puanı yüksekse daha büyük, düşükse daha küçük boyutta girilir. Açık
pozisyonların toplamı `max_exposure_pct` ile, boşta kalması gereken nakit
`reserve_pct` ile sınırlanır.

Inanç puanı (0–1)
-----------------
Giriş sinyalinin "ne kadar güvenilir" olduğunu **ölçülebilir** faktörlerden
üretir: trend gücü (ADX), hacim onayı, BTC'ye göre göreli güç ve trend
dizilimi. Ağırlıklar sabittir; gizli parametre eklenmez.

Bu modül saftır: girdi alır, sayı döndürür. Canlı motor, backtest ve testler
aynı fonksiyonları kullanır.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# Hedef oynaklık (ATR yüzdesi). 4h kriptoda ~%2,5 normal sayılır.
DEFAULT_TARGET_ATR_PCT = 2.5

# Varsayılanlar: tek pozisyon + tam özkaynak = eski davranış.
DEFAULT_PORTFOLIO: Dict[str, Any] = {
    "max_positions": 1,
    "allocation_pct": 100.0,
    "max_exposure_pct": 100.0,
    "reserve_pct": 0.0,
    "min_conviction": 0.0,
    "min_rr": 0.0,
    "conviction_sizing": False,
    "conviction_min_mult": 0.5,
    "conviction_max_mult": 1.5,
    "vol_targeting": True,
    "target_atr_pct": DEFAULT_TARGET_ATR_PCT,
    "correlation_guard": True,
    "max_correlation": 0.85,
    # Kazanan pozisyona kademeli ekleme (pyramiding). 0 = kapalı.
    "pyramid_atr": 0.0,
    "pyramid_max": 0,
    "pyramid_fraction": 0.5,
    # Mutlak momentum filtresi: son N mumda bu yüzden az yükselen adayı ele.
    "momentum_lookback": 0,
    "momentum_min_pct": 0.0,
    # Yatay kesit momentum: adayları N-mum getirisine göre sırala,
    # yalnızca en güçlü `cross_sectional_top` kadarını işleme al.
    "cross_sectional_top": 0,
    "cross_sectional_lookback": 60,
}

# Inanç puanı bileşenlerinin ağırlıkları (toplam 1.0).
_W_ADX = 0.35
_W_VOLUME = 0.25
_W_RS = 0.25
_W_TREND = 0.15

# Volatilite rejimi: ortalama ATR yüzdesinin kaç katı "yüksek oynaklık" sayılır.
_VOL_HIGH_RATIO = 1.5
_VOL_EXTREME_RATIO = 2.5


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def portfolio_config(risk: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Risk bloğundaki portföy ayarlarını güvenli aralığa çeker."""
    raw = risk or {}
    cfg = dict(DEFAULT_PORTFOLIO)
    cfg["max_positions"] = int(_clamp(_num(raw.get("max_positions"), 1), 1, 50))
    cfg["allocation_pct"] = _clamp(_num(raw.get("allocation_pct"), 100), 1, 100)
    cfg["max_exposure_pct"] = _clamp(_num(raw.get("max_exposure_pct"), 100), 1, 100)
    cfg["reserve_pct"] = _clamp(_num(raw.get("reserve_pct"), 0), 0, 95)
    cfg["min_conviction"] = _clamp(_num(raw.get("min_conviction"), 0), 0, 1)
    cfg["min_rr"] = _clamp(_num(raw.get("min_rr"), 0), 0, 20)
    cfg["conviction_sizing"] = bool(raw.get("conviction_sizing"))
    cfg["conviction_min_mult"] = _clamp(
        _num(raw.get("conviction_min_mult"), 0.5), 0.05, 1.0
    )
    cfg["conviction_max_mult"] = _clamp(
        _num(raw.get("conviction_max_mult"), 1.5), 1.0, 5.0
    )
    if cfg["conviction_max_mult"] < cfg["conviction_min_mult"]:
        cfg["conviction_max_mult"] = cfg["conviction_min_mult"]
    # Oynaklık hedefleme ve korelasyon koruması yalnızca portföy modunda
    # anlamlı; yine de ayarlar okunur (motor `multi_position` ile sınırlar).
    cfg["vol_targeting"] = bool(raw.get("vol_targeting", True))
    cfg["target_atr_pct"] = _clamp(
        _num(raw.get("target_atr_pct"), DEFAULT_TARGET_ATR_PCT), 0.3, 20.0
    )
    cfg["correlation_guard"] = bool(raw.get("correlation_guard", True))
    cfg["max_correlation"] = _clamp(_num(raw.get("max_correlation"), 0.85), 0.0, 1.0)
    cfg["pyramid_atr"] = _clamp(_num(raw.get("pyramid_atr"), 0.0), 0.0, 50.0)
    cfg["pyramid_max"] = int(_clamp(_num(raw.get("pyramid_max"), 0), 0, 10))
    cfg["pyramid_fraction"] = _clamp(
        _num(raw.get("pyramid_fraction"), 0.5), 0.05, 2.0
    )
    cfg["momentum_lookback"] = int(_clamp(_num(raw.get("momentum_lookback"), 0), 0, 500))
    cfg["momentum_min_pct"] = _clamp(
        _num(raw.get("momentum_min_pct"), 0.0), -100.0, 1000.0
    )
    cfg["cross_sectional_top"] = int(
        _clamp(_num(raw.get("cross_sectional_top"), 0), 0, 50)
    )
    cfg["cross_sectional_lookback"] = int(
        _clamp(_num(raw.get("cross_sectional_lookback"), 60), 5, 500)
    )
    return cfg


def is_portfolio(cfg: Dict[str, Any]) -> bool:
    """Çoklu pozisyon / dinamik dağıtım devrede mi?"""
    return (
        int(cfg.get("max_positions") or 1) > 1
        or bool(cfg.get("conviction_sizing"))
        or float(cfg.get("allocation_pct") or 100) < 100
    )


# ---------------------------------------------------------------------------
# Inanç puanı
# ---------------------------------------------------------------------------
def conviction_score(
    *,
    adx: Optional[float] = None,
    volume_ratio: Optional[float] = None,
    relative_strength_pct: Optional[float] = None,
    price_above_ema50: Optional[bool] = None,
    ema50_above_ema200: Optional[bool] = None,
) -> float:
    """Girişin güven puanı (0 = zayıf, 1 = güçlü).

    Bileşenler:

    * **ADX** (0,35): 18 altı zayıf, 40 üstü güçlü trend.
    * **Hacim** (0,25): 20 mum ortalamasının 1× → 2,5× aralığı.
    * **Göreli güç** (0,25): coinin son 60 mumu BTC'den kaç puan iyi
      (%0 → 0, %10+ → 1).
    * **Trend dizilimi** (0,15): fiyat > EMA50 ve EMA50 > EMA200.

    Eksik (``None``) bileşen **nötr** sayılır (0,5); böylece veri eksikliği
    puanı yapay olarak sıfırlamaz.
    """
    adx_part = 0.5
    if adx is not None:
        adx_part = _clamp((_num(adx) - 18.0) / 22.0, 0.0, 1.0)

    volume_part = 0.5
    if volume_ratio is not None:
        volume_part = _clamp((_num(volume_ratio) - 1.0) / 1.5, 0.0, 1.0)

    rs_part = 0.5
    if relative_strength_pct is not None:
        rs_part = _clamp(_num(relative_strength_pct) / 10.0, 0.0, 1.0)

    trend_part = 0.5
    if price_above_ema50 is not None or ema50_above_ema200 is not None:
        score = 0.0
        score += 0.5 if price_above_ema50 else 0.0
        score += 0.5 if ema50_above_ema200 else 0.0
        trend_part = score

    total = (
        _W_ADX * adx_part
        + _W_VOLUME * volume_part
        + _W_RS * rs_part
        + _W_TREND * trend_part
    )
    return round(_clamp(total, 0.0, 1.0), 4)


def conviction_multiplier(score: float, cfg: Dict[str, Any]) -> float:
    """İnanç puanını pozisyon çarpanına çevirir.

    ``conviction_sizing`` kapalıysa 1,0 döner (eski sabit boyut davranışı).
    """
    if not cfg.get("conviction_sizing"):
        return 1.0
    low = float(cfg.get("conviction_min_mult") or 0.5)
    high = float(cfg.get("conviction_max_mult") or 1.5)
    return round(low + _clamp(float(score or 0.0), 0.0, 1.0) * (high - low), 4)


# ---------------------------------------------------------------------------
# İşlem öncesi risk / ödül
# ---------------------------------------------------------------------------
def reward_risk(entry: float, stop: Optional[float], target: Optional[float]) -> Optional[float]:
    """Tahmini ödül/risk oranı. Geçersiz girdide ``None``."""
    try:
        entry = float(entry)
        stop = float(stop)  # type: ignore[arg-type]
        target = float(target)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if entry <= 0 or stop <= 0 or target <= 0:
        return None
    risk = entry - stop
    reward = target - entry
    if risk <= 0 or reward <= 0:
        return None
    return round(reward / risk, 3)


def expected_target(
    entry: float, atr: float, risk: Optional[Dict[str, Any]]
) -> Optional[float]:
    """Kâr al tanımlı değilse trend takibinin beklenen hedefi.

    Trend takibinde sabit hedef yoktur; ödül tahmini için **takipli stop
    mesafesi** (``trail_atr``) kullanılır: trend en az bir takipli stop kadar
    ilerlediğinde kâr koruma devreye girer. Bu, "gerçekçi ilk hedef"tir.
    """
    entry = float(entry or 0)
    atr = float(atr or 0)
    if entry <= 0:
        return None
    if risk is not None and risk.get("take_profit") is not False:
        tp_atr = _num(risk.get("take_profit_atr"))
        tp_pct = _num(risk.get("take_profit_pct"))
        targets = []
        if tp_atr > 0 and atr > 0:
            targets.append(entry + tp_atr * atr)
        if tp_pct > 0:
            targets.append(entry * (1 + tp_pct / 100))
        if targets:
            return min(targets)
    trail_atr = _num(risk.get("trail_atr") if risk else 0.0)
    if trail_atr > 0 and atr > 0:
        return entry + trail_atr * atr
    return None


# ---------------------------------------------------------------------------
# Sermaye dağıtımı
# ---------------------------------------------------------------------------
def plan_budget(
    *,
    equity: float,
    cash: float,
    open_value: float,
    open_count: int,
    cfg: Dict[str, Any],
    conviction: float = 0.5,
    regime_mult: float = 1.0,
    vol_scale: float = 1.0,
) -> float:
    """Yeni bir pozisyon için ayrılacak USDT.

    Sıra: inanç çarpanı → rejim çarpanı → oynaklık hedefi → toplam açık risk
    tavanı → nakit rezervi. Uygun yer yoksa 0 döner (bot nakitte bekler).

    Bu fonksiyon **risk bazlı** boyutun yerini almaz; motor ayrıca
    ``risk_per_trade_pct`` ile stop mesafesine göre üst sınır uygular ve
    ikisinin **küçüğünü** kullanır.
    """
    equity = max(0.0, _num(equity))
    cash = max(0.0, _num(cash))
    open_value = max(0.0, _num(open_value))
    if equity <= 0:
        return 0.0
    if int(open_count) >= int(cfg.get("max_positions") or 1):
        return 0.0

    base = equity * float(cfg.get("allocation_pct") or 100) / 100.0
    budget = (
        base
        * conviction_multiplier(conviction, cfg)
        * _clamp(_num(regime_mult, 1.0), 0.0, 1.0)
        * _clamp(_num(vol_scale, 1.0), 0.25, 2.0)
    )

    # Toplam açık pozisyon tavanı: sermayenin tamamı tek anda riske atılmaz.
    max_exposure = equity * float(cfg.get("max_exposure_pct") or 100) / 100.0
    room = max_exposure - open_value
    budget = min(budget, max(0.0, room))

    # Boşta kalması istenen nakit.
    reserve = equity * float(cfg.get("reserve_pct") or 0) / 100.0
    spendable = cash - reserve
    budget = min(budget, max(0.0, spendable))

    return round(max(0.0, budget), 8)


def regime_multiplier(
    *, btc_risk_on: bool = True, atr_pct: Optional[float] = None, baseline_atr_pct: Optional[float] = None
) -> float:
    """Piyasa koşullarına göre pozisyon iştahı.

    * BTC risk-off → 0 (yeni giriş yok; asıl filtre motorda da uygulanır).
    * Oynaklık normalin 2,5 katı → 0,4 (kriz anında küçük gir).
    * 1,5 katı → 0,7.
    * Aksi halde 1,0.
    """
    if not btc_risk_on:
        return 0.0
    if atr_pct is None or baseline_atr_pct is None:
        return 1.0
    baseline = _num(baseline_atr_pct)
    current = _num(atr_pct)
    if baseline <= 0 or current <= 0:
        return 1.0
    ratio = current / baseline
    if ratio >= _VOL_EXTREME_RATIO:
        return 0.4
    if ratio >= _VOL_HIGH_RATIO:
        return 0.7
    return 1.0


# ---------------------------------------------------------------------------
# Oynaklık hedefleme
# ---------------------------------------------------------------------------
def volatility_scale(
    atr_pct: Optional[float],
    target_atr_pct: float = DEFAULT_TARGET_ATR_PCT,
    *,
    min_scale: float = 0.4,
    max_scale: float = 1.5,
) -> float:
    """Oynaklığı hedefe çeken pozisyon çarpanı (volatility targeting).

    Profesyonel trend fonlarının standart uygulaması: **risk sabit, oynaklık
    değişken**. Coin sakinse pozisyon büyür, çok oynaksa küçülür; böylece her
    pozisyonun portföye katkısı yaklaşık eşit olur.

        çarpan = hedef_ATR% / güncel_ATR%

    Sınırlar (varsayılan 0,4–1,5) aşırı boyutlanmayı ve ATR'nin sıfıra
    yaklaştığı durumlarda sonsuz çarpanı engeller. Veri yoksa 1,0.
    """
    current = _num(atr_pct)
    target = _num(target_atr_pct)
    if current <= 0 or target <= 0:
        return 1.0
    return round(_clamp(target / current, min_scale, max_scale), 4)


# ---------------------------------------------------------------------------
# Korelasyon koruması
# ---------------------------------------------------------------------------
def correlation(a: list[float], b: list[float]) -> Optional[float]:
    """İki getiri serisinin Pearson korelasyonu (-1..1). Yetersiz veride None."""
    n = min(len(a), len(b))
    if n < 10:
        return None
    xa = [float(v) for v in a[-n:]]
    xb = [float(v) for v in b[-n:]]
    ma = sum(xa) / n
    mb = sum(xb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(xa, xb))
    va = sum((x - ma) ** 2 for x in xa)
    vb = sum((y - mb) ** 2 for y in xb)
    if va <= 0 or vb <= 0:
        return None
    return round(cov / (va ** 0.5 * vb ** 0.5), 4)


def correlation_blocked(
    candidate: list[float],
    open_series: dict[str, list[float]],
    *,
    threshold: float = 0.85,
    min_overlap: int = 20,
) -> Optional[tuple[str, float]]:
    """Aday, açık pozisyonlardan biriyle aşırı korele mi?

    Altcoinler BTC'ye yüksek korelasyonla bağlıdır; aynı anda 6 yüksek-beta
    altcoin tutmak "6 pozisyon" değil "tek yönlü tek bahis"tir. Eşiğin
    üstündeki aday **engellenir** ve (coin, korelasyon) döner.

    Veri yetersizse engelleme yapılmaz (``None``).
    """
    if not open_series:
        return None
    for coin, series in open_series.items():
        value = correlation(candidate, series)
        if value is None:
            continue
        overlap = min(len(candidate), len(series))
        if overlap < min_overlap:
            continue
        if value >= threshold:
            return (str(coin), value)
    return None


def returns_from_closes(closes: list[float], length: int = 60) -> list[float]:
    """Kapanış serisinden son ``length`` mumun yüzde getirileri."""
    values = [float(v) for v in closes if v is not None]
    if len(values) < 2:
        return []
    window = values[-(length + 1):]
    out = []
    for previous, current in zip(window, window[1:]):
        if previous > 0:
            out.append(current / previous - 1.0)
    return out

