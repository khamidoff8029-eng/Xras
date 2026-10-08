# XRAS — Paket 7: Kaldığı yerden devam ve kabul raporu

Tarih: 8 Ekim 2026. Çalışma dizini: `C:\faz\yinede yenı\app`.

## Sonuç

Bilgisayar kapanmadan önce diske kaydedilmiş Paket 7 uygulaması korunarak devam
edildi. Acil anons/hak sistemi, yayın ACK ve crash recovery, motor telemetrisi
ve ses revizyonu yerel kabul testlerinden geçti. Yeniden baştan geliştirilmedi.
İncelemede bulunan iki Player hatası düzeltildi ve eksik regresyonlar eklendi.

Son backend: **249 TOTAL / 248 PASS / 0 FAIL / 1 SKIP**.
Son tam Player: **126 TOTAL / 126 PASS / 0 FAIL / 0 SKIP**.
Temiz frontend production build ve Paket 1/4/6/7 tarayıcı kontrolleri geçti.
Bu sonuç fiziksel Windows 7/10 saha sertifikasyonu veya production deployment değildir.

## Kurtarılan çalışma

İlk incelemede Paket 7 raporu yoktu, fakat aşağıdaki kaynaklar ve testler vardı:

- `backend/player_controls.py`: cihaz bazlı aylık hak, politika, rezervasyon,
  başlatma/tamamlanma/başarısız/belirsiz durumları; normal anons prepare/state API'si.
- `backend/server.py`: kontrol router entegrasyonu, volume_revision, motor
  telemetrisi, delivery filtreleri, yeni koleksiyon index ve cascade cleanup.
- `backend/tests/test_package7_controls.py`: 10 fake ve 10 gerçek Mongo sözleşme testi.
- `windows-player/emergency.py`, `speech.py`, `delivery_journal.py`: yerel TTS,
  personel doğrulaması, DPAPI ile kalıcı yayın aşamaları.
- `windows-player/player.py`, `playback.py`, `announcements.py`, `ui.py`:
  acil yayın arayüzü/worker, öncelik, duck/restore, ACK recovery, telemetri ve
  panel ses revizyonunun uygulanması.
- `windows-player/tests/test_package7_emergency.py`: başlangıçta 17 test.
- `frontend/src/pages/Devices.jsx` ve `frontend/scripts/check-package7-browser.py`:
  hak/politika ekranı, XRAS yazma/yönetici okuma ayrımı, online/offline motor
  durumu ve ses onayı göstergeleri; 6 sentetik tarayıcı senaryosu.

Mevcut yeni dosyaların zaman damgaları 8 Ekim 11:33–11:56 civarındaki çalışmayla
uyumluydu. Git çalışma ağacı Paket 1–6 değişikliklerini de içeriyordu.
Paket 6 raporundaki placeholder açıklaması ile bu yeni kaynakların birlikte
incelenmesi Paket 7 kapsamını belirledi. Ayrı Paket 7 commit/baseline olmadığından
HEAD diff'inin tamamı Paket 7'ye atfedilmedi; kapanmadan önceki niyetin tüm
ayrıntıları yalnız dosya zaman damgalarından kesin olarak çıkarılamaz.

## Bu devam oturumunda tamamlanan işler

1. Acil anons hata yolunda MCI motoru geçici WAV klasöründen **önce** kapatılır.
   ExitStack ile kaynak temizliği finally içinde doğru sıraya taşındı.
   Başarılı/hatalı yayından sonra dosya `PlaybackStop.files` kümesinden çıkarılır.
2. TTS alt süreç ortamı filtresi Windows'un büyük harfli `SYSTEMROOT` anahtarını
   koruyacak şekilde düzeltildi. Önceki filtre System.Speech çalışmasını
   bozuyordu. Ortam allowlist'i korunur; uygulama secret'ları aktarılmaz.
3. Native TTS testi yalnız gerçekten dil sesi eksik olduğunda skip eder.
   Önceki genel “ses” eşleşmesi gerçek sentez hatasını yanlışlıkla gizliyordu.
4. Beş anlamlı Player regresyonu eklendi: hata sırasında close/cleanup sırası,
   başarılı yayın sonrası dosya takibi, normal anons ACK kaybında yalnız ACK
   recovery, normal started crash'in uncertain olması, uppercase SYSTEMROOT
   korunurken sentetik secret'ın alt sürece aktarılmaması.
