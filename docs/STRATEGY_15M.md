# 15m Botu — Neden Önerilmiyor ve Alternatifi

Bu belge **dürüst bir ölçüm** kaydıdır. 15m için bot istendi, ölçüldü ve sonuç
negatif çıktı. Aşağıda nedenini, sayıları ve gerçekten işe yarayan alternatifi
bulacaksınız.

## Kısa cevap

**15m spot trend takibi bu maliyetlerle kârlı değil.** Sebep strateji değil,
aritmetik: 15m'de hareket küçük, komisyon+kayma sabit.

| | Değer |
|---|---|
| Gidiş-dönüş maliyet | ~%0,30 (komisyon %0,1×2 + kayma %0,05×2) |
| 15m bir mumun ortalama hareketi | ~%0,2–0,4 |
| Ölçülen işlem sayısı (368) | toplam sürüklenme **~%48** |

Yani strateji her işlemde ortalama %0,3 kazanmak zorunda ki sadece **başabaş**
gelsin. 15m'de bu kadar küçük bir kenar yok.

## Ölçüm 1: strateji taraması (12 coin, tek pencere, risk %1,5)

> Bu tarama **tek bir 15m penceresinde** yapıldı (25.000 mum ≈ 260 gün). Amaç
> adayları elemek; asıl periyot karşılaştırması Ölçüm 4'te, aynı tarih
> aralığıyla ve üç ayrı pencerede yapılıyor.

| Strateji | Medyan | En iyi coin | Pozitif coin | DD | İşlem | Kazanma |
|---|---:|---:|---:|---:|---:|---:|
| TrendRider (4h sürümü) | −%41,9 | −%21,6 | 0/12 | %44,6 | 161 | %36 |
| Super_Trend | **−%16,2** | +%4,5 | 1/12 | **%18,8** | 39 | %31 |
| 15m Kısa Vade | −%43,5 | −%31,1 | 0/12 | %44,0 | 138 | %37 |
| 15m Kısa Vade (BTC) | −%42,7 | −%30,4 | 0/12 | %43,2 | 130 | %37 |
| 15m Kısa Vade Pro | −%36,2 | −%22,9 | 0/12 | %36,4 | 101 | %37 |
| 15m Trend Avcısı | −%47,5 | −%30,3 | 0/12 | %46,1 | 143 | %36 |

Hiçbir hazır 15m stratejisi pozitif değil. En az kaybeden `Super_Trend`
(işlem sayısı en düşük olduğu için).

## Ölçüm 2: maliyet hipotezi kanıtı

Aynı ayar, komisyon ve kayma **sıfırlanınca**:

| Ayar | Maliyetli | Maliyetsiz | İşlem |
|---|---:|---:|---:|
| don10, cd5 (mevcut) | **−%40,9** | **−%3,5** | 160 |
| don50, cd20 | −%33,6 | −%1,1 | 128 |
| don100, cd30 | −%29,6 | −%1,8 | 122 |
| don200, cd50 | −%27,8 | −%2,4 | 107 |

**Kanıt:** maliyet olmadan strateji neredeyse başabaş (−%3,5), maliyetle −%41.
Aradaki **37 puan tamamen işlem maliyeti**.

Aritmetiği netleştirelim: gidiş-dönüş ~%0,30 (komisyon %0,1×2 + kayma
%0,05×2). 15m'de bir mumun ortalama hareketi ~%0,2–0,4. Yani strateji her
işlemde ortalama %0,3 kazanmak zorunda ki sadece başabaş gelsin. Bu kadar
küçük bir kenar 15m'de yok — bu yüzden sonuç **üç ayrı pencerede de** negatif.

## Ölçüm 3: sinyal kalitesini artırmak işe yarıyor mu? (tek pencere)

İnanç eşiğini (`min_conviction`) yükselterek işlem sayısını azaltmak:

| Eşik | İşlem | Sıklık | Getiri | DD | PF |
|---:|---:|---:|---:|---:|---:|
| 0,0 | 800 | 0,3 gün | −%42,9 | %45,6 | 0,90 |
| 0,5 | 619 | 0,4 gün | −%37,1 | %39,8 | 0,87 |
| 0,6 | 431 | 0,6 gün | −%20,6 | %23,2 | 0,98 |
| **0,7** | 283 | 0,9 gün | **−%10,9** | **%15,6** | **1,04** |
| 0,8 | 67 | 3,9 gün | −%12,4 | %13,2 | 0,56 |

