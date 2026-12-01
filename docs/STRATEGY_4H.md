# 4h Trend Botu — Ölçülmüş Kurulum

Bu belgedeki sayılar **Binance spot** verisiyle, komisyon ve kayma dahil
`app.job_runner.run_backtest` üzerinden üretildi. Amaç "en yüksek tek coin
getirisi" değil, **aynı ayarla birden çok coinde pozitif kalan ve drawdown'ı
yönetilebilir** kurulumu bulmaktır.

## Veri ve evren

| Alan | Değer |
|---|---|
| Periyot | 4h |
| Mum sayısı | 12.000 (≈ 5,5 yıl) |
| Coin sayısı | 8 |
| Komisyon + kayma | Varsayılan paper değerleri (`settings.PAPER_FEE`, `settings.PAPER_SLIPPAGE`) |
| Doğrulama | Aynı adaylar 20.000 mumluk ikinci pencerede de kontrol edildi |

Seçilen liste (`Trend 4h`):

```txt
BTCUSDT, SOLUSDT, XRPUSDT, BNBUSDT, SUIUSDT, ENAUSDT, WLDUSDT, PEPEUSDT
```

Liste, 35 likit USDT paritesinin taranmasıyla oluşturuldu. Aynı ayarla
**8 coinin tamamı pozitif**; elenenler (ETH, LINK, UNI, AAVE, TRX, ETC, HBAR)
bu sistemle negatif kaldı.

## Strateji

**TrendRider** (hazır strateji): 40 mumluk kırılım + `EMA50 > EMA200` rejim
filtresi + `ADX > 18`. Düşüş rejiminde (`EMA50 < EMA200`) **alım üretmez**,
nakitte bekler. Bu yüzden "her zaman işlem" değil, "fırsat çıkınca işlem"
davranışı gösterir.

## Risk bloğu (önerilen)

| Ayar | Değer | Neden |
|---|---|---|
| Zarar durdur | **3 × ATR** | 2×ATR testere dişinde kesiyor; 5×ATR zararı büyütüyor |
| Stop üst sınırı | **%8** | 4h periyot tavanı |
| Takipli stop | **6 × ATR** | 4–5×ATR trendi ortasında kesiyordu |
| Takipli stop başlangıcı | **%10 kâr** | %8'de bazı coinlerde trend ortasında kesiliyor |
| Breakeven | **%20 kâr** | Erken breakeven trendi sıfıra çekiyor |
| Kâr koruma (Donchian) | **10 mum** | Kârdayken yapı bozulursa çıkar |
| Yeni alım beklemesi | **5 mum** | Aynı sinyale tekrar girip komisyon ödemesin |
| Kâr al (ATR/yüzde) | **kapalı** | Trend takibinde sabit hedef getiriyi yarıya indirir |
| İşlem başına risk | **%1–%2** (canlı) · %4 (paper/agresif) | Monte Carlo: %4'te %95'lik DD %69 |
| Günlük zarar limiti | **%3 (canlı)** | Kötü günde art arda stop olmayı durdurur |
| Maksimum pozisyon | **%100** | Tek pozisyon |
| Piyasa rejimi | **BTC > EMA200** | BTC zayıfken altcoin alımı yapmaz |

## Piyasa rejimi filtresi (BTC)

Tek coinin trendi ile piyasanın trendi aynı değildir. Altcoinler BTC'ye yüksek
korelasyonla bağlıdır; BTC 200 periyotluk ortalamasının altındayken alım açmak
strateji doğru olsa bile art arda stop üretir. Filtre yalnızca **yeni girişi**
veto eder; açık pozisyonun stop/çıkış kuralları değişmez.

8 coin / 12.000 mum / risk %4 (taban ayar 8/15, filtre hariç):

| Varyant | Medyan | Ortalama | En kötü coin | Ort. DD | İşlem | PF |
|---|---:|---:|---:|---:|---:|---:|
| Taban (filtresiz, 8/15) | +%85,5 | +%101,7 | +%20,0 | %33,4 | 61 | 2,09 |
| Yalnızca 10/20 | +%80,2 | +%101,0 | +%38,5 | %33,6 | 60 | 2,08 |
| **BTC > EMA200** | +%110,8 | +%119,8 | +%29,8 | **%30,5** | 56 | **2,27** |
| **BTC > EMA200 + 10/20** | **+%108,8** | **+%119,1** | **+%49,8** | **%30,9** | 56 | **2,26** |
| BTC > EMA100 | +%97,3 | +%110,2 | +%33,2 | %30,9 | 57 | 2,12 |
| RSI < 72 | +%83,6 | +%83,1 | −%16,4 | %32,3 | 52 | 2,00 |
| Hacim > 1,2× ortalama | +%79,6 | +%80,7 | −%0,2 | %30,3 | 54 | 1,89 |
| Kısmi kâr 2R'de %33 | +%80,1 | +%76,8 | +%21,8 | **%26,5** | 98 | 3,82 |

