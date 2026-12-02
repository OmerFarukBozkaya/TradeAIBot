"""Önerilen Bot penceresi: periyot varsayılanları gerçekten uygulanabilir mi?

Regresyon: `PERIOD_INFO` "4h-seckin"/"4h-yogun" için %5 risk öneriyordu, ama
risk açılır listesinde 5 değeri yoktu. Tarayıcı böyle bir atamada değeri boş
bırakıyor, bot oluşturma da "İşlem riski %0,1 - %8 aralığında olmalı" hatası
veriyordu. Bu test, önerilen her risk değerinin listede bulunduğunu doğrular.
"""

from __future__ import annotations

import re
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "web" / "app.js").read_text(encoding="utf-8")


def _period_risks() -> dict[str, int]:
    block = re.search(r"const PERIOD_INFO = \{(.*?)\n  \};", JS, re.S)
    assert block, "PERIOD_INFO bulunamadı"
    pairs = re.findall(
        r'"([^"]+)":\s*\{\s*positions:\s*\d+,\s*alloc:\s*\d+,\s*risk:\s*(\d+)',
        block.group(1),
    )
    assert pairs, "PERIOD_INFO kayıtları okunamadı"
    return {key: int(risk) for key, risk in pairs}


def _risk_options() -> set[str]:
    select = re.search(r'<select id="rb-risk">(.*?)</select>', JS, re.S)
    assert select, "rb-risk seçimi bulunamadı"
    return set(re.findall(r'<option value="([^"]+)"', select.group(1)))


def test_every_period_default_risk_exists_in_select():
    options = _risk_options()
    missing = {k: v for k, v in _period_risks().items() if str(v) not in options}
    assert not missing, f"risk listesinde olmayan öneriler: {missing}"


def test_period_defaults_fall_back_to_nearest_option():
    """Listede olmayan bir değer atanırsa en yakın seçeneğe yuvarlanmalı."""
    start = JS.index("const applyPeriodDefaults")
    body = JS[start:start + 1200]
    assert "riskSel.options" in body
    assert "Math.abs(b - info.risk)" in body


def test_strategy_card_prefills_filters():
    """Strateji kartından gelen bot, tanımdaki filtreleri (BTC rejimi) devralır."""
    start = JS.index("async function openBotForm")
    body = JS[start:start + 6000]
    assert "pickedDef.filters" in body
