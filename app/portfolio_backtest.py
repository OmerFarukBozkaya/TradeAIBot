"""Çoklu pozisyonlu (portföy) backtest.

Canlı motorun dinamik dağıtım mantığını **aynı** kurallarla ölçer:

* Sinyaller her coin için bir kez hesaplanır (hızlı ve tekrarlanabilir).
* Bütçe `app.portfolio.plan_budget` ile dağıtılır: fırsat başına özkaynak
  oranı, inanç çarpanı, toplam açık risk tavanı ve nakit rezervi.
* Her pozisyonun stop/takipli stop/breakeven/kâr koruma çıkışları
  `app.job_runner._risk_exit` ile tek pozisyonlu backtest'teki **birebir aynı**
  fonksiyonla yönetilir.
* İşlem öncesi ödül/risk filtresi (`min_rr`) uygulanır.

Tek pozisyonlu `run_backtest` ile karşılaştırılabilir olması için komisyon ve
kayma varsayılanları aynıdır.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from app import job_runner as jr
from app import portfolio as pf
from app import risk as risk_rules
from app.config import settings
from app.strategies.compiler import CompiledStrategy
from app.strategies.registry import IndicatorCache
from app.strategies.service import build_evaluator


def _series(data: Dict[str, Any], length: int = 14) -> List[Optional[float]]:
    values = IndicatorCache(data).compute("ATR", {"length": length}, "value")
    return [None if (v is None or v != v) else float(v) for v in values]


def _donchian_lower(data: Dict[str, Any], length: int) -> List[Optional[float]]:
    values = IndicatorCache(data).compute("DONCHIAN", {"length": length}, "lower")
    return [None if (v is None or v != v) else float(v) for v in values]


def _ema(values: List[float], length: int) -> List[Optional[float]]:
    from app.market_regime import ema

    return ema(values, length)


def _metrics_at(
    data: Dict[str, Any],
    idx: int,
    atr: List[Optional[float]],
    adx: List[Any],
    vol_ma: List[float],
    ema50: List[Optional[float]],
    ema200: List[Optional[float]],
    btc_close: Optional[List[float]],
) -> Dict[str, Any]:
    """Giriş anındaki inanç girdileri (canlı `_entry_metrics` ile aynı)."""
    close = data["close"]
    metrics: Dict[str, Any] = {}
    if adx and idx < len(adx) and adx[idx] is not None:
        metrics["adx"] = float(adx[idx])
    volume = data.get("volume_usdt") or data.get("volume_coin") or []
    if volume and idx < len(volume) and idx < len(vol_ma) and vol_ma[idx] > 0:
        metrics["volume_ratio"] = float(volume[idx]) / vol_ma[idx]
    if btc_close and idx < len(btc_close) and idx >= 60:
        coin_ret = (close[idx] / close[idx - 60] - 1) * 100
        btc_ret = (btc_close[idx] / btc_close[idx - 60] - 1) * 100
        metrics["relative_strength_pct"] = coin_ret - btc_ret
    if ema50 and idx < len(ema50) and ema50[idx] is not None:
        metrics["price_above_ema50"] = close[idx] > float(ema50[idx])
    if (
        ema50 and ema200 and idx < len(ema50) and idx < len(ema200)
        and ema50[idx] is not None and ema200[idx] is not None
    ):
        metrics["ema50_above_ema200"] = float(ema50[idx]) > float(ema200[idx])
    if atr and idx < len(atr) and atr[idx]:
        metrics["atr_pct"] = atr[idx] / close[idx] * 100
    return metrics


def run_portfolio(params: Dict[str, Any]) -> Dict[str, Any]:
    """Çoklu pozisyonlu backtest.

    Beklenen parametreler: ``coins``, ``period``, ``limit``, ``cash``,
    ``risk``, ``portfolio`` (risk bloğu içinde de olabilir), ``strategy``.
    """
    coins: List[str] = [str(c) for c in (params.get("coins") or [])]
    period = str(params.get("period") or "4h")
    limit = max(200, min(int(params.get("limit") or 12000), 250000))
    cash = float(params.get("cash") or 100.0)
    initial_cash = cash
    fee = float(params.get("fee", settings.PAPER_FEE))
    slippage = float(params.get("slippage", settings.PAPER_SLIPPAGE))
    strategy = params.get("strategy") or {"type": "builtin", "name": "TrendRider"}

    risk = {**settings.DEFAULT_RISK, **(params.get("risk") or {})}
    risk, warnings = risk_rules.normalize_risk(risk, period)
    cfg = pf.portfolio_config({**risk, **(params.get("portfolio") or {})})
    max_position_pct = float(params.get("max_position_pct", 100) or 100) / 100.0

    # --- Veri ve sinyaller (her coin için bir kez) ---
    data: Dict[str, Dict[str, Any]] = {}
    index_of: Dict[str, Dict[int, int]] = {}
    for coin in coins:
        loaded = params.get("_data", {}).get(coin)
        if not loaded:
            loaded, _meta = jr._history(None, coin, period, limit, source="binance")
        data[coin] = loaded
        index_of[coin] = {int(t): i for i, t in enumerate(loaded["opendate"])}

    btc_data = params.get("_btc_data")
    if not btc_data:
        try:
            btc_data, _ = jr._history(None, "BTCUSDT", period, limit, source="binance")
        except Exception:  # noqa: BLE001
            btc_data = None
    btc_index = (
        {int(t): i for i, t in enumerate(btc_data["opendate"])} if btc_data else {}
    )
    # BTC rejim filtresi: canlı motor `_market_regime_ok` ile aynı kural.
    # Aksi halde backtest, canlıdan **daha iyimser** olur (ayı piyasasında
    # alım yapıyormuş gibi görünür).
    filters = params.get("filters")
    if not isinstance(filters, dict):
        filters = {}
    btc_regime: Optional[Dict[int, bool]] = None
    if filters.get("btc_regime") and btc_data and btc_data.get("close"):
        from app.market_regime import regime_map

        btc_regime = regime_map(btc_data, 200)

    prepared: Dict[str, Dict[str, Any]] = {}
    for coin in coins:
        d = data[coin]
        evaluator = build_evaluator(strategy)
        cache = IndicatorCache(d) if isinstance(evaluator, CompiledStrategy) else None
        if hasattr(evaluator, "prepare"):
            evaluator.prepare(d)
        n = len(d["close"])
        atr = _series(d)
        adx = IndicatorCache(d).compute("ADX", {"length": 14}, "adx")
        volume = d.get("volume_usdt") or d.get("volume_coin") or [0.0] * n
        vol_ma: List[float] = []
        run = 0.0
        for i, value in enumerate(volume):
            run += float(value or 0)
            if i >= 20:
                run -= float(volume[i - 20] or 0)
            vol_ma.append(run / min(i + 1, 20))
        ema50 = _ema(d["close"], 50)
        ema200 = _ema(d["close"], 200)
        profit_don = int(risk.get("profit_exit_donchian") or 0)
        lower = _donchian_lower(d, profit_don) if profit_don > 0 else None
        signals: List[Tuple[bool, bool, Any]] = []
        for i in range(n):
            if i < max(evaluator.warmup, 2):
                signals.append((False, False, i))
                continue
            if isinstance(evaluator, CompiledStrategy):
                result = evaluator.evaluate_at(d, cache, i, detail=False)
            else:
                result = evaluator.evaluate_at(d, i)
            signals.append((bool(result.get("buy")), bool(result.get("sell")), result))
        prepared[coin] = {
            "atr": atr, "adx": adx, "vol_ma": vol_ma,
            "ema50": ema50, "ema200": ema200, "lower": lower, "signals": signals,
        }

    timeline = sorted({t for mapping in index_of.values() for t in mapping})

    positions: Dict[str, Dict[str, Any]] = {}
    trades: List[Dict[str, Any]] = []
    equity_curve: List[Tuple[int, float]] = []
    # Pyramiding: kazanan pozisyona kademeli ekleme ayarları.
    pyramid_atr = float(cfg.get("pyramid_atr") or 0)
    pyramid_max = int(cfg.get("pyramid_max") or 0)
    pyramid_frac = float(cfg.get("pyramid_fraction") or 0.5)
    pyramid_count = 0
    # Sermaye kullanımı (exposure) ve açık pozisyon sayısı, her mumda.
    exposure_curve: List[float] = []
    position_counts: List[int] = []
    peak = cash
    max_dd = 0.0
    exit_reasons: Dict[str, int] = {}

    def open_value() -> float:
        total = 0.0
        for pos in positions.values():
            total += float(pos["qty"]) * float(pos["last_price"])
        return total

    def equity() -> float:
        return cash + open_value()

    for stamp in timeline:
        # --- Açık pozisyonları yönet ---
        for coin in list(positions.keys()):
            idx = index_of[coin].get(stamp)
            if idx is None:
                continue
            pos = positions[coin]
            d = data[coin]
            high = float(d["high"][idx])
            price = float(d["close"][idx])
            if high > float(pos.get("highest") or 0):
                pos["highest"] = high
            info = prepared[coin]
            hit = jr._risk_exit(pos, d, idx, info["atr"], risk, period=period)
            exit_price = None
            reason = None
            if hit:
                exit_price, reason = hit[0] * (1 - slippage), hit[1]
            if exit_price is None:
                buy, sell, _res = info["signals"][idx]
                if sell:
                    exit_price, reason = price * (1 - slippage), "signal"
            if (
                exit_price is None
                and info["lower"] is not None
                and info["lower"][idx] is not None
                and price > pos["entry"]
            ):
                lookback = int(risk.get("profit_exit_donchian") or 0)
                if (
                    idx >= lookback + 2
                    and info["lower"][idx - 1] is not None
                    and float(d["close"][idx]) < float(info["lower"][idx - 1])
                    and float(d["close"][idx - 1]) >= float(info["lower"][idx - 2])
                ):
                    exit_price, reason = price * (1 - slippage), "profit-exit"
            # Kısmi kâr al: pozisyonun bir kısmını sat, kalanı takip et.
            if exit_price is None and not pos.get("partial_taken"):
                fraction = risk_rules.partial_fraction(risk)
                partial = risk_rules.partial_target_price(
                    float(pos["entry"]), float(pos.get("atr") or 0.0), risk
                )
                if partial is not None and fraction > 0 and high >= partial:
                    partial_price = partial * (1 - slippage)
                    sold_qty = float(pos["qty"]) * fraction
                    remaining_qty = float(pos["qty"]) - sold_qty
                    min_notional = 5.0
                    if remaining_qty * partial_price < min_notional:
                        exit_price, reason = partial_price, "take-profit"
                    elif sold_qty > 0:
                        proceeds = sold_qty * partial_price
                        cash += proceeds - proceeds * fee
                        trades.append({
                            "coin": coin,
                            "entry": pos["entry"],
                            "exit": partial_price,
                            "qty": sold_qty,
                            "pnl_pct": (partial_price / float(pos["entry"]) - 1) * 100,
                            "reason": "take-profit-partial",
                            "conviction": pos.get("conviction"),
                            "budget": pos.get("budget"),
                            "adds": pos.get("adds", 0),
                            "index": idx,
                        })
                        exit_reasons["take-profit-partial"] = (
                            exit_reasons.get("take-profit-partial", 0) + 1
                        )
                        pos["partial_taken"] = True
                        pos["stop_floor"] = float(pos["entry"])
                        pos["qty"] = remaining_qty
            pos["last_price"] = price
            if exit_price is not None:
                proceeds = float(pos["qty"]) * exit_price
                cash += proceeds - proceeds * fee
                trades.append(
                    {
                        "coin": coin,
                        "entry": pos["entry"],
                        "exit": exit_price,
                        "qty": pos["qty"],
                        "pnl_pct": (exit_price / pos["entry"] - 1) * 100,
                        "reason": reason,
                        "conviction": pos.get("conviction"),
                        "budget": pos.get("budget"),
                        "adds": pos.get("adds", 0),
                        "index": idx,
                    }
                )
                exit_reasons[reason or "signal"] = exit_reasons.get(reason or "signal", 0) + 1
                positions.pop(coin, None)
                continue
            # --- Pyramiding: kazanan pozisyona kademeli ekleme ---
            # Trend takibinin asıl kenarı: doğru yönde giden pozisyonu
            # büyütmek. Her `pyramid_atr` × ATR kârda bir kez eklenir.
            if pyramid_atr > 0 and pyramid_max > 0:
                entry_atr = float(pos.get("atr") or 0)
                adds = int(pos.get("adds") or 0)
                if entry_atr > 0 and adds < pyramid_max:
                    gain_atr = (price - float(pos["entry"])) / entry_atr
                    if gain_atr >= pyramid_atr * (adds + 1):
                        add_budget = float(pos.get("budget") or 0) * pyramid_frac
                        add_budget = math.floor(add_budget * 100) / 100
                        if add_budget >= 5 and add_budget <= cash:
                            add_price = price * (1 + slippage)
                            add_qty = add_budget / (add_price * (1 + fee))
                            add_cost = add_qty * add_price
                            cash -= add_cost + add_cost * fee
                            total_qty = float(pos["qty"]) + add_qty
                            pos["entry"] = (
                                float(pos["entry"]) * float(pos["qty"])
                                + add_price * add_qty
                            ) / total_qty
                            pos["qty"] = total_qty
                            pos["adds"] = adds + 1
                            pos["budget"] = float(pos.get("budget") or 0) + add_budget
                            pyramid_count += 1

        # --- Yeni girişler ---
        if len(positions) < int(cfg["max_positions"]):
            candidates = []
            for coin in coins:
                if coin in positions:
                    continue
                idx = index_of[coin].get(stamp)
                if idx is None:
                    continue
                info = prepared[coin]
                buy, _sell, result = info["signals"][idx]
                if not buy:
                    continue
                # BTC risk-off ise yeni giriş yok (canlı motorla aynı kural).
                if btc_regime is not None and not btc_regime.get(stamp, True):
                    continue
                btc_row = btc_index.get(stamp) if btc_data else None
                btc_close = btc_data["close"] if btc_data else None
                metrics = _metrics_at(
                    data[coin], idx, info["atr"], info["adx"], info["vol_ma"],
                    info["ema50"], info["ema200"], None,
                )
                if btc_close is not None and btc_row is not None:
                    # BTC göreli güç: aynı zaman damgasındaki BTC kapanışından.
                    metrics["relative_strength_pct"] = (
                        (data[coin]["close"][idx] / data[coin]["close"][max(0, idx - 60)] - 1) * 100
                        - (btc_close[btc_row] / btc_close[max(0, btc_row - 60)] - 1) * 100
                    )
                score = pf.conviction_score(
                    adx=metrics.get("adx"),
                    volume_ratio=metrics.get("volume_ratio"),
                    relative_strength_pct=metrics.get("relative_strength_pct"),
                    price_above_ema50=metrics.get("price_above_ema50"),
                    ema50_above_ema200=metrics.get("ema50_above_ema200"),
                )
                if score < float(cfg["min_conviction"]):
                    continue
                # Mutlak momentum filtresi: coin son N mumda yükselmiyorsa alma.
                mom_look = int(cfg.get("momentum_lookback") or 0)
                if mom_look > 0:
                    if idx < mom_look:
                        continue
                    ret = (
                        data[coin]["close"][idx] / data[coin]["close"][idx - mom_look]
                        - 1
                    ) * 100
                    if ret < float(cfg.get("momentum_min_pct") or 0):
                        continue
                    metrics["momentum_pct"] = round(ret, 2)
                candidates.append((score, coin, idx, metrics))
            candidates.sort(key=lambda item: item[0], reverse=True)

            # Yatay kesit momentum: adayları kendi momentumuna göre sırala ve
            # yalnızca en güçlü `cs_top` kadarını bırak. Kurumsal trend
            # fonlarının standart uygulaması: "her kırılımı alma, en güçlüyü al".
            cs_top = int(cfg.get("cross_sectional_top") or 0)
            if cs_top > 0 and candidates:
                look = int(cfg.get("cross_sectional_lookback") or 60)
                ranked = []
                for score, coin, idx, metrics in candidates:
                    if idx < look:
                        continue
                    cs = (
                        data[coin]["close"][idx] / data[coin]["close"][idx - look] - 1
                    ) * 100
                    ranked.append((cs, score, coin, idx, metrics))
                if ranked:
                    ranked.sort(key=lambda item: item[0], reverse=True)
                    candidates = [
                        (score, coin, idx, metrics)
                        for _cs, score, coin, idx, metrics in ranked[:cs_top]
                    ]

            for score, coin, idx, metrics in candidates:
                if len(positions) >= int(cfg["max_positions"]):
                    break
                price = float(data[coin]["close"][idx])
                exec_price = price * (1 + slippage)
                entry_atr = (prepared[coin]["atr"][idx] or 0.0) if idx < len(prepared[coin]["atr"]) else 0.0
                stop_price, _kind = risk_rules.effective_stop(
                    exec_price, entry_atr, exec_price, risk, period=period
                )
                if float(cfg["min_rr"]) > 0:
                    target = pf.expected_target(exec_price, entry_atr, risk)
                    rr = pf.reward_risk(exec_price, stop_price, target)
                    if rr is None or rr < float(cfg["min_rr"]):
                        continue
                risk_budget = risk_rules.position_budget(
                    cash, exec_price, stop_price, risk, max_position_pct
                )
                # Oynaklık hedefleme: sakin coinde büyük, oynak coinde küçük.
                vol_scale = 1.0
                if cfg.get("vol_targeting"):
                    vol_scale = pf.volatility_scale(
                        metrics.get("atr_pct"),
                        float(cfg.get("target_atr_pct") or 2.5),
                    )
                # Korelasyon koruması: mevcut pozisyonlarla aşırı koreleyse atla.
                if cfg.get("correlation_guard") and positions:
                    candidate_returns = pf.returns_from_closes(data[coin]["close"][: idx + 1])
                    open_returns = {
                        held: pf.returns_from_closes(data[held]["close"][: idx + 1])
                        for held in positions
                    }
                    blocked = pf.correlation_blocked(
                        candidate_returns,
                        open_returns,
                        threshold=float(cfg.get("max_correlation") or 0.85),
                    )
                    if blocked:
                        continue
                budget = min(
                    risk_budget,
                    pf.plan_budget(
                        equity=equity(),
                        cash=cash,
                        open_value=open_value(),
                        open_count=len(positions),
                        cfg=cfg,
                        conviction=score,
                        regime_mult=1.0,
                        vol_scale=vol_scale,
                    ),
                )
                budget = math.floor(budget * 100) / 100
                if budget < 5 or budget > cash:
                    continue
                qty = budget / (exec_price * (1 + fee))
                cost = qty * exec_price
                cash -= cost + cost * fee
                positions[coin] = {
                    "coin": coin,
                    "qty": qty,
                    "entry": exec_price,
                    "time": stamp,
                    "index": idx,
                    "highest": price,
                    "atr": entry_atr,
                    "slow_atr": entry_atr,
                    "last_price": price,
                    "conviction": score,
                    "budget": budget,
                }

        total = equity()
        peak = max(peak, total)
        if peak > 0:
            max_dd = max(max_dd, (peak - total) / peak * 100)
        equity_curve.append((stamp, total))
        # Sermaye kullanımı: toplam varlığın yüzde kaçı yatırımda?
        if total > 0:
            exposure_curve.append(round(open_value() / total * 100, 2))
            position_counts.append(len(positions))

    # Kalan pozisyonları son fiyattan kapat.
    for coin, pos in list(positions.items()):
        idx = len(data[coin]["close"]) - 1
        price = float(data[coin]["close"][idx]) * (1 - slippage)
        proceeds = float(pos["qty"]) * price
        cash += proceeds - proceeds * fee
        trades.append(
            {
                "coin": coin,
                "entry": pos["entry"],
                "exit": price,
                "qty": pos["qty"],
                "pnl_pct": (price / pos["entry"] - 1) * 100,
                "reason": "end",
                "conviction": pos.get("conviction"),
                "budget": pos.get("budget"),
                "index": idx,
            }
        )
        exit_reasons["end"] = exit_reasons.get("end", 0) + 1
        positions.pop(coin, None)

    wins = [t for t in trades if t["pnl_pct"] > 0]
    losses = [t for t in trades if t["pnl_pct"] <= 0]
    gross_win = sum(t["pnl_pct"] for t in wins)
    gross_loss = abs(sum(t["pnl_pct"] for t in losses))
    curve = [value for _, value in equity_curve]
    sharpe, sortino = jr._risk_ratios(curve, period)

    return {
        "coins": coins,
        "period": period,
        "candles": len(timeline),
        "metrics": {
            "total_return_pct": round((cash / initial_cash - 1) * 100, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "final_cash": round(cash, 4),
            "trade_count": len(trades),
            "win_rate": round(len(wins) / len(trades) * 100, 2) if trades else 0.0,
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
            "avg_trade_pct": round(
                sum(t["pnl_pct"] for t in trades) / len(trades), 2
            ) if trades else 0.0,
            "sharpe": sharpe,
            "sortino": sortino,
            "avg_positions": None,
            "exit_reasons": exit_reasons,
            # Sermaye verimliliği: ortalama yatırım oranı ve açık pozisyon.
            "avg_exposure_pct": round(sum(exposure_curve) / len(exposure_curve), 2)
            if exposure_curve else 0.0,
            "median_exposure_pct": round(sorted(exposure_curve)[len(exposure_curve) // 2], 2)
            if exposure_curve else 0.0,
            "avg_open_positions": round(sum(position_counts) / len(position_counts), 2)
            if position_counts else 0.0,
            "idle_pct": round(
                100 - (sum(exposure_curve) / len(exposure_curve)), 2
            ) if exposure_curve else 100.0,
        },
        "equity": [
            {"t": stamp, "value": round(value, 4)} for stamp, value in equity_curve[::max(1, len(equity_curve) // 3000)]
        ],
        # Aylık analiz için **tam** eğri (seyreltilmemiş). Panelde gösterilen
        # `equity` 3000 noktaya indirgenir; aylık bucket'lar o listeden
        # hesaplanınca bazı aylar boş/tek noktalı kalıyordu.
        "equity_full": [
            {"t": stamp, "value": round(value, 4)} for stamp, value in equity_curve
        ],
        "trades": trades[-300:],
        "portfolio": cfg,
        "risk": risk,
        "risk_warnings": warnings,
    }