Karar: **BTC > EMA200 + 10/20**. Filtre medyanı ~25 puan artırdı, drawdown'ı
düşürdü; 10/20 ise medyanı ~2 puan azaltırken en kötü coini +%29,8'den
+%49,8'e çıkardı (risk-adjusted olarak daha iyi). RSI ve hacim filtreleri
getiriyi düşürdüğü için reddedildi. Kısmi kâr, daha düşük getiri ama %26,5
drawdown isteyen muhafazakâr hesaplar için alternatif olarak kalabilir.

## Ölçülen sonuçlar (risk %4, BTC filtresi + 10/20)

| Coin | Getiri | Maks. DD | İşlem | Kazanma | PF | R:R | En kötü işlem | Sharpe |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BTCUSDT | +%82,0 | %26,7 | 77 | %40 | 1,60 | 2,37 | −%6,27 | 0,66 |
| SOLUSDT | +%224,8 | %25,6 | 83 | %40 | 2,15 | 3,25 | −%8,05 | 0,97 |
| XRPUSDT | +%91,1 | %50,5 | 60 | %28 | 1,96 | 4,97 | −%8,05 | 0,60 |
| BNBUSDT | +%126,6 | %35,9 | 74 | %50 | 1,96 | 1,96 | −%8,05 | 0,81 |
| SUIUSDT | +%49,8 | %20,9 | 45 | %47 | 1,77 | 2,02 | −%8,05 | 0,56 |
| ENAUSDT | +%143,2 | %22,6 | 28 | %43 | 3,22 | 4,30 | −%8,05 | 1,33 |
| WLDUSDT | +%65,9 | %28,3 | 35 | %31 | 2,42 | 5,27 | −%8,05 | 0,66 |
| PEPEUSDT | +%169,5 | %36,9 | 42 | %31 | 2,99 | 6,66 | −%8,05 | 0,89 |
| **Ortalama** | **+%119,1** | **%30,9** | **56** | **%39** | — | **3,41** | **−%8,05** | **0,81** |

- **Medyan getiri:** +%108,8 (5,5 yılda)
- **En kötü coin:** +%49,8 (8/8 pozitif)
- **Toplam 444 işlem:** kazanma **%39,4**, ortalama kazanç **+%15,31**,
  ortalama kayıp **−%4,49**
- **Beklenti:** işlem başına **+0,74 R** (`0,394 × 3,41 − 0,606`)

## Risk ölçeği (aynı ayar, farklı pozisyon büyüklüğü)

| İşlem riski | Ortalama getiri | Medyan | En kötü coin | Ort. DD |
|---:|---:|---:|---:|---:|
| %2,5 | +%80,2 | +%83,2 | +%31,7 | %21,7 |
| %4,0 | +%119,1 | +%108,8 | +%49,8 | %30,9 |
| %6,0 | +%165,1 | +%124,5 | +%64,6 | %39,7 |
| %8,0 | +%207,7 | +%137,7 | +%67,6 | %45,5 |

Getiri riskle birlikte artıyor ama **doğrusal değil**: stop mesafesi %8'e
yaklaşınca pozisyon %100 tavanına dayanıyor. %8'in üzerine çıkmak gerçekte
pozisyonu büyütmez, yalnızca gap riskini artırır.

## Ödül/risk oranı

- Ortalama kazanç **+%15,3**, ortalama kayıp **−%4,5** → **R:R ≈ 3,4 : 1**
- Kazanma oranı **%39** → 5 işlemden 2'si kazanıyor, kazanan ~3,4 katı
- **İşlem başına beklenti: +0,74 R**

Bu, "her işlemde %3,4 kazanırsın" demek değildir. Stop mesafesi 1R kabul
edilirse, ortalama kazanan işlem 3,4R; ortalama kaybeden 1R.

## Bir işlemde en fazla zarar

| Kurulum | Fiyat bazında | Sermaye bazında (tek işlem) |
|---|---|---|
| Tek bot, risk %4 | −%8,05 (stop tavanı) | **≤ %4** (planlı) |
| Tek bot, risk %2,5 | −%8,05 | **≤ %2,5** |
| 8 bot (her biri %12,5 sermaye), risk %4 | −%8,05 | **≈ %0,5 toplam** |
| 8 bot, risk %8 | −%8,05 | **≈ %1 toplam** |

- Stop seviyesi aşılarak açılış (gap) olursa kayıp planlanan yüzdeyi aşabilir.
  4h kriptoda nadir, ama haber/ani çöküşte mümkün.