5. Player README'sindeki eski “anons yok” ifadesi güncellendi; acil yayın,
   haklar, dil sesi gereksinimi, ACK/crash ve telemetri sınırları belgelendi.
6. Bu rapor hazırlandı. Backend ve frontend'deki kurtarılan kodlar bu oturumda
   yeniden yazılmadı; mevcut testlerle doğrulandı.

## İşleyiş ve garanti sınırları

- Varsayılan hak cihaz başına **50/takvim ayı**, saat dilimi Europe/Istanbul.
  XRAS limit/dil/timezone/enabled politikasını değiştirir; yönetici kendi tenant
  cihazının durumunu okur. Geçmiş kullanım policy değişikliğiyle silinmez.
- Rezervasyon hem Device Key hem yetkili personel bearer gerektirir. Tenant,
  müşteri/şube/cihaz aktivasyonu ve güncel key transaction içinde tekrar
  doğrulanır; start sırasında personelin halen yetkili olduğu kontrol edilir.
- Rezervasyon 120 saniye hakkı tutar. Başlatma tek seferliktir. Yalnız completed
  ACK sayacı artırır; eşzamanlı tekrar ACK'ler tekrar ücretlendirmez.
  Ay devrinde ACK rezervasyonun ayına yazılır. Çok geç ACK sırasında limit
  dolmuşsa sonuç `completed_unbilled` olur; oynanmış ses tekrar başlatılmaz.
- Metin 1–100 karakterdir. Windows PowerShell/.NET System.Speech çevrimdışı
  WAV üretir; seçilen dilin kurulu etkin sesi gerekir. WAV en fazla 60 saniye /
  5 MiB, oynatma en fazla 65 saniye. Başka dile veya sahte sese fallback yoktur.
- Acil yayın normal anonsu duraklatır, müziği %20 seviyesine indirir.
  Tamamlanınca normal anons ve güncel müzik tercihi geri gelir.
- Normal anons yeni Player'da prepare/start/completed ACK kullanır;
  eski claim endpoint korunur. DPAPI günlüğü metin/parola/token içermez.
  Completed kayıt restart/heartbeat sırasında yalnız ACK gönderir; started
  kayıt uncertain olur ve otomatik tekrar oynatılmaz.
- Crash sonrası başlatılmış sesin gerçekten tamamlanıp tamamlanmadığı bilinemez.
  Exactly-once fiziksel ses veya hoparlör çıktısı garantisi verilmez.
  Bu belirsizlikte kullanım sayılmaz. Günlük dosyası cihaz başına tek Player
  kullanımını varsayar; süreçler arası dosya koordinasyonu sağlamaz.
- Telemetri gerçek motor durumuna dayanır; heartbeat tek başına “ses çalıyor”
  anlamına gelmez. Sesin hoparlörden duyulduğunu telemetri kanıtlamaz.
  Aynı hedef ses değerini panelden yeniden yazmak yeni volume_revision üretir;
  yeni revizyon yerel slider override'ını kaldırır.
- Bağlı cihazda yetki yaklaşık 5 saniyede tekrar kontrol edilir. Acil yayında
  transient ağ kesintisi 65 saniyelik maksimum süreyi uzatmaz; offline cihaz
  yetki iptalini anında öğrenemez. Stop/Exit motorları kapatır.

## Doğrulama

| Kontrol | Son sonuç |
|---|---|
| Tam backend, izole gerçek Mongo replica set | 249 total, 248 pass, 0 fail, 1 skip; 38,798 saniye |
| Paket 7 backend | 20 pass: aynı 10 sözleşme fake ve gerçek Mongo üzerinde |
| Mongo | 8.3.9, writable primary, replica `xrasPackage6`, wire 28; mevcut runner yeniden kullanıldı |
| DB/process cleanup | Kalan test DB sayısı 0; yalnız runner'ın kendi mongod süreci kapatıldı, geçici runtime temizlendi |
| Tam Windows Player | 126 pass, 0 fail, 0 skip; 11,489 saniye |
| Paket 7 Player | 22 test, tam suite içinde; native DPAPI ve gerçek en-US TTS dahil |
| Native Windows | MCI WAV/MP3, dual motor, Tk, DPAPI, İngilizce WAV sentezi geçti |
| Python 3.8 grammar ve Windows/TLS politikası | Tam Player suite içinde pass |
| Temiz npm ci / dependency graph / production build | Pass; dotenv kopyalamayan mevcut allowlist runner |
| Artifact | Current-source SHA256, dirty metadata, CSP HTML, tek main bundle, source map yok: pass |
| Paket 1 browser | 24 pass: 6 anons/schedule, 6 cihaz, 5 login, 7 playlist |
| Paket 4 browser | 21 pass |
| Paket 6 browser | 6 pass |
| Paket 7 browser | 6 pass: XRAS ve manager için online/offline/hak politikası |
| CSP browser | Own scripts, inline/untrusted engelleme, blob audio: pass |
| Calendar / pagination / config | Sırasıyla 16 / 12 / 12 assertion pass |
| git diff --check | Pass |

