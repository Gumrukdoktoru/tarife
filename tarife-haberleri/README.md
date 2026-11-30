# Tarife Haberleri

23 ekonomi + uluslararası kuruluşlardaki gümrük tarifesi, ticaret savunması (damping/telafi/korunma),
menşe ve sınıflandırma duyurularını her gün izleyen sistem.

- **Günlük bülten:** [`bulten/`](bulten/README.md) – her gün 08:00 (Türkiye saati) otomatik üretilir.
- **Kaynak listesi:** [`sources.json`](sources.json) – 66 kaynak. `limited` alanı bilinen erişim sorunlarını açıklar.
- **Ham veriler:** `data/runs/<tarih>.json` (günlük sonuç), `data/state.json` (görülen öğeler).

## Nasıl çalışır

1. `tarife_takip.py` her kaynağı indirir: RSS/Atom akışları, HTML sayfalardaki bağlantılar, JSON.
2. Öğeleri önceki günle karşılaştırır, yalnızca **yeni** olanları kaydeder. Sayaç ve tarih gibi gürültü filtrelenir.
   Yüksek hacimli kaynaklarda (`"filter": true`) yalnızca tarife ile ilgili anahtar kelimeleri içeren öğeler alınır.
3. `bulten.py` Türkçe Markdown bülteni yazar. ⭐ işaretli satırlar tarife ile ilgili anahtar kelime içerir.
4. `gunluk.sh` ikisini çalıştırır ve sonucu depoya işler.

```bash
pip install -r requirements.txt
./gunluk.sh            # bugünün taraması + bülten
python3 tarife_takip.py --only eu-ojl,uk-tra   # tek kaynak testi
```

## Ağ gereksinimi

Claude Code bulut oturumunda **tarife-haberleri** ortamı kullanılır; bu ortamın izin listesinde tüm kaynak
alan adları vardır. Yeni kaynak eklerken alan adını da ortamın izin listesine ekleyin.

## Bakım

- **Her Ocak:** yıl içeren URL'leri güncelleyin (Kanada Gazette `.../p2/<yıl>/...`, Şili, Peru, Meksika).
- 7 gün üst üste erişilemeyen kaynaklar bültende uyarı olarak gösterilir.
- Bilinen sınırlı kaynaklar: İsviçre (Akamai 403), CBP/USITC (bot koruması), CROSS API, Meksika DOF,
  Hindistan CBIC ve Çin GACC (SSL zinciri), Kanada Maliye ve Avustralya ADC/DFAT (IP engeli),
  Filipinler BOC ve Vietnam gümrüğü (coğrafi engel), Tayland DFT (503).