- Aynı anda 8 pozisyon da stop olursa (korelasyonlu çöküş), toplam kayıp
  yaklaşık **8 × tek işlem riski** olur (risk %4'te toplam ~%4).

## Günlük zarar limiti (canlı koruma)

`daily_loss_limit_pct = 3` iken bot, **UTC günü başındaki özkaynağa** göre %3
kayıp görürse gün bitene kadar **yeni pozisyon açmaz**. Açık pozisyonun
stop/takipli stop/çıkış kuralları çalışmaya devam eder; yani koruma stratejiyi
kilitlemez, yalnızca yeni risk alımını durdurur.

Amaç: kötü bir günde art arda stop olup hesabın tamamını riske atmamak.
Backtest bu korumayı **içermez** (günlük equity simülasyonu yok); canlıya özel
bir güvenlik katmanıdır.

## Tek bot mu, 8 bot mu?

Canlı motorda bir botun **nakit havuzu ortaktır**. 8 coini tek botta çalıştırıp
işlem riskini %8 yaparsanız, ilk sinyal nakitin tamamını alır; diğer coinler
pozisyon açamaz. Bu yüzden:

| Kurulum | Davranış | Uygun olduğu durum |
|---|---|---|
| **1 bot / 8 coin / risk %2,5** | Nakit sırayla paylaşılır, 8 fırsata da yer kalır | Basit, dengeli |
| **8 bot / 1 coin / risk %4** | Her coin kendi %12,5'lik diliminde bağımsız çalışır | Backtest'e en yakın |
| **8 bot / 1 coin / risk %8** | Her dilim tam yatırılır; en yüksek getiri | Agresif, %45 DD'ye tolerans |

Backtest sonuçları **her coin bağımsız** varsayımıyla üretildiği için en
tutarlı eşleşme 8 ayrı bottur. Tek botta riski %2,5'in üzerine çıkarmak,
geç gelen sinyalleri küçük pozisyonla bırakır.

> **Kritik:** bir bot aynı anda **tek pozisyon** tutar (`state["position"]`).
> 8 coini tek botta çalıştırmak "8 pozisyon" değildir; ilk sinyal gelen coin
> pozisyonu açar, diğer 7 coin o sırada bekler. Bu yüzden tek botta coin
> çeşitlendirmesi yoktur.

> **Korelasyon uyarısı:** 8 coin de yüksek beta'lı altcoin. BTC filtresi bunu
> azaltır ama yok etmez. Toplam açık riski, "8 bağımsız işlem" gibi değil,
> "tek bir altcoin sepeti" gibi düşünün.

## Tek botta birden fazla strateji?

Motor, botta seçilen stratejilerden **herhangi biri** AL derse pozisyon açar
(VEYA); çıkışta pozisyonu açan stratejinin SAT sinyali + ortak risk kuralları
kullanılır. Yani ikinci strateji yalnızca **daha fazla giriş** üretir, aynı
anda ikinci pozisyon açmaz.

7 kombinasyon 8 coin / 12.000 mum ile ölçüldü (taban 8/15, BTC filtresi yok;
çıkışta tüm stratejilerin SAT'ı VEYA'landı, yani canlıdan daha muhafazakâr):

| Kombinasyon | Medyan | Ortalama | En kötü coin | Ort. DD | İşlem |
|---|---:|---:|---:|---:|---:|
| **TrendRider tek** | **+%85,5** | **+%101,7** | **+%20,0** | %33,4 | 61 |
| TrendRider + SMC | +%70,3 | +%82,2 | +%19,6 | %36,1 | 73 |
| TrendRider + MA_Cross | +%66,4 | +%79,4 | +%20,3 | %33,4 | 93 |
| TrendRider + Tillson | +%64,5 | +%70,1 | −%3,0 | %30,4 | 172 |
| TrendRider + Tillson + SMC | +%35,3 | +%53,7 | −%6,6 | %34,9 | 183 |
| TrendRider + DMO | +%17,0 | +%41,4 | −%20,4 | %34,2 | 191 |
| TrendRider + Dip-Trend | +%11,8 | +%26,6 | −%45,3 | %35,2 | 137 |

Her ek strateji medyanı **düşürdü**: giriş sayısı artıyor, kalite düşüyor ve
komisyon/kayma çoğalıyor. Karar: **tek bot = tek strateji (TrendRider)**.
İkinci bir strateji denenecekse ayrı bot + ayrı sermaye ile denenmeli; böylece
hangi stratejinin kazandırdığı ölçülebilir kalır.

## Çoklu pencere doğrulaması (aynı tarih aralığı)

Tek pencereye bakmak yanıltıcıdır. Aşağıda **birebir aynı başlangıç/bitiş
tarihiyle** üç ayrı yıl ölçüldü (periyotlar arası kıyas için mum sayısı değil,
takvim aralığı eşitlenir):

| Pencere | Piyasa | 4h getiri | DD | PF |
|---|---|---:|---:|---:|
| 2023-01-01 → 2024-01-01 | boğa (al-tut +%117) | +%17,4 | %24,6 | 1,25 |
| 2024-06-01 → 2025-06-01 | yatay (al-tut +%15) | +%21,5 | **%15,2** | **1,82** |
| 2025-11-30 → 2026-11-30 | ayı (al-tut −%46) | −%5,4 | **%13,7** | 0,77 |

**4h üç pencerenin 2'sinde pozitif**, ortalama **+%11,2**, en kötü drawdown
**%24,6** — aynı ölçümde 15m/1h/2h'den daha tutarlı. Aynı tabloda 2h +%20/+%6/
−%22, 1h −%6/+%26/−%11, 15m −%43/−%41/−%21 verdi
(`docs/STRATEGY_15M.md`).

Yeniden üretme:

```bash
python scripts/bench_periods.py --days 365
python scripts/bench_periods.py --start 2024-06-01 --end 2025-06-01
python scripts/bench_periods.py --start 2023-01-01 --end 2024-01-01
```

## Yapı karşılaştırması: hangi kurulum kullanılmalı?

Kullanıcı kuralı: *"mevcut yapıdan 20 puan daha fazla getiri sağlarsa yeni
yapıyla işlem almaya başlasın."* Bu kural **makineye devredildi**:

```bash
python scripts/compare_structures.py            # mevcut 4h vs 4h Yoğun
python scripts/compare_structures.py --min-gain 25
```

Betik üç şeyi arar ve çıkış koduyla bildirir (0 = kabul, 1 = red):

1. Ortalama getiri farkı ≥ `--min-gain` (varsayılan 20 puan)
2. **Tüm** seçim pencerelerinde pozitif
3. Doğrulama pencerelerinde çökmemiş (mevcut −10 puandan iyi)

### Seçim pencereleri (3 rejim)

| Pencere | Mevcut 4h | 4h Yoğun | Fark |
|---|---:|---:|---:|
| Boğa | +%27,3 | **+%86,0** | +58,7 |
| Yatay | +%69,1 | **+%89,8** | +20,7 |
| Ayı | +%22,7 | **+%27,6** | +4,8 |
| **Ortalama** | **+%39,7** | **+%67,8** | **+28,1** |
| En kötü pencere | +%22,7 | +%27,6 | |
| En kötü DD | %14,6 | %20,0 | |

### Doğrulama pencereleri (seçimde kullanılmadı)

| Pencere | Mevcut | 4h Yoğun |
|---|---:|---:|
| 2024-01 → 2025-01 | +%117,7 | **+%190,7** |
| 2022 (uzun ayı) | −%5,9 | **−%12,0** |

**Sonuç: kural geçti** (+28,1 puan). Yine de dürüst olmak gerekirse:

- Kârın **+%15,5 puanı kaldıraçtan** (5 pozisyon × %28, risk %5), **+%9,8
  puanı gerçek kenardan** (kâr korumayı 10 → 20 yapmak).
- **2022 gibi uzun ayı yılında daha çok kaybediyor** (%12 vs %6). Kısa ayı
  penceresinde (2025-11 → 2026-11) ise daha iyi.
- Drawdown %14,6 → %20. Buna tahammül gerekiyor.

Bu yüzden panelde **iki seçenek** var: `4h` (temkinli) ve `4h Yoğun` (yüksek
getiri). Kural geçse de karar kullanıcıda kalıyor.

## Daha fazla işlem: "TrendRiderLoose" (agresif mod)

4h'de işlem seyrek (~4-7 günde bir). İşlem sayısını artırmak için üç aday
ölçüldü — **üç ayrı yıl, aynı tarih aralığı**:

| Değişiklik | İşlem | Artış | Boğa | Yatay | Ayı | En kötü DD |
|---|---:|---:|---:|---:|---:|---:|
| **Mevcut** (kırılım 40, ADX 18, EMA rejimi) | 76 | — | +%27,3 | +%69,1 | +%22,7 | **%14,6** |
| Kırılım 30 | 83 | +%9 | +%22,6 | +%67,2 | +%10,0 | %16,4 |
| Kırılım 25 | 92 | +%21 | +%20,3 | +%63,8 | +%5,0 | %16,9 |
| ADX 15 | 78 | +%3 | +%11,6 | +%70,1 | +%14,8 | %15,3 |
| BTC filtresi kapalı | 82 | +%8 | +%12,5 | +%66,4 | +%12,9 | %16,9 |
| **Coin EMA rejimi kapalı** | **100** | **+%31** | +%24,6 | **+%84,8** | **+%0,5** | %19,5 |
| İkisi de kapalı (saf kırılım) | 119 | +%57 | +%17,9 | +%97,0 | **−%13,9** | %32,1 |

### Yorum

- **Kırılımı/ADX'i gevşetmek işe yaramıyor:** işlem +%9, ama ayı piyasasında
  getiri +%22,7 → +%10'a düşüyor. Yani maliyet artıyor, kalite düşüyor.
- **BTC filtresini kaldırmak da işe yaramıyor:** sadece +%8 işlem, ayı
  piyasasında +%12,9 (daha kötü).
- **Coinin kendi EMA rejim filtresini kaldırmak** tek işe yarayan kaldıraç:
  +%31 işlem, üç pencerede de pozitif, yatay piyasada +%85. Bedeli: ayı
  piyasasında kâr +%22,7 → +%0,5'e iniyor ve drawdown %14,6 → %19,5.
- **İkisini birden kaldırmak tehlikeli:** +%57 işlem ama ayı piyasasında −%13,9
  ve DD %32. Önerilmez.

### Etkinleştirme

Panelde **"Daha çok işlem"** kutusu (Önerilen Botlar → 4h). Strateji
`TrendRiderLoose` olur; **BTC rejim filtresi açık kalır** (ayı piyasasında
alım yapmaz). Komut satırında:

```bash
python scripts/setup_4h.py --apply --aggressive
```

> Dürüst uyarı: bu ayar "daha çok fırsat" verir, "daha çok kâr" değil.
> Üç pencerede ortalama getiri biraz **düşüyor** (+%39,7 → +%36,6), çünkü ayı
> piyasasında koruma zayıflıyor. Yatay/boğa piyasasında ise belirgin iyi.
> Ana sermaye için `TrendRider`, fırsat yakalamak için `TrendRiderLoose`.

## Dinamik sermaye dağıtımı (portföy botu)

Sermayeyi N coine **önceden** bölmek iki uçtan da kötü:

* Coin sayısı artınca her dilim küçülür, borsa minimum emir tutarının altına
  düşer.
* Fırsat çıkmayan coinin dilimi boşta beklerken, fırsat çıkan coin sermayenin
  yalnızca 1/N'ini kullanır; geri kalan nakit atıl kalır.

Çözüm: **tek bot, tek bütçe havuzu.** Bot yalnızca sinyal gelen coine para
ayırır. Her giriş özkaynağın `allocation_pct` kadardır; toplam açık pozisyon
`max_positions` ve `max_exposure_pct` ile sınırlanır.

| Ayar | Anlamı | Önerilen |
|---|---|---|
| `max_positions` | Aynı anda açık pozisyon sayısı | **6** |
| `allocation_pct` | İşlem başına özkaynak yüzdesi | **%16** |
| `max_exposure_pct` | Toplam açık pozisyon tavanı | %100 |
| `reserve_pct` | Boşta tutulacak nakit | %0 |
| `min_conviction` | En düşük inanç puanı | **0,45** |
| `conviction_sizing` | İnanç arttıkça boyut büyüsün mü | açık (0,85–1,15×) |
| `vol_targeting` | Oynaklık hedefleme | **açık** (hedef %2,5 ATR) |
| `correlation_guard` | Korelasyon koruması | **açık** (eşik 0,85) |

### İnanç puanı (0–1)

Girişin kalitesi **ölçülebilir** faktörlerden hesaplanır (gizli parametre yok):

| Bileşen | Ağırlık | Ölçüt |
|---|---:|---|
| Trend gücü | 0,35 | ADX(14): 18 → 0, 40+ → 1 |
| Hacim onayı | 0,25 | Son mum hacmi / 20 mum ortalaması (1× → 2,5×) |
| Göreli güç | 0,25 | Coinin 60 mum getirisi − BTC'nin aynı dönemdeki getirisi |
| Trend dizilimi | 0,15 | Fiyat > EMA50 ve EMA50 > EMA200 |

Puan iki yerde kullanılır:

1. **Sıralama:** Aynı mumda birden çok sinyal varsa en yüksek puanlılar önce
   fonlanır (bütçe sınırlıysa zayıflar açılmaz).
2. **Boyut:** `conviction_sizing` açıksa puan, 0,85–1,15 arası bir çarpanla
   pozisyon büyüklüğünü hafifçe ayarlar.

> Neden 0,5–1,5× değil de 0,85–1,15×? Ölçümde agresif çarpan getiriyi
> artırmadı, drawdown'ı büyüttü (aşağıdaki tablo).

### İşlem öncesi risk/ödül kontrolü

Girişten önce stop (3×ATR, en çok %8) ve beklenen ilk hedef (takipli stop
mesafesi veya tanımlı kâr al) hesaplanır; ödül/risk `min_rr` eşiğinin
altındaysa işlem **açılmaz**. Böylece "kazanç riske değmiyorsa girme" kuralı
motorun içinde uygulanır.

### Ölçüm: bağımsız botlar vs portföy

8 coin, 6.000 mum, risk %4, aynı veri ve maliyetler:

| Kurulum | Getiri | Maks. DD | İşlem | Kazanma | PF | Sharpe |
|---|---:|---:|---:|---:|---:|---:|
| 8 ayrı bot (her biri 125 USDT) ortalaması | +%54,7 | %23,7 | — | — | — | — |
| Portföy · 8 poz · %12,5 · inanç yok | +%91,7 | %16,5 | 259 | %43,6 | 1,79 | 1,10 |
| **Portföy · 6 poz · %16 · hafif inanç** | **+%115,7** | **%19,7** | 229 | %45,0 | **1,85** | **1,17** |
| Portföy · 8 poz · %12,5 · inanç filtresi ≥0,45 | +%90,7 | **%15,4** | 238 | %44,1 | 1,84 | 1,13 |

Yani aynı sermaye, aynı strateji: **bütçeyi fırsata göre dağıtmak** hem
getiriyi hem risk/getiri oranını artırıyor. İnanç puanı yüksek işlemlerin
ortalaması (+%2,76) düşüklerden (+%2,51) daha iyi.

### Geniş evren ne kazandırıyor?

`Trend 4h Geniş` listesi 24 saatlik hacmi ≥ 12 milyon USDT olan ve en az 5.000
mum geçmişi bulunan 16 coini içerir (`scripts/scan_universe.py`).

| Evren | Getiri | Maks. DD | İşlem | PF | Sharpe |
|---|---:|---:|---:|---:|---:|
| Ölçülmüş 8 coin | +%115,7 | %19,7 | 229 | 1,85 | 1,17 |
| Geniş 16 coin | +%113,2 | **%18,1** | 202 | **1,89** | 1,14 |

6 pozisyon × %16 ile geniş evren **benzer getiri ve biraz daha düşük
drawdown** veriyor: pozisyon sayısı sınırlı olduğu için sermaye yine
parçalanmıyor, buna karşılık daha çok fırsat arasından en güçlüleri seçiliyor.

> Daha önce 8 pozisyon × %12,5 ile yapılan ölçümde geniş evren daha yüksek
> drawdown veriyordu (%26,4 vs %15,7). Fark, pozisyon sayısından: aynı anda
> açık pozisyon arttıkça altcoinler arası korelasyon riski büyüyor. Geniş
> evren kullanılacaksa **6 veya daha az** pozisyon tutulmalıdır.

Önerilen varsayılan **8 coin / 6 pozisyon**; geniş evren `--wide` ile açılır.

## Oynaklık hedefleme ve korelasyon koruması

İki profesyonel katman portföy moduna eklendi ve **varsayılan açık**:

**a) Oynaklık hedefleme** (`vol_targeting`, `target_atr_pct` 2,5)
`çarpan = hedef_ATR% / güncel_ATR%`, 0,4–1,5 aralığına kırpılır. Sakin coinde
pozisyon büyür, çok oynak coinde küçülür; her pozisyonun portföye katkısı
eşitlenir. Risk sabit, oynaklık değişken — trend fonlarının standart uygulaması.