Host: **Windows 11 10.0.26200 x64, Python 3.12.10**.
Frontend artifact: `C:\Users\User\AppData\Local\Temp\xras-package2-clean-kv6d598t\build`.
Backend origin sentetik `https://backend.example.invalid`; bu artifact canlı
ortam ayarlarıyla hazırlanmış bir dağıtım değildir. Browser API/verileri
sentetiktir. npm dependency deprecation uyarıları sürer; yeni audit iddia edilmez.

İlk sandbox Player koşusu native Tk/MCI/DPAPI erişim hataları verdi. Normal
Windows erişiminde bunlar geçti. Native TTS'nin ilk koşusunda genel hata yanlış
skip oluyordu; SYSTEMROOT ve skip filtresi düzeltildikten sonra **skip kalmadı**.
CSP script'i ilk bağımsız çağrıda gereken test URL değişkeni olmadığı için
çalışmadı; sonra owned loopback server/test URL ile çalıştırıldı ve geçti.

## Tekrar çalıştırma

```powershell
backend/.venv/Scripts/python.exe -B -u backend/scripts/check_package6.py --mongod 'C:\Program Files\MongoDB\Server\8.3\bin\mongod.exe'
# windows-player dizininde, normal Windows erişimiyle:
../backend/.venv/Scripts/python.exe -B -m unittest discover -s tests
# proje kökünde:
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package2-clean.py
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package1-browser.py --production-dir <build>
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package4-browser.py <build>
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package6-browser.py <build>
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package7-browser.py <build>
node frontend/scripts/check-package2-artifact.cjs <build>
```

Backend runner dotenv yüklemez; disposable loopback Mongo kullanır.
Testler UUID veritabanları oluşturur ve temizler. Mevcut production URI,
müşteri kayıtları veya Mongo servisi test hedefi yapılmadı.

## Doğrulanamayan saha kapsamı

- Backend'deki tek skip: ayrı standalone Mongo reddi testi; runner yalnız
  replica set kurar. Transaction, rollback, tenant, quota ve ACK yarışları geçti.
- Fiziksel Windows 7 SP1 ve Windows 10 cihazlarda Python/Tk/DPAPI/TLS/codec,
  TTS, tray/autostart ve uzun süreli oynatma kabulü yapılmadı.
- Gerçek Python 3.8 runtime testi yapılmadı; grammar geçmesi saha kabulü değildir.
  Yeni Windows API veya pip bağımlılığı eklenmedi. Mevcut Windows 7 SP1 / Python
  3.8 politikası, Windows 10/11 modern runtime ve TLS 1.2+ doğrulaması korundu.
- Bu hostta kurulu masaüstü sesleri ru-RU ve en-US idi; **tr-TR kurulu değildi**.
  İngilizce gerçek sentez geçti; Türkçe TTS ancak onaylı Türkçe ses kurulu hedef
  cihazda doğrulanabilir. Ses kurulumu veya sistem değişikliği yapılmadı.
- Gerçek XRAS HTTPS/Device Key/storage ile uçtan uca saha yayını, fiziksel ses,
  çok cihazlı senkronizasyon, Mongo failover ve uzun süreli soak testi yapılmadı.

## Koruma teyidi

Paket 1–6 kaynakları korunmuştur. Başlangıçtaki tüm çalışma ağacı değişiklikleri
ve mevcut dosyalar tutulmuştur; eski diff veya `frontend/yarn.lock` silinme
durumu bu oturumda değiştirilmemiştir. Yalnız bu oturumun geçici tanı dosyası
işi bittikten sonra kaldırılmıştır. `.env` ve gizli bilgiler okunmadı/değiştirilmedi.
Git reset/clean/restore, commit, push ve deploy yapılmadı.