Eşik 0,7'de PF 1,04'e çıkıyor (kenar sıfırın üstünde) ama getiri hâlâ negatif:
maliyet sürüklenmesi kenarı yiyor. 0,8'de örneklem çok küçülüyor (67 işlem).

> Bu tablo tek pencerede üretildi; eşiği büyütmek işlem sayısını düşürdüğü için
> **yön** olarak güvenilir, ama kesin sayılar pencereye bağlı. Asıl karar
> Ölçüm 4'teki üç pencereli tabloya dayanmalı.

## Ölçüm 4: doğru cevap hangi periyot? (aynı tarih aralığı)

> **Önemli düzeltme:** Önceki sürümde periyotları **mum sayısı** eşitlenerek
> kıyaslamıştım (15m'ye 25.000 mum ≈ 260 gün, 4h'ye 3.285 mum ≈ 547 gün). Bu
> yanlıştı: 15m yarı sürede, farklı piyasa koşullarında ölçülmüş oluyordu.
> Aşağıdaki tablolar **birebir aynı başlangıç ve bitiş tarihini** kullanır;
> mum sayısı periyoda göre değişir (doğrusu budur).

Aynı strateji, aynı coin seti (8 coin), portföy modu (4 pozisyon × %25, inanç
eşiği 0,6), BTC rejim filtresi açık. Üç ayrı 365 günlük pencere:

### Pencere 1 — 2023-01-01 → 2024-01-01 (boğa; al-tut +%117)

| Periyot | Mum | İşlem | Sıklık | Getiri | DD | PF | Sharpe |
|---|---:|---:|---:|---:|---:|---:|---:|
| 15m | 35.036 | 768 | 11 sa | **−%42,8** | %53,7 | 0,95 | −2,46 |
| 1h | 8.760 | 245 | 36 sa | −%6,1 | %31,7 | 1,02 | −0,15 |
| 2h | 4.381 | 135 | 65 sa | +%20,4 | %22,0 | 1,33 | 0,91 |
| 4h | 2.191 | 81 | 108 sa | +%17,4 | %24,6 | 1,25 | 0,83 |

### Pencere 2 — 2024-06-01 → 2025-06-01 (yatay; al-tut +%15)

| Periyot | Mum | İşlem | Sıklık | Getiri | DD | PF | Sharpe |
|---|---:|---:|---:|---:|---:|---:|---:|
| 15m | 35.041 | 797 | 11 sa | **−%40,6** | %41,9 | 1,04 | −2,14 |
| 1h | 8.761 | 223 | 39 sa | **+%26,1** | %18,6 | 1,45 | 1,09 |
| 2h | 4.381 | 115 | 76 sa | +%5,5 | %17,4 | 1,42 | 0,35 |
| 4h | 2.191 | 62 | 141 sa | +%21,5 | **%15,2** | **1,82** | 1,06 |

### Pencere 3 — 2025-11-30 → 2026-11-30 (ayı; al-tut −%46)

| Periyot | Mum | İşlem | Sıklık | Getiri | DD | PF | Sharpe |
|---|---:|---:|---:|---:|---:|---:|---:|
| 15m | 35.041 | 511 | 17 sa | **−%21,0** | %25,9 | 1,08 | −1,22 |
| 1h | 8.761 | 150 | 58 sa | −%11,1 | %22,1 | 1,00 | −0,54 |
| 2h | 4.381 | 83 | 106 sa | **−%21,7** | %27,2 | 0,46 | −1,47 |
| 4h | 2.191 | 42 | 209 sa | −%5,4 | **%13,7** | 0,77 | −0,32 |

### Özet: tutarlılık

| Periyot | P1 | P2 | P3 | Pozitif | Ortalama | En kötü DD |
|---|---:|---:|---:|---:|---:|---:|
| 15m | −%42,8 | −%40,6 | −%21,0 | **0/3** | **−%34,8** | %53,7 |
| 1h | −%6,1 | +%26,1 | −%11,1 | 1/3 | +%3,0 | %31,7 |
| 2h | +%20,4 | +%5,5 | −%21,7 | 2/3 | +%1,4 | %27,2 |
| **4h** | +%17,4 | +%21,5 | −%5,4 | **2/3** | **+%11,2** | **%24,6** |

### Yorum — dürüst olan

1. **15m üç pencerede de negatif.** Bu artık şans değil, sistematik. Sebebi
   maliyet matematiği (Ölçüm 5). 15m spot trend takibi kullanılmamalı.