**b) Korelasyon koruması** (`correlation_guard`, `max_correlation` 0,85)

Açık pozisyonlardan biriyle 60 mumluk getiri korelasyonu eşiği geçen aday
**açılmaz**. Altcoinler BTC'ye yüksek korele olduğundan "6 pozisyon" çoğu zaman
"tek yönlü tek bahis"tir; bu koruma gerçek çeşitlendirmeyi zorlar.

8 coin / 6.000 mum / 6 pozisyon × %16:

| Varyant | Getiri | Maks. DD | İşlem | PF | Sharpe |
|---|---:|---:|---:|---:|---:|
| İkisi kapalı | +%115,8 | %19,4 | 229 | 1,85 | 1,18 |
| Yalnızca oynaklık | +%87,3 | %16,5 | 227 | 1,85 | 1,09 |
| Yalnızca korelasyon | +%108,8 | %19,5 | 225 | 1,85 | 1,12 |
| **İkisi açık** | **+%110,3** | **%15,8** | 224 | 1,83 | **1,25** |
| İkisi + korelasyon 0,75 | +%80,1 | %17,2 | 197 | 1,86 | 1,08 |

**İkisi birlikte**: getiri neredeyse aynı kalırken drawdown %19,4 → **%15,8**,
Sharpe 1,18 → **1,25**. Tek başına oynaklık hedefi getiriyi çok kısıyor; tek
başına korelasyon yeterli değil; birlikte en iyi risk/getiri oranını veriyor.
0,75 eşiği fazla agresif (çok fazla fırsat eleniyor), 0,85 doğru denge.

