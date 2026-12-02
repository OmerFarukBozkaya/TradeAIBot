from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app import db, bot_state
from app import coin_lists
from app import live_prices
from app.config import LOG_DIR, settings
from app.security import verify_user_password
from app.strategies.service import build_evaluator, get_custom, normalize_specs

router = APIRouter()


class BotBody(BaseModel):
    name: str
    period: str
    strategies: List[Any]
    coins: List[str] = []
    coin_list_id: Optional[str] = None
    cash: float = settings.DEFAULT_CASH
    mode: str = "paper"
    asset_class: str = ""
    risk: Dict[str, Any] = {}
    filters: Dict[str, Any] = {}
    auto_restart: bool = True
    max_position_pct: float = 100
    # Başlangıçta eldeki coinleri satıp nakdi sermaye yap.
    liquidate_on_start: bool = False
    liquidate_coins: List[str] = []
    password: Optional[str] = None
    confirm: Optional[str] = None


class RecommendedBotsBody(BaseModel):
    """Dashboard'dan ölçülmüş kurulumu tek tıkla oluşturma.

    ``portfolio=True`` (varsayılan): tek bot, ortak bütçe, fırsat başına
    dağıtım. ``False``: her coin için ayrı bot (sermayenin 1/N'i).

    ``max_positions`` / ``allocation_pct`` ``None`` ise **preset değeri**
    kullanılır; verilirse kullanıcı değeri geçerlidir.
    """

    cash: float = 1000.0
    mode: str = "paper"
    risk: Optional[float] = None
    prefix: str = ""
    portfolio: bool = True
    max_positions: Optional[int] = None
    allocation_pct: Optional[float] = None
    wide: bool = False
    liquidate_on_start: bool = False
    period: str = "4h"
    # `TrendRiderLoose`: coinin kendi EMA rejim filtresi kapalı → ~%31 daha
    # çok işlem, üç pencerede de pozitif, ama drawdown daha yüksek.
    aggressive: bool = False


class PromoteBody(BaseModel):
    password: Optional[str] = None
    confirm: Optional[str] = None


class ModeBody(BaseModel):
    mode: str


class ActionBody(BaseModel):
    password: Optional[str] = None


class DuplicateBody(BaseModel):
    name: Optional[str] = None
    mode: Optional[str] = None


class SellBody(BaseModel):
    password: Optional[str] = None
    price: Optional[float] = None
    note: Optional[str] = None


def _builtin_label(name: str) -> str:
    from app.strategies.service import list_builtin

    for item in list_builtin(include_archived=True):
        if item["name"] == name:
            return item.get("label") or name
    return name