2. **4h en tutarlı:** en yüksek ortalama (+%11,2), en düşük en kötü drawdown
   (%24,6), en az işlem (maliyet sürüklenmesi en az).
3. **2h ve 1h pencereler arasında savruluyor.** P2'de 1h en iyi (+%26), P3'te
   2h en kötü (−%22). Daha önce "2h daha sık işlem verir, getiri benzer"
   demiştim — **yanlıştı**, tek pencereye bakmışım. Üç pencerede 2h ortalaması
   +%1,4 ve en kötü drawdown'ı 4h'den yüksek.
4. **Pratik sonuç:** işlem sıklığını artırmak kârı artırmıyor; maliyeti ve
   oynaklığı artırıyor. "Daha sık işlem" isteği trend takibiyle çözülmez.

## Neden 15m'yi yine de seçenek olarak bıraktım?

Panelde **15m** seçeneği var ama:

- Etiketi **“deneysel”** ve kartında ölçülen sonuç (−%21) yazıyor.
- Seçildiğinde onay penceresi çıkıyor: *“15m ölçümde −%21 verdi; yalnızca test
  modu önerilir. Devam?”*
- Varsayılan risk %1'e düşürülüyor, pozisyon sayısı 4, özkaynak %25.

Amaç: kararı sizin vermeniz, ama **ne olacağını bilerek**. Sadece paper modda
denemenizi öneririm; gerçek para ile negatif beklentili bir sistemi çalıştırmak
istatistiksel olarak kayıptır.

## 15m'yi kârlı hale getirmenin gerçek yolları

Maliyet matematiğini değiştirmeden 15m kârlı olamaz. Değiştirebileceğiniz üç
şey var:

1. **Komisyonu düşür.** Binance'te BNB ile ödeme %25 indirim verir
   (%0,1 → %0,075). Maker emirler %0,02'ye kadar iner ama trend girişleri
   genelde taker'dır. Yine de toplam maliyeti ~%25 azaltır: −%41 → ~−%30.
   Tek başına yetmez.
2. **İşlem sayısını 10 kat azalt.** Günde 1-2 işlem yerine 2-3 günde bir.
   Bu zaten 2h/4h demek.
3. **Farklı bir kenar türü kullan.** Trend takibi 15m'de çalışmıyor; kısa vadeli
   **mean-reversion** (aşırı satım dönüşü) veya **funding/basis arbitrajı**
   farklı bir oyun. Bu kod tabanında ölçülmüş bir mean-reversion kenarı yok;
   eklemek ayrı bir araştırma projesi olur ve ben ölçmeden önermem.

## Öneri

| Amaç | Kurulum |
|---|---|
| Ana sermaye, en iyi risk/getiri | **4h** · 6 pozisyon × %16 · risk %1-2 |
| Daha yüksek getiri (daha derin düşüş) | **4h Yoğun** · 5 pozisyon × %28 · risk %5 |
| Farklı piyasa rejimlerinde çeşitlendirme | 4h + 2h birlikte (sermayenin %70 / %30'u) |
| 15m izleme / deneme | **15m** · 4 pozisyon × %25 · risk %1 · **sadece paper** |

> Yeni bir yapı eklemeden önce **kuralı çalıştırın**:
> `python scripts/compare_structures.py` — +20 puan ve üç rejimde pozitif
> koşulunu sağlamıyorsa kabul edilmez.

> 2h'yi tek başına ana strateji yapmayın: aynı tarih aralığında üç pencerede
> +%20 / +%6 / −%22 verdi. Birlikte çalıştırmak (farklı periyotlar farklı
> zamanlarda sinyal üretir) tek başına 2h'den daha dengeli.

Ayrıca 4h'de beklemeyi kısaltmanın ikinci yolu **coin sayısını artırmak**:
8 coin ~4,5 günde bir işlem, 16 coin ~2,7 günde bir (getiri aynı, DD +%5).
Bkz. `docs/STRATEGY_4H.md`.

## Yeniden üretme

```bash
# 15m strateji taraması (12 coin)
python scripts/bench_15m.py

# periyot karşılaştırması — AYNI tarih aralığında
python scripts/bench_periods.py --days 365
python scripts/bench_periods.py --start 2024-06-01 --end 2025-06-01
python scripts/bench_periods.py --start 2023-01-01 --end 2024-01-01
```

> `bench_periods.py` tarih aralığını **tek kez** belirler ve tüm periyotlara
> aynı `start`/`end` ile verir; mum sayıları periyoda göre farklı olur. Bu,
> farklı piyasa koşullarında kıyaslama hatasını önler.