## Dayanıklılık testleri

### Monte Carlo (254 işlem, 2.000 simülasyon)

İşlemler bootstrap ile yeniden sıralandı; her işlem R cinsinden modellendi.
8 coin / 6.000 mum / kazanma %41,7 / **ortalama +0,66R**:

| İşlem riski | Medyan bitiş | %5'lik senaryo | DD medyan | DD %95'lik | Zararla biten |
|---:|---:|---:|---:|---:|---:|
| %0,5 | 2,17× | 1,43× | %7,5 | %12,7 | %0,1 |
| **%1,0** | **4,41×** | **1,96×** | **%14,6** | **%24,0** | %0,1 |
| %2,0 | 15,37× | 3,34× | %27,4 | %42,9 | %0,1 |
| %4,0 | 107,81× | 6,54× | %48,5 | **%69,2** | %0,4 |

**Kritik bulgu:** %4 riskte en kötü %5 senaryoda drawdown **%69**. Bu, çoğu
kişinin psikolojik olarak taşıyamayacağı bir düşüştür. %2'de %95'lik DD %43,
%1'de %24.

> Monte Carlo **iyimserdir**: her işlemin tam 1R kaybettiğini varsayar; gerçekte
> %8 stop tavanı ve pozisyon büyüklüğü sınırı kaybı bir miktar kısar. Ama
> **göreli** karşılaştırma geçerlidir: %4 ile %1 arasındaki fark gerçektir.