def _find_custom(spec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Özel stratejiyi kimlikle, bulunamazsa adla arar.

    Kütüphaneden içe aktarılan stratejinin kimliği sabittir; ancak kullanıcı
    stratejiyi panelden silip yeniden oluşturursa kimlik değişir. Ad yedeği
    preset'in çalışmaya devam etmesini sağlar.
    """
    item = get_custom(str(spec.get("id") or ""))
    if item:
        return item
    wanted = str(spec.get("name") or "").strip().lower()
    if not wanted:
        return None
    from app.strategies.service import list_custom

    for candidate in list_custom(include_archived=False):
        if str(candidate.get("name") or "").strip().lower() == wanted:
            return candidate
    return None


def _strategy_spec(strategy: Any) -> Dict[str, Any]:
    """Preset'teki strateji tanımını bot konfigürasyonu biçimine çevirir.

    Presetler hazır (``"TrendRider"``) veya özel (``{"type": "custom",
    "id": ...}``) strateji kullanabilir. Özel strateji tanımı burada
    çözümlenir; böylece bot oluşturulurken sürüm sabitlenir.
    """
    if isinstance(strategy, dict):
        spec = dict(strategy)
    else:
        spec = {"type": "builtin", "name": str(strategy or "TrendRider")}
    kind = spec.get("type") or spec.get("kind") or "builtin"
    if kind == "custom":
        item = _find_custom(spec)
        if not item:
            raise HTTPException(
                400,
                "Özel strateji bulunamadı: "
                f"{spec.get('id') or spec.get('name')}",
            )
        spec = {
            "type": "custom",
            "id": item["id"],
            "version": item["version"],
            "name": item["name"],
            "label": item["name"],
        }
    else:
        name = spec.get("name") or "TrendRider"
        spec = {"type": "builtin", "name": name, "label": _builtin_label(name)}
    return spec


# Ölçülmüş 4h kurulumu (docs/STRATEGY_4H.md). Dashboard'daki "Önerilen
# Botlar" düğmesi bu değerlerle bot oluşturur.
RECOMMENDED_COINS = [
    "BTCUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT",
    "SUIUSDT", "ENAUSDT", "WLDUSDT", "PEPEUSDT",
]

# Periyoda göre ölçülmüş kurulumlar. "Önerilen Botlar" penceresi bunlardan
# birini seçtirir. Sayılar `docs/STRATEGY_15M.md` ve `docs/STRATEGY_4H.md`
# içindeki ölçümlerden gelir; aynı takvim penceresinde (≈1,5 yıl) kıyaslanmıştır.
RECOMMENDED_PRESETS: Dict[str, Dict[str, Any]] = {
    "4h": {
        "label": "4h — ana strateji (en iyi risk/getiri)",
        "period": "4h",
        "coins": RECOMMENDED_COINS,
        "coin_list": "Trend 4h",
        "risk": {
            "stop_atr": 3.0,
            "trail_atr": 6.0,
            "trail_after_pct": 10.0,
            "breakeven_pct": 20.0,
            "profit_exit_donchian": 10,
            "cooldown": 5,
            "take_profit": False,
        },
        "portfolio": {
            "max_positions": 6,
            "allocation_pct": 16.0,
            "min_conviction": 0.45,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "vol_targeting": True,
            "target_atr_pct": 2.5,
            "correlation_guard": True,
            "max_correlation": 0.85,
        },
        "risk_pct": 4.0,
        "expected": (
            "üç pencerede +%17 / +%22 / −%5 · en kötü DD %25 · "
            "en tutarlı periyot"
        ),
        "warning": "",
    },
    "4h-yogun": {
        "label": "4h Yoğun — daha yüksek getiri (daha derin düşüş)",
        "period": "4h",
        "coins": RECOMMENDED_COINS,
        "coin_list": "Trend 4h",
        "risk": {
            "stop_atr": 3.0,
            "trail_atr": 6.0,
            "trail_after_pct": 10.0,
            "breakeven_pct": 20.0,
            # Kâr korumayı 10 → 20: trendleri daha uzun tutar. Ölçümde bu tek
            # değişiklik getiriyi +%9,8 artırdı (gerçek kenar).
            "profit_exit_donchian": 20,
            "cooldown": 5,
            "take_profit": False,
        },
        "portfolio": {
            # 5 pozisyon × %28 = %140 tavan; sermaye daha az atıl kalır.
            "max_positions": 5,
            "allocation_pct": 28.0,
            "min_conviction": 0.45,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "vol_targeting": True,
            "target_atr_pct": 2.5,
            "correlation_guard": True,
            "max_correlation": 0.85,
        },
        # %5 işlem riski: pozisyon başına planlı zarar daha büyük.
        "risk_pct": 5.0,
        "expected": (
            "üç pencerede +%86 / +%90 / +%28 · ort +%67,8 (mevcut +%39,7) · "
            "en kötü DD %20"
        ),
        "warning": (
            "Daha yüksek getiri ama daha derin düşüş: işlem riski %5, "
            "5 pozisyon × %28. Ölçümde getirinin bir kısmı kaldıraçtan geliyor; "
            "2022 gibi uzun ayı yılında mevcut yapıdan daha çok kaybeder "
            "(−%12 vs −%6). Yalnızca drawdown'a tahammülünüz varsa kullanın."
        ),
    },
    "4h-seckin": {
        "label": "4h Seçkin — 16 coin, Donchian 30 (yeni en iyi)",
        "period": "4h",
        "coins": [
            "INJUSDT", "PEPEUSDT", "RNDRUSDT", "SOLUSDT", "ADAUSDT",
            "XRPUSDT", "ALGOUSDT", "BTCUSDT", "AVAXUSDT", "SUIUSDT",
            "VETUSDT", "SEIUSDT", "WLDUSDT", "ENAUSDT", "DOGEUSDT",
            "SANDUSDT",
        ],
        "coin_list": "Trend 4h Seçkin",
        "risk": {
            "stop_atr": 3.0,
            "trail_atr": 6.0,
            "trail_after_pct": 10.0,
            "breakeven_pct": 20.0,
            # Donchian 30: trendleri daha uzun tutar. Ölçümde 20 → 30
            # geçişi ortalamayı +%8,9 artırdı (gerçek kenar, kaldıraç değil).
            "profit_exit_donchian": 30,
            "cooldown": 5,
            "take_profit": False,
        },
        "portfolio": {
            # 12 pozisyon × %12 özkaynak: sermaye daha çok çalışır, aynı anda
            # 12 fırsat değerlendirilir. Ölçümde ortalama yatırım %40'a çıktı.
            "max_positions": 12,
            "allocation_pct": 12.0,
            "min_conviction": 0.45,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "vol_targeting": True,
            "target_atr_pct": 2.5,
            "correlation_guard": True,
            "max_correlation": 0.85,
        },
        "risk_pct": 5.0,
        "expected": (
            "2022 %0 · 2023 +%169 · 2024 +%204 · 2025 +%19 "
            "· ort +%98,0 · DD %37"
        ),
        "warning": (
            "12 pozisyon × %12: drawdown %37. Coin seçimi geçmiş veriye "
            "dayanır (seçim yanlılığı). Sermayenin bir kısmıyla deneyin."
        ),
    },
    "2h": {
        "label": "2h — deneysel (pencereler arası tutarsız)",
        "period": "2h",
        "coins": RECOMMENDED_COINS,
        "coin_list": "Trend 4h",
        "risk": {
            "stop_atr": 3.0,
            "trail_atr": 5.0,
            "trail_after_pct": 8.0,
            "breakeven_pct": 15.0,
            "profit_exit_donchian": 10,
            "cooldown": 5,
            "take_profit": False,
        },
        "portfolio": {
            "max_positions": 6,
            "allocation_pct": 16.0,
            "min_conviction": 0.6,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "vol_targeting": True,
            "target_atr_pct": 2.0,
            "correlation_guard": True,
            "max_correlation": 0.85,
        },
        "risk_pct": 2.0,
        "expected": (
            "üç pencerede +%20 / +%6 / −%22 · en kötü DD %27 · "
            "4h'nin yarısı kadar işlem"
        ),
        "warning": (
            "Deneysel: aynı tarih aralığında üç pencerede tutarsız sonuç verdi "
            "(+%20, +%6, −%22). Tek başına ana strateji yapmayın; 4h ile birlikte "
            "küçük pay ayırın."
        ),
    },
    "1h": {
        "label": "1h — yüksek sıklık (kenar var, maliyet yiyor)",
        "period": "1h",
        "coins": RECOMMENDED_COINS,
        "coin_list": "Trend 4h",
        "risk": {
            "stop_atr": 3.0,
            "trail_atr": 5.0,
            "trail_after_pct": 6.0,
            "breakeven_pct": 12.0,
            "profit_exit_donchian": 10,
            "cooldown": 8,
            "take_profit": False,
        },
        "portfolio": {
            "max_positions": 5,
            "allocation_pct": 20.0,
            "min_conviction": 0.65,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "vol_targeting": True,
            "target_atr_pct": 1.2,
            "correlation_guard": True,
            "max_correlation": 0.85,
        },
        "risk_pct": 1.0,
        "expected": (
            "üç pencerede −%6 / +%26 / −%11 · en kötü DD %32 · "
            "~2 günde bir işlem"
        ),
        "warning": (
            "Pencereler arası tutarsız: +%26 ile −%11 arasında savruluyor "
            "(komisyon kenarı yiyor). Tek başına kullanmayın."
        ),
    },
    "15m": {
        "label": "15m — deneysel (maliyet nedeniyle negatif)",
        "period": "15m",
        "coins": [
            "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT",
            "BNBUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT",
        ],
        "coin_list": "",
        "risk": {
            "stop_atr": 3.0,
            "trail_atr": 5.0,
            "trail_after_pct": 5.0,
            "breakeven_pct": 12.0,
            "profit_exit_donchian": 10,
            "cooldown": 8,
            "take_profit": False,
        },
        "portfolio": {
            "max_positions": 4,
            "allocation_pct": 25.0,
            "min_conviction": 0.6,
            "conviction_sizing": True,
            "conviction_min_mult": 0.85,
            "conviction_max_mult": 1.15,
            "vol_targeting": True,
            "target_atr_pct": 0.6,
            "correlation_guard": True,
            "max_correlation": 0.85,
        },
        "risk_pct": 1.0,
        "expected": (
            "üç pencerede −%43 / −%41 / −%21 · en kötü DD %54 · "
            "~11 saatte bir işlem"
        ),
        "warning": (
            "UYARI: aynı tarih aralığında üç pencerede de negatif (−%43, −%41, "
            "−%21). İşlem maliyeti (~%0,3 gidiş-dönüş) tüm kenarı yiyor. "
            "Sadece test modunda çalıştırın."
        ),
    },
}


def _recommended_coins(
    preset_key: str = "4h", wide: bool = False
) -> tuple[List[str], Optional[Dict[str, Any]]]:
    """Preset anahtarına göre coin listesi.

    ``4h``/``2h``/``1h``/``4h-seckin`` → preset'in ``coin_list``'i,
    ``15m`` → kendi ölçülmüş 8 coini (kayıtlı liste kullanılmaz).

    Yalnızca **istenen** liste aranır. Kayıtlı liste yoksa preset'in sabit
    coinlerine düşülür — sessizce başka bir listeye (ör. 16 coinlik preset'in
    8 coine inmesi) geçilmez; bu yanıltıcı olurdu.
    """
    preset = RECOMMENDED_PRESETS.get(preset_key) or RECOMMENDED_PRESETS["4h"]
    wanted = preset.get("coin_list") or ""
    if wide and preset_key in {"4h", "2h", "1h"}:
        wanted = "Trend 4h Geniş"
    if wanted:
        for item in coin_lists.list_lists():
            if item["name"] == wanted and not item.get("builtin"):
                meta = {
                    "id": item["id"],
                    "name": item["name"],
                    "count": item["count"],
                }
                return list(item["coins"]), meta
    return list(preset["coins"]), None


def _recommended_config(
    coins: List[str],
    cash: float,
    risk: Dict[str, Any],
    coin_meta: Optional[Dict[str, Any]] = None,
    period: str = "4h",
    strategy: Any = "TrendRider",
    filters: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    config: Dict[str, Any] = {
        "period": period,
        "strategies": [_strategy_spec(strategy)],
        "coins": list(coins),
        "cash": round(float(cash), 8),
        "asset_class": "crypto",
        "risk": risk,
        "filters": dict(filters or {"btc_regime": True}),
        "max_position_pct": 100,
    }
    if coin_meta:
        config["coin_list"] = coin_meta
    return config


def _bot_config(body: BotBody) -> Dict[str, Any]:
    specs = normalize_specs(body.strategies)
    if not specs:
        raise HTTPException(400, "En az bir strateji seçilmeli")
    pinned = []
    for spec in specs:
        if spec.get("type") == "custom" or spec.get("kind") == "custom":
            item = get_custom(spec["id"])
            if not item:
                raise HTTPException(400, f"Strateji bulunamadı: {spec['id']}")
            pinned.append(
                {"type": "custom", "id": item["id"], "version": item["version"], "name": item["name"]}
            )
        elif (spec.get("type") or spec.get("kind")) == "ai":
            model_id = spec.get("model_id") or spec.get("id")
            from app.ai.artifacts import load_manifest

            manifest = load_manifest(str(model_id)) if model_id else None
            if not manifest:
                raise HTTPException(400, f"AI modeli bulunamadı: {model_id}")
            if str(manifest.get("status")) == "archived":
                raise HTTPException(400, "Arşivlenmiş AI modeli botlara eklenemez")
            pinned.append(
                {
                    "type": "ai",
                    "model_id": manifest["id"],
                    "name": manifest.get("name") or manifest["id"],
                    "status": manifest.get("status"),
                }
            )
        else:
            name = spec.get("name")
            pinned.append({"type": "builtin", "name": name, "label": _builtin_label(name)})
    # Doğrulama: motor kurabiliyor mu?
    for spec in pinned:
        try:
            build_evaluator(spec)
        except Exception as exc:
            raise HTTPException(400, f"Strateji hatası: {exc}")
    if body.period not in settings.SUPPORTED_PERIODS:
        from app.market_data.periods import parse_period

        # Büyük harf / Türkçe yazım kabul edilsin (2H, 1Gun, 1W ...).
        try:
            period = parse_period(body.period).text
        except ValueError:
            raise HTTPException(
                400,
                f"Desteklenmeyen periyot: {body.period}. "
                f"Kullanılabilir: {', '.join(settings.SUPPORTED_PERIODS)}",
            )
        if period not in settings.SUPPORTED_PERIODS:
            raise HTTPException(
                400,
                f"Canlı/test botlar için desteklenmeyen periyot: {period}. "
                f"Kullanılabilir: {', '.join(settings.SUPPORTED_PERIODS)}",
            )
        body = body.model_copy(update={"period": period})
    if body.cash <= 0:
        raise HTTPException(400, "Nakit pozitif olmalı")

    # Bot riski: stratejinin tanımındaki `risk` bloğu ile istemcinin verdiği değerler
    # birleştirilir; istemci aynı anahtarı verdiyse o kazanır. Böylece canlı motor,
    # backtest ile aynı stop/takipli stop/kâr koruma kurallarını uygular.
    explicit = {k: v for k, v in (body.risk or {}).items() if v is not None and v != ""}
    inherited: Dict[str, Any] = {}
    for spec in pinned:
        if spec.get("type") != "custom":
            continue
        item = get_custom(spec["id"])
        definition = (item or {}).get("definition") or {}
        candidate = definition.get("risk") if isinstance(definition, dict) else None
        if isinstance(candidate, dict) and candidate:
            inherited = dict(candidate)
            break
    risk = {**inherited, **explicit}
    # Stop güvenliği: 20–35×ATR gibi işe yaramaz ayarlar kaydedilmeden önce
    # periyot tavanına çekilir ve sert stop garantilenir. Böylece hem canlı
    # motor hem backtest aynı (mantıklı) seviyeleri kullanır.
    from app import risk as risk_rules

    risk, risk_warnings = risk_rules.normalize_risk(risk, body.period)

    # Coin evreni: elle seçilenler + varsa coin listesi (kayıt anında çözülür).
    try:
        coins = coin_lists.normalize_coins(body.coins)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    coin_list_meta: Optional[Dict[str, Any]] = None
    if body.coin_list_id:
        listed = coin_lists.get_list(body.coin_list_id)
        if not listed:
            raise HTTPException(400, "Coin listesi bulunamadı")
        # Arayüz listeyi coinlere çözer; coinler boş bırakılırsa liste kullanılır.
        if not coins:
            coins = coin_lists.normalize_coins(listed["coins"])
        coin_list_meta = {"id": listed["id"], "name": listed["name"], "count": listed["count"]}

    # Canlı emirler Binance altyapısını kullanır. Hisse, altın/gümüş, döviz ve
    # TEFAS sembolleri **paper** botlarda desteklenir; gerçek emir göndermek
    # broker entegrasyonu gerektirdiği için canlı modda reddedilir.
    from app.market_data import available_periods, is_live_symbol

    unsupported = [coin for coin in coins if not is_live_symbol(coin)]
    if unsupported and body.mode == "live":
        preview = ", ".join(unsupported[:5])
        raise HTTPException(
            400,
            f"Canlı botlar yalnızca Binance kripto sembolleriyle çalışabilir. "
            f"Hisse/altın/döviz/fon için test (paper) modunu seçin: {preview}",
        )
    if unsupported:
        # Seçilen periyot her sağlayıcıda üretilebilir olmalı (TEFAS günlük vb.).
        for coin in unsupported:
            allowed = {item["id"] for item in available_periods(coin, asset_class=body.asset_class)}
            if body.period not in allowed:
                raise HTTPException(
                    400,
                    f"{coin} için {body.period} periyodu kullanılamıyor. "
                    f"Seçilebilir: {', '.join(sorted(allowed))}",
                )

    config = {
        "period": body.period,
        "strategies": pinned,
        "coins": coins,
        "cash": body.cash,
        "asset_class": str(body.asset_class or "").strip().lower(),
        "risk": risk,
        "filters": body.filters,
        "max_position_pct": body.max_position_pct,
    }
    if body.liquidate_on_start:
        config["liquidate_on_start"] = True
        if body.liquidate_coins:
            config["liquidate_coins"] = [
                str(c).strip().upper() for c in body.liquidate_coins if str(c).strip()
            ]
    if risk_warnings:
        config["risk_warnings"] = risk_warnings
    if coin_list_meta:
        config["coin_list"] = coin_list_meta
    return config


def _live_gate() -> None:
    if not settings.LIVE_ENABLED:
        raise HTTPException(403, "Canlı işlem sunucu izni kapalı. Ayarlar > İşlem bölümünden açabilirsin.")
    if not db.get_setting("live_trading_unlocked", False):
        raise HTTPException(403, "Canlı işlem anahtarı kapalı. Üst çubuktan açın.")


def _require_password(password: Optional[str]) -> None:
    # Tehlikeli manuel işlemler için kullanılır.
    user = db.row("SELECT id FROM users ORDER BY id LIMIT 1")
    if not password or not user or not verify_user_password(int(user["id"]), password):
        raise HTTPException(403, "Geçersiz şifre")


def _enrich_risk(config: Dict[str, Any]) -> None:
    """Botun etkin risk kurallarını strateji tanımıyla senkronlar (eski botlar dahil).

    Eski botlarda `risk` yalnızca 4 boolean içeriyordu; stratejinin ATR stop /
    kâr koruma ayarları kaydedilmemişti. Burada eksik anahtarlar tamamlanır ki
    canlı motor backtest ile aynı kuralları uygulasın.

    Ayrıca **her zaman** güvenli aralığa normalize edilir: eski kayıtlardaki
    20–35×ATR stoplar kartta ve motorda periyot tavanına çekilir; stop
    tanımlı değilse 2×ATR eklenir. Böylece veritabanına dokunmadan mevcut
    botlar da mantıklı stoplarla çalışır.
    """
    risk = config.get("risk")
    if not isinstance(risk, dict):
        risk = {}
    merged = risk
    found = False
    for spec in config.get("strategies") or []:
        if (spec.get("type") or spec.get("kind")) != "custom":
            continue
        item = get_custom(spec.get("id") or "")
        definition = (item or {}).get("definition") or {}
        inherited = definition.get("risk") if isinstance(definition, dict) else None
        if isinstance(inherited, dict) and inherited:
            merged = {**inherited, **{k: v for k, v in risk.items() if v is not None and v != ""}}
            found = True
            break
    from app import risk as risk_rules

    clean, warnings = risk_rules.normalize_risk(merged, config.get("period"))
    config["risk"] = clean
    if warnings:
        config["risk_warnings"] = warnings
    elif found:
        config.pop("risk_warnings", None)


def _money_pnl(bot_id: str, fee: float) -> Optional[Dict[str, float]]:
    """Botun **komisyon dahil** nakit akışından gerçek K/Z'sini hesaplar.

    Kart ile logların aynı sayıyı göstermesi için tek doğru kaynak işlem
    tablosudur (durum dosyası yeniden başlatmalarda/canlı bakiyede bozulabilir):

        nakit_akışı = Σ satış(tutar − komisyon) − Σ alış(tutar + komisyon)

    Açık pozisyon varsa çıkış komisyonu düşülerek bugünkü değeri eklenir.
    Hiç işlem yoksa ``None`` döner (eski kayıtlar durum dosyasından okunur).
    """
    rows = db.rows(
        "SELECT side, quantity, price, fee FROM trades WHERE bot_id=? ORDER BY created_at",
        (bot_id,),
    )
    if not rows:
        return None
    flow = 0.0
    bought = 0.0
    for row in rows:
        qty = float(row.get("quantity") or 0)
        price = float(row.get("price") or 0)
        fee_amount = row.get("fee")
        fee_amount = qty * price * fee if fee_amount is None else float(fee_amount)
        amount = qty * price
        if str(row.get("side")).upper() == "SELL":
            flow += amount - fee_amount
        else:
            flow -= amount + fee_amount
            bought += amount + fee_amount
    return {"flow": round(flow, 6), "bought": round(bought, 6), "trades": len(rows)}


def _serialize(bot: Dict[str, Any]) -> Dict[str, Any]:
    item = dict(bot)
    item["config"] = json.loads(item.pop("config_json"))
    _enrich_strategy_names(item["config"])
    _enrich_coin_list(item["config"])
    _enrich_risk(item["config"])
    state = bot_state.load_state(item["id"]) or {}
    cash = float(state.get("cash") or 0)
    initial = float(state.get("initial_cash") or 0)

    fee = float(settings.PAPER_FEE or 0.001)
    if item.get("mode") == "live":
        fee = float(item["config"].get("fee") or fee)
    risk_cfg = item["config"].get("risk")
    period_text = str(item["config"].get("period") or item.get("period") or "")
    # Çoklu pozisyon: hepsi ayrı ayrı zenginleştirilir, kart için toplamlar
    # hesaplanır. `position` alanı eski arayüz için birincil pozisyonu taşır.
    raw_positions = state.get("positions")
    if not isinstance(raw_positions, dict) or not raw_positions:
        raw_positions = {}
        legacy = state.get("position")
        if isinstance(legacy, dict) and legacy.get("coin"):
            raw_positions = {str(legacy["coin"]): legacy}
    positions = [
        enriched
        for enriched in (
            _live_position(pos, risk_cfg, fee=fee, period=period_text)
            for pos in raw_positions.values()
        )
        if enriched
    ]
    position = positions[0] if positions else None
    money = _money_pnl(item["id"], fee)
    realized_state = float(state.get("total_realized_pnl") or 0)

    # Açık pozisyonlar: alış maliyeti (komisyon dahil) ve satarsan eline
    # geçecek net değer. K/Z **net** hesaplanır ki "anlık" ile "toplam"
    # birbirini tutsun.
    open_cost = 0.0
    open_net = 0.0
    pos_market = 0.0
    unrealized_gross = 0.0
    position_fees = 0.0
    for pos in positions:
        qty = float(pos.get("quantity") or 0)
        entry_price = float(pos.get("entry_price") or 0)
        last = float(pos.get("last_price") or entry_price or 0)
        open_cost += qty * entry_price * (1 + fee)
        open_net += qty * last * (1 - fee)
        pos_market += qty * last
        unrealized_gross += (last - entry_price) * qty
        position_fees += qty * entry_price * fee + qty * last * fee
    pos_qty = sum(float(p.get("quantity") or 0) for p in positions)
    pos_price = pos_market / pos_qty if pos_qty else 0.0
    # Ortalama giriş **komisyonsuz** olmalı: brüt yüzde, fiyat farkının
    # gerçek maliyete oranıdır (kullanıcı 100 → 110'da +%10 görür).
    entry_notional = sum(
        float(p.get("quantity") or 0) * float(p.get("entry_price") or 0)
        for p in positions
    )
    pos_entry = entry_notional / pos_qty if pos_qty else 0.0
    unrealized = (open_net - open_cost) if positions else 0.0
    # Fiyat farkından doğan (komisyon öncesi) kâr/zarar: kullanıcı güncel
    # fiyatla alış fiyatını kıyasladığında gördüğü sayı budur.
    unrealized_gross_pct = (
        unrealized_gross / (pos_qty * pos_entry) * 100
        if (positions and pos_qty > 0 and pos_entry > 0)
        else 0.0
    )

    if money is not None and (initial > 0 or money["bought"] > 0):
        # Tek doğru kaynak işlem geçmişi. Açık pozisyonun alışı nakit akışında
        # negatif durduğu için geri eklenir; kalan kısım gerçekten kapanmış
        # işlemlerin net K/Z'sidir.
        capital = initial if initial > 0 else float(money["bought"])
        realized = float(money["flow"]) + open_cost
        total_pnl = realized + unrealized
        equity = capital + total_pnl
    else:
        # İşlem kaydı olmayan eski bot: durum dosyası tek kaynak.
        capital = initial
        realized = realized_state
        total_pnl = realized + unrealized
        equity = capital + total_pnl if capital > 0 else cash + pos_market

    # Botun ne kadar süredir çalıştığı: ilk başlatma zamanı → şimdi.
    started_at = state.get("started_at") or item.get("created_at") or item.get("updated_at")
    uptime = None
    if started_at:
        try:
            from datetime import datetime, timezone

            text = str(started_at).replace("Z", "+00:00")
            started = datetime.fromisoformat(text)
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            uptime = max(0, int((datetime.now(timezone.utc) - started).total_seconds()))
        except (TypeError, ValueError):
            uptime = None

    item["state"] = {
        # Kuruş yuvarlamasından kalan eksi artıklar gösterilmesin. Durum
        # dosyası hiç yoksa (yeni/kopya bot) nakit "bilinmiyor" kalır.
        "cash": round(max(cash, 0.0), 4) if state.get("cash") is not None else None,
        "position": position,
        # Çoklu pozisyon (dinamik dağıtım) botları için tam liste.
        "positions": positions,
        "position_count": len(positions),
        "max_positions": (risk_cfg or {}).get("max_positions"),
        "total_realized_pnl": round(realized, 4),
        "unrealized_pnl": round(unrealized, 4) if positions else None,
        "equity": round(equity, 4),
        "initial_cash": round(capital, 4) if capital else None,
        "total_pnl": round(total_pnl, 4),
        "total_pnl_pct": round(total_pnl / capital * 100, 2) if capital > 0 else None,
        "realized_pnl_pct": round(realized / capital * 100, 2) if capital > 0 else None,
        # Açık pozisyonun kendi K/Z'si. Kartta **brüt** (fiyat farkı) ana sayı,
        # komisyon dahil net ise alt bilgi olarak gösterilir; böylece güncel
        # fiyat − alış fiyatı kıyaslaması birebir tutar.
        "position_pnl": round(unrealized, 4) if positions else None,
        "position_pnl_pct": (
            round(unrealized / open_cost * 100, 2) if (positions and open_cost > 0) else None
        ),
        "position_pnl_gross": round(unrealized_gross, 4) if positions else None,
        "position_pnl_gross_pct": round(unrealized_gross_pct, 2) if positions else None,
        "position_fees": round(position_fees, 4) if positions else None,
        "total_pnl_gross": round(realized + unrealized_gross, 4),
        "commission_total": round(realized + unrealized_gross - total_pnl, 4),
        "position_cost": round(open_cost, 4) if positions else None,
        "position_value": round(pos_market, 4) if positions else None,
        "position_net_value": round(open_net, 4) if positions else None,
        "pending_exits": state.get("pending_exits") or {},
        "fee_pct": round(fee * 100, 3),
        "pnl_source": "trades" if money is not None else "state",
        "trade_count": state.get("trade_count"),
        "exit_reasons": state.get("exit_reasons") or {},
        "pending_exit": state.get("pending_exit"),
        "started_at": started_at,
        "uptime_seconds": uptime,
        "last_update": state.get("last_update"),
        "last_error": state.get("last_error"),
        "reconciliation_required": state.get("reconciliation_required", False),
    }
    item["auto_restart"] = bool(item.get("auto_restart"))
    return item


def _stop_price(
    pos: Dict[str, Any], risk: Dict[str, Any], period: str = ""
) -> Optional[float]:
    """Pozisyonun etkin stop seviyesi (canlı motorla aynı kurallar)."""
    from app import risk as risk_rules

    entry = float(pos.get("entry_price") or 0)
    if not entry:
        return None
    atr = float(pos.get("atr") or 0)
    highest = float(pos.get("highest_price") or entry)
    stop, _kind = risk_rules.effective_stop(
        entry, atr, highest, risk, floor=pos.get("stop_floor"), period=period
    )
    if stop is None:
        existing = pos.get("stop_price")
        stop = float(existing) if existing else None
    # effective_stop artık periyot tavanını uyguluyor; yine de eski kayıtlardan
    # gelen çok uzak stop değerleri tavanla sınırlanır.
    cap_pct = risk_rules.stop_cap_pct(period, risk)
    if stop is not None:
        stop = max(float(stop), entry * (1 - cap_pct / 100))
    return stop


def _live_position(
    position: Optional[Dict[str, Any]],
    risk: Optional[Dict[str, Any]] = None,
    fee: float = 0.0,
    period: str = "",
) -> Optional[Dict[str, Any]]:
    """Pozisyonu anlık fiyatla zenginleştirir.

    ``unrealized_pnl`` **komisyon dahil nettir**: giriş komisyonu maliyete
    eklenir, çıkış komisyonu satış gelirinden düşülür. Böylece pozisyonun
    "şimdi satsam elime ne geçer" değeri ile karttaki toplam K/Z tutarlı olur.
    Canlı fiyat alınamazsa motorun son mum kapanış fiyatı kullanılır.
    """
    if not position:
        return None
    pos = dict(position)
    coin = str(pos.get("coin") or "").upper()
    entry = float(pos.get("entry_price") or 0)
    qty = float(pos.get("quantity") or 0)
    live = live_prices.prices([coin]).get(coin) if coin else None
    if live:
        price = float(live)
        pos["price_source"] = "live"
        age = live_prices.ages([coin]).get(coin)
        if age is not None:
            pos["price_age_seconds"] = age
    else:
        price = float(pos.get("last_price") or entry or 0)
        pos["price_source"] = "candle"
        if pos.get("last_price_at"):
            pos["price_at"] = pos.get("last_price_at")
    stop = _stop_price(pos, risk or {}, period)
    if stop:
        pos["stop_price"] = round(float(stop), 8)
    from app import risk as risk_rules

    entry_atr = float(pos.get("atr") or 0)
    target = risk_rules.target_price(entry, entry_atr, risk or {})
    if target is not None:
        pos["take_profit_price"] = round(float(target), 8)
        if price:
            pos["take_profit_distance_pct"] = round((float(target) / price - 1) * 100, 2)
    partial_target = risk_rules.partial_target_price(entry, entry_atr, risk or {})
    if partial_target is not None and not pos.get("partial_taken"):
        pos["partial_target_price"] = round(float(partial_target), 8)
    pos["breakeven_armed"] = bool(pos.get("stop_floor"))
    rate = max(0.0, float(fee or 0.0))
    if price and entry and qty:
        cost = qty * entry * (1 + rate)
        net_value = qty * price * (1 - rate)
        pos["last_price"] = round(price, 8)
        pos["cost"] = round(cost, 4)
        pos["value"] = round(price * qty, 4)
        pos["net_value"] = round(net_value, 4)
        # "Pozisyon ne kadar karda?" sorusunun en doğrudan cevabı: fiyat farkı.
        # Kullanıcı güncel fiyatla alışı kıyasladığında bu sayıyı görmeli;
        # komisyon etkisi ayrı alanda (net) verilir.
        pos["pnl_gross"] = round((price - entry) * qty, 4)
        pos["pnl_gross_pct"] = round((price / entry - 1) * 100, 2) if entry > 0 else 0.0
        pos["unrealized_pnl"] = round(net_value - cost, 4)
        pos["unrealized_pnl_pct"] = round((net_value - cost) / cost * 100, 2) if cost > 0 else 0.0
        if stop:
            pos["stop_distance_pct"] = round((price / float(stop) - 1) * 100, 2)
    return pos


def _enrich_strategy_names(config: Dict[str, Any]) -> None:
    """Bot yapılandırmasındaki stratejilere görünen ad ekler (eski kayıtlar dahil)."""
    specs = config.get("strategies") or []
    for spec in specs:
        kind = spec.get("type") or spec.get("kind")
        if kind == "custom":
            item = get_custom(spec.get("id") or "")
            spec["name"] = (item["name"] if item else spec.get("name")) or spec.get("id")
        elif kind == "builtin":
            motor = spec.get("name") or ""
            spec["label"] = spec.get("label") or _builtin_label(motor)
        elif kind == "ai":
            spec["name"] = spec.get("name") or spec.get("model_id") or spec.get("id")


def _enrich_coin_list(config: Dict[str, Any]) -> None:
    """Coin listesi adını güncel tutar (liste yeniden adlandırılmış olabilir)."""
    meta = config.get("coin_list")
    if not isinstance(meta, dict) or not meta.get("id"):
        return
    item = coin_lists.get_list(meta["id"])
    if item:
        meta["name"] = item["name"]
        meta["current_count"] = item["count"]


@router.get("")
def list_bots():
    bots = db.rows("SELECT * FROM bots ORDER BY created_at DESC")
    # Tüm açık pozisyonların fiyatı tek toplu istekte çekilir. Bot sayısı
    # arttığında her bot için ayrı ağ çağrısı yapılması paneli yavaşlatıp
    # anlık K/Z'nin takılmasına yol açıyordu.
    coins = []
    for bot in bots:
        state = bot_state.load_state(bot["id"]) or {}
        raw = state.get("positions")
        if not isinstance(raw, dict) or not raw:
            legacy = state.get("position")
            raw = {legacy.get("coin"): legacy} if isinstance(legacy, dict) else {}
        for position in raw.values():
            coin = str((position or {}).get("coin") or "").strip().upper()
            if coin and coin not in coins:
                coins.append(coin)
    if coins:
        try:
            live_prices.prices(coins)
        except Exception:  # noqa: BLE001 - fiyat servisi paneli düşürmesin
            pass
    return [_serialize(b) for b in bots]


@router.post("")
async def create_bot(body: BotBody):
    config = _bot_config(body)
    mode = (body.mode or "paper").lower()
    if mode not in {"paper", "live"}:
        raise HTTPException(400, "Mod paper veya live olmalı")
    if mode == "live":
        _live_gate()
    bot_id = f"bot_{uuid.uuid4().hex[:10]}"
    now = db.utcnow()
    db.execute(
        "INSERT INTO bots(id,name,type,mode,period,config_json,status,auto_restart,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            bot_id,
            body.name,
            "trade",
            mode,
            body.period,
            json.dumps(config, ensure_ascii=False),
            "stopped",
            1 if body.auto_restart else 0,
            now,
            now,
        ),
    )
    db.log_event(bot_id, f"Bot oluşturuldu ({mode}, {body.period})", "info")
    return _serialize(db.row("SELECT * FROM bots WHERE id=?", (bot_id,)))


@router.get("/holdings")
async def exchange_holdings(coins: str = ""):
    """Borsadaki mevcut coinleri ve güncel USDT değerlerini döndürür.

    Panel bunu "elimde şu coinler var, satıp nakitle başla" seçeneğini
    göstermek için kullanır. API anahtarı yoksa/geçersizse **hata değil**,
    boş liste + açıklama döner: panelde bot kurulumu engellenmemeli.
    """
    from app import holdings as holdings_rules

    wanted = [c.strip().upper() for c in (coins or "").split(",") if c.strip()]
    try:
        from core import Binance

        client = Binance()
        payload = client.client.get_account()["balances"]
    except Exception as exc:  # noqa: BLE001 - anahtar yoksa panel bilgilendirilir
        return {
            "available": False,
            "reason": f"Borsa bakiyesi okunamadı: {exc}",
            "holdings": [],
            "total_usdt": 0.0,
        }

    balances: Dict[str, Dict[str, float]] = {}
    for item in payload:
        try:
            balances[str(item["asset"]).upper()] = {
                "free": float(item["free"]),
                "locked": float(item["locked"]),
            }
        except (KeyError, TypeError, ValueError):
            continue

    candidates = [key for key, value in balances.items()
                  if float(value.get("free") or 0) + float(value.get("locked") or 0) > 0]
    price_coins = [
        holdings_rules.coin_of(asset) for asset in candidates
    ]
    prices: Dict[str, float] = {}
    try:
        prices = live_prices.prices(price_coins) or {}
    except Exception:  # noqa: BLE001
        prices = {}

    rows = holdings_rules.spot_holdings(
        balances, prices, coins=wanted or None
    )
    usdt = float((balances.get("USDT") or {}).get("free", 0.0))
    return {
        "available": True,
        "cash_usdt": round(usdt, 2),
        "holdings": rows,
        "total_usdt": holdings_rules.total_value(rows),
        "sellable": [
            {
                "coin": row["coin"],
                "quantity": row["sell_quantity"],
                "value_usdt": row["value_usdt"],
            }
            for row in holdings_rules.liquidation_targets(rows)
        ],
    }


@router.post("/recommended")
async def create_recommended_bots(body: RecommendedBotsBody):
    """Ölçülmüş 4h kurulumuyla **8 ayrı bot** oluşturur.

    Bir bot aynı anda tek pozisyon tuttuğu için 8 coini tek botta çalıştırmak
    çeşitlendirme sağlamaz; bu yüzden her coin kendi botunda, sermayenin
    1/8'i ile çalışır. Botlar **durdurulmuş** oluşturulur; panelden başlatılır.
    Aynı isimde bot varsa atlanır (komut idempotenttir).
    """
    mode = (body.mode or "paper").lower()
    if mode not in {"paper", "live"}:
        raise HTTPException(400, "Mod paper veya live olmalı")

    preset_key = str(body.period or "4h").strip().lower()
    preset = RECOMMENDED_PRESETS.get(preset_key)
    if not preset:
        raise HTTPException(
            400,
            "Desteklenen kurulumlar: " + ", ".join(sorted(RECOMMENDED_PRESETS)),
        )
    # Preset anahtarı ile **gerçek işlem periyodu** farklı olabilir
    # (ör. "4h-yogun" preset'i 4h periyodunda çalışır).
    period = str(preset.get("period") or "4h")
    if mode == "live":
        _live_gate()

    coins, coin_meta = _recommended_coins(preset_key=preset_key, wide=body.wide)
    if not coins:
        raise HTTPException(400, "Önerilen coin listesi boş")

    try:
        cash = float(body.cash)
        risk_pct = float(preset["risk_pct"] if body.risk is None else body.risk)
        max_positions = int(
            preset["portfolio"]["max_positions"]
            if body.max_positions is None else body.max_positions
        )
        allocation = float(
            preset["portfolio"]["allocation_pct"]
            if body.allocation_pct is None else body.allocation_pct
        )
    except (TypeError, ValueError):
        raise HTTPException(400, "Sermaye, risk ve pozisyon sayısı sayı olmalı")
    if not 0.1 <= risk_pct <= 8:
        raise HTTPException(400, "İşlem riski %0,1 – %8 aralığında olmalı")

    if body.portfolio:
        # Tek bot, ortak bütçe: minimum tutar tek işlem içindir (5 USDT).
        # Başlangıçta coin satılacaksa sermaye satıştan geleceği için 0 kabul.
        if cash < 20 and not body.liquidate_on_start:
            raise HTTPException(
                400, "Portföy botu için sermaye en az 20 USDT olmalı "
                     "(veya 'elimdeki coinleri sat' seçin)"
            )
        max_positions = max(1, min(max_positions, len(coins), 20))
        allocation = max(2.0, min(allocation, 100.0))
    else:
        min_cash = len(coins) * 5
        if cash < min_cash and not body.liquidate_on_start:
            raise HTTPException(
                400, f"Sermaye en az {min_cash} USDT olmalı (bot başına 5 USDT) "
                     "veya 'elimdeki coinleri sat' seçin"
            )

    # Strateji seçimi: agresif mod coinin kendi rejim filtresini kaldırır.
    # BTC rejim filtresi her durumda açık kalır (ayı piyasasında alım yok).
    # Preset özel (kullanıcı) strateji de kullanabilir; tanımı burada çözülür.
    if body.aggressive:
        strategy_spec: Dict[str, Any] = {
            "type": "builtin", "name": "TrendRiderLoose"
        }
    else:
        strategy_spec = _strategy_spec(preset.get("strategy") or "TrendRider")

    # Strateji gerçekten kurulabiliyor mu? (kod güncellemelerinde erken uyarı)
    try:
        build_evaluator(strategy_spec)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            400, f"{strategy_spec.get('label') or strategy_spec.get('name')} "
                 f"yüklenemedi: {exc}"
        )

    from app import risk as risk_rules

    risk_block: Dict[str, Any] = {
        **preset["risk"],
        "risk_per_trade_pct": risk_pct,
    }
    if body.portfolio:
        risk_block.update(
            {
                **preset["portfolio"],
                "max_positions": max_positions,
                "allocation_pct": allocation,
            }
        )
    if mode == "live":
        risk_block["daily_loss_limit_pct"] = 3.0
    risk, warnings = risk_rules.normalize_risk(risk_block, period)

    prefix = str(body.prefix or "").strip()[:60] or (
        f"Trend {period}" + (" Yoğun" if preset_key.endswith("-yogun") else "")
    )
    created: List[Dict[str, str]] = []
    skipped: List[str] = []

    if body.portfolio:
        # Tek bot: coinleri tek pozisyonla değil, dinamik dağıtımla çalıştırır.
        name = f"{prefix} · portföy"
        if body.aggressive:
            name = f"{prefix} · portföy (agresif)"
        existing = db.row("SELECT id FROM bots WHERE name=?", (name,))
        if existing:
            skipped.append(name)
        else:
            bot_id = f"bot_{uuid.uuid4().hex[:10]}"
            now = db.utcnow()
            config = _recommended_config(
                coins, cash, risk, coin_meta, period=period,
                strategy=strategy_spec, filters=preset.get("filters"),
            )
            if body.liquidate_on_start:
                config["liquidate_on_start"] = True
            if warnings:
                config["risk_warnings"] = list(warnings)
            db.execute(
                "INSERT INTO bots(id,name,type,mode,period,config_json,status,"
                "auto_restart,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    bot_id, name, "trade", mode, period,
                    json.dumps(config, ensure_ascii=False),
                    "stopped", 1, now, now,
                ),
            )
            db.log_event(
                bot_id,
                f"Önerilen {period} kurulumuyla oluşturuldu ({mode}, risk %{risk_pct:g}, "
                f"{max_positions} pozisyon, işlem başına %{allocation:g}"
                + (", agresif: coin rejim filtresi kapalı" if body.aggressive else "")
                + ")",
                "info",
            )
            created.append({"id": bot_id, "name": name, "coin": "PORTFOLIO"})
        return {
            "mode": mode,
            "period": period,
            "portfolio": True,
            "aggressive": bool(body.aggressive),
            "strategy": strategy_spec.get("label") or strategy_spec.get("name"),
            "coins": coins,
            "per_bot": round(cash, 8),
            "risk": risk,
            "created": created,
            "skipped": skipped,
        }

    per_bot = cash / len(coins)
    for coin in coins:
        name = f"{prefix} · {coin}"
        if db.row("SELECT id FROM bots WHERE name=?", (name,)):
            skipped.append(name)
            continue
        bot_id = f"bot_{uuid.uuid4().hex[:10]}"
        now = db.utcnow()
        config = _recommended_config(
            [coin], per_bot, risk, period=period, strategy=strategy_spec,
            filters=preset.get("filters"),
        )
        if body.liquidate_on_start:
            config["liquidate_on_start"] = True
        if warnings:
            config["risk_warnings"] = list(warnings)
        db.execute(
            "INSERT INTO bots(id,name,type,mode,period,config_json,status,"
            "auto_restart,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                bot_id, name, "trade", mode, period,
                json.dumps(config, ensure_ascii=False),
                "stopped", 1, now, now,
            ),
        )
        db.log_event(
            bot_id,
            f"Önerilen {period} kurulumuyla oluşturuldu ({mode}, risk %{risk_pct:g})",
            "info",
        )
        created.append({"id": bot_id, "name": name, "coin": coin})

    return {
        "mode": mode,
        "period": period,
        "portfolio": False,
        "aggressive": bool(body.aggressive),
        "strategy": strategy_spec.get("label") or strategy_spec.get("name"),
        "coins": coins,
        "per_bot": round(per_bot, 8),
        "risk": risk,
        "created": created,
        "skipped": skipped,
    }


@router.get("/{bot_id}")
async def get_bot(bot_id: str):
    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    return _serialize(bot)


@router.post("/{bot_id}/duplicate")
async def duplicate_bot(bot_id: str, body: Optional[DuplicateBody] = None):
    """Botu kopyalar: ad, periyot ve kurallar (strateji/risk/coinler) taşınır.

    İşlem geçmişi, pozisyonlar, sinyaller, olaylar ve loglar **kopyalanmaz**;
    yeni bot sıfırdan başlar (durum dosyası yok → başlangıç nakdi ve sıfır K/Z).
    """
    source = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not source:
        raise HTTPException(404, "Bot bulunamadı")

    try:
        config = json.loads(source["config_json"] or "{}")
    except (TypeError, ValueError):
        config = {}
    if not isinstance(config, dict):
        config = {}

    # Kuralların hâlâ çalıştırılabilir olduğunu doğrula (silinmiş strateji kopyalanmasın).
    for spec in normalize_specs(config.get("strategies")):
        try:
            build_evaluator(spec)
        except Exception as exc:
            raise HTTPException(400, f"Strateji hatası: {exc}")

    mode = ((body.mode if body and body.mode else source["mode"]) or "paper").lower()
    if mode not in {"paper", "live"}:
        raise HTTPException(400, "Mod paper veya live olmalı")
    if mode == "live":
        _live_gate()
        from app.market_data import is_live_symbol

        if any(not is_live_symbol(coin) for coin in (config.get("coins") or [])):
            raise HTTPException(
                400,
                "Kripto dışı sembol içeren bot canlı modda kopyalanamaz; test modunu seçin.",
            )

    name = ((body.name if body and body.name else "") or f"{source['name']} (kopya)").strip()
    if not name:
        raise HTTPException(400, "Bot adı gerekli")

    new_id = f"bot_{uuid.uuid4().hex[:10]}"
    now = db.utcnow()
    db.execute(
        "INSERT INTO bots(id,name,type,mode,period,config_json,status,auto_restart,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            new_id,
            name,
            source["type"] or "trade",
            mode,
            source["period"],
            json.dumps(config, ensure_ascii=False),
            "stopped",
            1 if source.get("auto_restart") else 0,
            now,
            now,
        ),
    )
    db.log_event(
        new_id,
        f"Bot kopyalandı: {source['name']} → {name} ({mode}, {source['period']})",
        "info",
    )
    return _serialize(db.row("SELECT * FROM bots WHERE id=?", (new_id,)))


@router.patch("/{bot_id}")
async def update_bot(bot_id: str, body: BotBody):
    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    if bot["status"] in {"running", "stopping"}:
        raise HTTPException(400, "Çalışan botu düzenlemek için önce durdurun")
    config = _bot_config(body)
    mode = (body.mode or "paper").lower()
    if mode == "live":
        _live_gate()
    db.execute(
        "UPDATE bots SET name=?, mode=?, period=?, config_json=?, auto_restart=?, updated_at=? WHERE id=?",
        (
            body.name,
            mode,
            body.period,
            json.dumps(config, ensure_ascii=False),
            1 if body.auto_restart else 0,
            db.utcnow(),
            bot_id,
        ),
    )
    return _serialize(db.row("SELECT * FROM bots WHERE id=?", (bot_id,)))


@router.delete("/{bot_id}")
async def delete_bot(bot_id: str):
    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    if bot["status"] in {"running", "stopping"}:
        raise HTTPException(400, "Önce botu durdurun")
    db.execute("DELETE FROM bots WHERE id=?", (bot_id,))
    try:
        bot_state.state_path(bot_id).unlink(missing_ok=True)
        bot_state.stop_path(bot_id).unlink(missing_ok=True)
    except OSError:
        pass
    db.log_event(bot_id, "Bot silindi", "warning")
    return {"ok": True}


@router.post("/{bot_id}/start")
async def start_bot(bot_id: str):
    from app.supervisor import supervisor

    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    if bot["mode"] == "live":
        _live_gate()
    try:
        return supervisor.start(bot_id)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.post("/{bot_id}/stop")
async def stop_bot(bot_id: str):
    from app.supervisor import supervisor

    try:
        return supervisor.stop(bot_id)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.post("/{bot_id}/sell")
async def sell_position(bot_id: str, body: Optional[SellBody] = None):
    """Manuel satış: açık pozisyonu kapatır.

    Çalışan botta istek komut dosyasıyla motora iletilir; motor birkaç saniye
    içinde piyasa fiyatından (veya verilen fiyattan) satar. Bot durmuşsa ve
    açık pozisyon varsa satışı uygulayabilmesi için bot yeniden başlatılır.
    """
    from app.supervisor import supervisor

    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    state = bot_state.load_state(bot_id) or {}
    positions = state.get("positions")
    if not isinstance(positions, dict) or not positions:
        positions = {}
        legacy = state.get("position")
        if isinstance(legacy, dict) and legacy.get("coin"):
            positions = {str(legacy["coin"]): legacy}
    if not positions:
        raise HTTPException(400, "Açık pozisyon yok")
    position = next(iter(positions.values()))
    if body and body.password:
        _require_password(body.password)

    running = bot["status"] in {"running", "stopping"}
    bot_state.request_sell(bot_id, price=(body.price if body else None), note=(body.note if body else "") or "panel")
    db.log_event(bot_id, "Panelden manuel satış istendi", "info")
    if not running:
        try:
            supervisor.start(bot_id)
        except Exception as exc:  # noqa: BLE001
            bot_state.clear_sell(bot_id)
            raise HTTPException(400, f"Satış için bot başlatılamadı: {exc}")
    return {
        "ok": True,
        "queued": True,
        "started": not running,
        "coin": position.get("coin"),
        "coin_count": len(positions),
        "quantity": position.get("quantity"),
        "note": (
            f"{len(positions)} pozisyon satılacak; sonuç kartta ve loglarda görünür."
            if len(positions) > 1
            else "Satış birkaç saniye içinde uygulanır; sonuç kartta ve loglarda görünür."
        ),
    }


@router.post("/{bot_id}/restart")
async def restart_bot(bot_id: str):
    from app.supervisor import supervisor

    try:
        return supervisor.restart(bot_id)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@router.post("/{bot_id}/promote-live")
async def promote_live(bot_id: str, body: Optional[PromoteBody] = None):
    return await switch_mode(bot_id, ModeBody(mode="live"))


@router.post("/{bot_id}/mode")
async def switch_mode(bot_id: str, body: ModeBody):
    """Tek tıkla paper ↔ live geçişi. Çalışan bot önce güvenli durdurulur."""
    from app.supervisor import supervisor

    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    mode = (body.mode or "paper").lower()
    if mode not in {"paper", "live"}:
        raise HTTPException(400, "Mod paper veya live olmalı")
    if mode == "live":
        _live_gate()
        from app.market_data import is_live_symbol

        config = db.json.loads(bot.get("config_json") or "{}")
        non_crypto = [
            coin for coin in (config.get("coins") or [])
            if not is_live_symbol(coin)
        ]
        if non_crypto:
            raise HTTPException(
                400,
                "Bu bot hisse/altın/döviz/fon sembolleri içeriyor; canlı mod yalnızca "
                "Binance kripto sembolleriyle çalışır. Test modunu kullanın.",
            )
        state = bot_state.load_state(bot_id) or {}
        if state.get("positions") or state.get("position"):
            raise HTTPException(400, "Açık pozisyon varken canlıya geçilemez. Önce pozisyonları kapatın.")
    was_running = bot["status"] in {"running", "stopping"}
    if was_running:
        supervisor.stop(bot_id)
    db.execute(
        "UPDATE bots SET mode=?, status='stopped', pid=NULL, updated_at=? WHERE id=?",
        (mode, db.utcnow(), bot_id),
    )
    db.log_event(
        bot_id,
        "Mod değiştirildi: " + ("canlı" if mode == "live" else "test"),
        "warning" if mode == "live" else "info",
    )
    result = _serialize(db.row("SELECT * FROM bots WHERE id=?", (bot_id,)))
    if was_running:
        try:
            supervisor.start(bot_id)
            result = _serialize(db.row("SELECT * FROM bots WHERE id=?", (bot_id,)))
            result["restarted"] = True
        except Exception as exc:
            result["restarted"] = False
            result["error"] = str(exc)
    return result


@router.get("/{bot_id}/logs")
async def bot_logs(bot_id: str, lines: int = Query(default=200, le=2000)):
    path = LOG_DIR / "bots" / f"{bot_id}.log"
    file_lines: List[str] = []
    if path.exists():
        file_lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-lines:]
    events = db.rows(
        "SELECT level, message, created_at FROM events WHERE bot_id=? ORDER BY id DESC LIMIT ?",
        (bot_id, min(lines, 200)),
    )
    return {"lines": file_lines, "events": list(reversed(events))}


@router.get("/{bot_id}/logs/stream")
async def bot_log_stream(bot_id: str):
    path = LOG_DIR / "bots" / f"{bot_id}.log"

    async def generator():
        position = 0
        while True:
            if path.exists():
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    f.seek(position)
                    chunk = f.read()
                    position = f.tell()
                if chunk:
                    for line in chunk.splitlines():
                        yield f"data: {json.dumps({'line': line}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(generator(), media_type="text/event-stream")


@router.get("/{bot_id}/trades")
async def bot_trades(bot_id: str, limit: int = 200):
    return db.rows(
        "SELECT * FROM trades WHERE bot_id=? ORDER BY created_at DESC LIMIT ?", (bot_id, limit)
    )


@router.get("/{bot_id}/signals")
async def bot_signals(bot_id: str, limit: int = 200):
    return db.rows(
        "SELECT * FROM signal_events WHERE bot_id=? ORDER BY created_at DESC LIMIT ?",
        (bot_id, limit),
    )


@router.get("/{bot_id}/live-chart")
def bot_live_chart(bot_id: str, candles: int = Query(default=150, ge=20, le=400)):
    """Açık pozisyon için canlı izleme grafiği.

    Mum geçmişini (botun periyodunda) ve pozisyonun alış/stop/kâr al
    seviyelerini tek yanıtta döndürür. Panel bunu 10 saniyede bir çağırır.

    Önbellek **yazılmaz** (``use_cache=False``): canlı izleme sık çalışır ve
    kısa bir pencere istediği için uzun geçmiş önbelleğini küçültmemelidir.
    Ağ hatasında panel son grafiği korur.
    """
    bot = db.row("SELECT * FROM bots WHERE id=?", (bot_id,))
    if not bot:
        raise HTTPException(404, "Bot bulunamadı")
    payload = _serialize(bot)
    position = (payload.get("state") or {}).get("position")
    if not position:
        raise HTTPException(409, "Bu botta açık pozisyon yok")

    coin = str(position.get("coin") or "").upper()
    period = str(bot.get("period") or "1h")
    config = payload.get("config") or {}
    asset_class = str(config.get("asset_class") or "")

    from app.market_data import load_history

    try:
        data, meta = load_history(
            coin, period, int(candles), asset_class=asset_class, use_cache=False
        )
    except Exception as exc:  # noqa: BLE001 - ağ/sağlayıcı hatası panele taşınır
        raise HTTPException(400, f"{coin} mum verisi alınamadı: {exc}")

    times = data.get("opendate") or []
    opens = data.get("open") or []
    highs = data.get("high") or []
    lows = data.get("low") or []
    closes = data.get("close") or []
    volumes = data.get("volume_usdt") or data.get("volume_coin") or []
    closedates = data.get("closedate") or []

    rows = []
    for i, stamp in enumerate(times):
        try:
            rows.append(
                {
                    "time": float(stamp),
                    "open": float(opens[i]),
                    "high": float(highs[i]),
                    "low": float(lows[i]),
                    "close": float(closes[i]),
                    "volume": float(volumes[i]) if i < len(volumes) else 0.0,
                    "close_time": float(closedates[i]) if i < len(closedates) else None,
                }
            )
        except (IndexError, TypeError, ValueError):
            continue

    price = position.get("last_price") or position.get("entry_price")
    return {
        "bot_id": bot_id,
        "name": payload.get("name"),
        "mode": payload.get("mode"),
        "coin": coin,
        "period": period,
        "asset_class": asset_class,
        "provider": meta.get("provider") or meta.get("source"),
        "candles": rows,
        "live_price": price,
        "price_source": position.get("price_source"),
        "price_age_seconds": position.get("price_age_seconds"),
        "position": {
            "quantity": position.get("quantity"),
            "entry_price": position.get("entry_price"),
            "opened_at": position.get("opened_at"),
            "stop_price": position.get("stop_price"),
            "stop_distance_pct": position.get("stop_distance_pct"),
            "take_profit_price": position.get("take_profit_price"),
            "partial_target_price": position.get("partial_target_price"),
            "breakeven_armed": position.get("breakeven_armed", False),
            "pnl_gross": position.get("pnl_gross"),
            "pnl_gross_pct": position.get("pnl_gross_pct"),
            "unrealized_pnl": position.get("unrealized_pnl"),
            "unrealized_pnl_pct": position.get("unrealized_pnl_pct"),
            "candles_held": position.get("candles"),
        },
    }