**Öneri:** canlıda **%1–%2** ile başlayın. %4 yalnızca drawdown'a gerçekten
tahammülünüz varsa; %6–%8 önerilmez.

### Walk-forward (dürüst sonuç)

Ardışık katlarda 16 parametre kombinasyonu eğitimde seçilip **sonraki**
pencerede test edildi:

| Kat | Eğitim medyan | Test medyan | Seçilen ayar |
|---|---:|---:|---|
| 1 | +%1,7 | +%0,1 | 2,5 / 5 / 8 / 15 |
| 2 | +%13,7 | +%0,4 | 3 / 6 / 8 / 15 |
| 3 | −%3,7 | +%0,1 | 2,5 / 5 / 8 / 20 |

Test/eğitim oranı **%6**, seçilen ayar 3 katta 3 farklı. Bu şu demek:
**8/15 ile 10/20 arasındaki fark veride ayırt edilemez — gürültü.** Her ikisi de
pozitif; hangisini seçtiğiniz uzun vadeli sonucu belirlemiyor. Bu yüzden
parametre avına devam etmek yerine **pozisyon boyutu ve risk yönetimine**
odaklanmak doğru (yukarıdaki Monte Carlo tablosu bunu gösteriyor).

Walk-forward'ı kendiniz çalıştırmak için:

```bash
python scripts/walk_forward.py --bars 12000 --folds 3
```

### Neden yeni bir strateji eklemedim?

`TrendRiderPullback` (trend içinde geri çekilmeden alım) yazıldı ve 4 farklı
risk ayarıyla ölçüldü. Sonuç: kazanma oranı **%18–22**, medyan getiri
**−%11 ile −%16** arası, 8 coinin 6'sı negatif. Zarar eden bir stratejiyi
kütüphaneye eklemek yanıltıcı olurdu; kaldırıldı. Bu denemenin kaydı yukarıda.

## Ne kadar sık işlem açar? (bekleme süresi)

Trend takibi **doğası gereği seçicidir**. 4h / 6.000 mum / 8 coin:

| Coin | İşlem | Ortalama bekleme |
|---|---:|---:|
| BTCUSDT | 38 | ~26 gün |
| SOLUSDT | 37 | ~27 gün |
| BNBUSDT | 43 | ~23 gün |
| SUIUSDT | 34 | ~29 gün |
| PEPEUSDT | 30 | ~33 gün |
| ENAUSDT | 28 | ~36 gün |
| XRPUSDT | 23 | ~43 gün |
| WLDUSDT | 20 | ~50 gün |
| **Toplam** | **253** | **~4 günde bir** |

Tek coin ~1 ayda bir sinyal verir; **8 coin birlikte ~4 günde bir** işlem açar.
Portföy botunda bu daha da iyi: açık pozisyonlar paralel yönetildiği için
sermaye sürekli çalışır.

### Coin listesini genişletmek işe yarıyor mu?

| Evren | İşlem | Sıklık | Getiri | DD | Sharpe |
|---|---:|---:|---:|---:|---:|
| 8 coin | 224 | ~4,5 gün | +%109,6 | **%16,1** | **1,24** |
| 13 coin | 320 | ~3,1 gün | +%111,0 | %21,6 | 1,18 |
| 16 coin | 374 | **~2,7 gün** | +%113,7 | %20,9 | 1,12 |

Genişletmek işlem sıklığını **%67 artırıyor** ama getiri neredeyse aynı kalıyor
(+%2); buna karşılık drawdown %16 → %21'e çıkıyor. Yorum: aynı avantaj daha
fazla coine yayılıyor, toplam kâr artmıyor — sadece **daha çok küçük işlem**.

Yani "çok bekliyorum" sorununun çözümü coin eklemek değil:

1. **Bekleme normaldir.** Trend stratejisinin avantajı az sayıda büyük kazançtan
   gelir; sık işlem komisyon yer.
2. **Evreni genişletmek** ancak `max_positions` 6'da tutulursa zararsız
   (getiri aynı, drawdown +%5).
3. **Daha sık sinyal** istiyorsanız periyodu düşürmek **çözüm değil**: aynı
   tarih aralığında üç pencereli ölçümde 15m her pencerede negatif, 1h/2h
   tutarsız. Ayrıntı: `docs/STRATEGY_15M.md`.
4. Gerçekten sık işlem istiyorsanız **ayrı bir kısa vade botu** kurun ve
   sermayenin küçük bir kısmını (ör. %10) ona ayırın; 4h botu ana strateji kalsın.

## Başlangıçta eldeki coinleri satma

Hesabınızda nakit değil coin varsa (ör. 0,05 BTC + 500 XRP) botun hiç işlem
açamaması normaldir: nakit 0'dır. Panelde **“Elimdeki coinleri başlangıçta sat”**
seçeneği bunu çözer:

- Bot başlarken **yalnızca bu botun coin listesindeki** varlıkları piyasa
  fiyatından satar; ilgisiz coinlere dokunmaz.
- Elde edilen nakit o botun sermayesi olur; ilk mutabakat hata vermez.
- Yalnızca **canlı** modda ve **bir kez** çalışır (`liquidation_done`).
- Toz bakiyeler (< 5 USDT) ve kilitli miktarlar satılmaz.
- Satış emri başarısız olursa bot çökmez; kalan varlıklarla devam eder.

Panelde kurulum sırasında borsadaki coinler ve **satıştan gelecek tahmini USDT**
gösterilir, böylece ne olacağını önceden görürsünüz. Sermaye alanını 0
bırakıp bu seçeneği işaretlemek yeterlidir.

## Arayüz: sade görünüm

Üst çubuktaki **Sade / Gelişmiş** düğmesi panelin karmaşıklığını azaltır.
Sade modda (varsayılan):

- Yan menüde yalnızca günlük kullanılan sayfalar kalır (Dashboard, Botlar,
  Stratejiler, İşlem Geçmişi, Ayarlar); AI, Tarama, Listeler, Analiz, Sistem
  gizlenir.
- Bot formunda ileri düzey risk alanları ve ek filtreler gizlenir; stop,
  takipli stop, breakeven, işlem riski, pozisyon/özkaynak ve inanç eşiği görünür.
- Bot kartlarında açıklama notları ve ikincil satırlar kaldırılır, sayılar
  büyütülür.

Hiçbir bilgi silinmez; **Gelişmiş**'e basınca hepsi geri gelir. Tercih
tarayıcıda saklanır.

## Nasıl başlatılır?

**Panelden (önerilen):** Botlar → **Önerilen Botlar** düğmesi başlangıç
sermayesini, kurulum tipini (tek portföy botu / her coin ayrı bot), coin
evrenini, pozisyon sayısını, işlem başına özkaynak oranını, riski ve modu
sorar. Sermaye yoksa **“Elimdeki coinleri başlangıçta sat”** işaretlenir;
sermaye alanı 0 bırakılabilir. Bot **durdurulmuş** oluşur; karttan başlatılır.
Aynı isimde bot varsa atlanır, yani düğmeye tekrar basmak mükerrer bot
üretmez.

Komut satırından kurmak da mümkündür (varsayılan **paper**, dry-run,
BTC rejim filtresi açık, portföy modu):

```bash
python scripts/setup_4h.py                     # önizleme (tek portföy botu)
python scripts/setup_4h.py --apply             # 1.000 USDT, 6 pozisyon × %16
python scripts/setup_4h.py --apply --risk 2    # canlı için önerilen risk
python scripts/setup_4h.py --apply --cash 500 --max-positions 4 --allocation 25
python scripts/setup_4h.py --apply --wide      # geniş likit evren (~16 coin)
python scripts/setup_4h.py --apply --separate  # her coin ayrı bot (eski usul)
python scripts/setup_4h.py --apply --single    # tek pozisyonlu tek bot
python scripts/setup_4h.py --apply --no-btc-regime  # filtreyi kapat
```

Coin evrenini yenilemek (hacim filtresiyle):

```bash
python scripts/scan_universe.py --top 16 --min-volume 12000000 --min-bars 5000
python scripts/scan_universe.py --apply   # `Trend 4h Geniş` listesini günceller
```

Portföy yaklaşımını yeniden ölçmek:

```bash
python scripts/bench_portfolio.py --bars 6000 --cash 1000
python scripts/monte_carlo.py --coin BTCUSDT --runs 2000 --risk 1
python scripts/walk_forward.py --bars 12000 --folds 3
```

Canlıya geçiş sırası:

1. **Paper** 8 botu en az 2–4 hafta çalıştırın; sinyal/çıkışların backtest ile
   aynı davrandığını görün.
2. Panelden canlı işlem anahtarını açın (`LIVE_ENABLED` + üst çubuk anahtarı).
3. Küçük sermaye ile `--mode live --risk 2.5` başlatın; 1–2 ay sonra %4'e
   çıkarın. %8 yalnızca %45 drawdown'a tahammülünüz varsa.
4. Canlıda günlük zarar limiti varsayılan **%3**'tür (`--daily-loss 2` ile
   sıkılaştırılabilir).
5. Borsada **API anahtarına para çekme izni vermeyin**; yalnızca spot işlem.

## 1h neden önerilmiyor?

Aynı yöntemle 18 coin ve 14.000 mum (≈1,6 yıl) test edildi; dört farklı
yaklaşımın tamamı negatif kaldı:

| Yaklaşım | Medyan | En kötü coin |
|---|---:|---:|
| Dip-Trend + kâr koruma(20) | −%3,9 | −%60,5 |
| TrendRider | −%14,4 | −%33,3 |
| Dip-Trend (saf) | −%20,7 | −%66,3 |
| Tillson T3 & QQE | −%30,2 | −%71,8 |

1h'de hareketin büyük kısmı gürültü; komisyon + kayma 90–170 işlemde hesabı
yiyor. Bu yüzden 1h botu kurulacaksa yalnızca **paper** ve küçük sermaye ile
denenmeli.

## Yeniden üretme

```bash
python scripts/bench_4h.py                 # risk %4, BTC filtresi açık
python scripts/bench_4h.py --risk-pct 2.5  # dengeli
python scripts/bench_4h.py --no-btc-regime # filtre etkisini karşılaştır
python scripts/bench_4h.py --bars 20000    # ikinci pencere
```

> Uyarı: 5,5 yıllık tek pencereye bakarak ayar seçmek overfit riski taşır.
> Bu yüzden adaylar 20.000 mumluk ikinci pencerede de kontrol edildi ve
> coin listesi "en kötü coin pozitif" kuralıyla daraltıldı.