# XRAS 0.14.1 — düzeltme, test ve Universal TEST Setup

26 Ekim 2026. Sonuç: güncel kaynaklardan tek Universal TEST Setup üretildi.
Önceki 0.14.0 Setup'ları korundu. Canlı Atlas/Render/GitHub işlemi, deployment,
commit veya push yapılmadı. Bu çalışma bir üretim kabul belgesi değildir.

## Teslim

`D:\faz\yinede yenı\app\dist\player\0.14.1-universal-test-20261026\XRASPlayer-Setup-0.14.1-Universal-TEST.exe`

- Sürüm: **0.14.1**, imzasız **TEST**.
- Boyut: **30.000.521 byte**.
- SHA-256: `b2797fa2b38e557f0884ccae7c4bd751226c7adfdd3de04eecca3f03b390d8c9`.
- Dört runtime içeridedir; kurulum sırasında runtime indirilmez.
- Yanında `TEST-MANIFEST.json`, `SHA256SUMS.txt`, `PLAYER-SOURCE-CHANGES.patch`
  ve ham sonuçları içeren `validation/` bulunur.
- Önceki Play/Pause Setup SHA-256 değeri değişmedi:
  `a1290cacd4533903c1d2621344654f7982d57680f9a33181227c0c400821a033`.
- Önceki daha eski Universal Setup'ın `695b5629…` hash'i de tekrar doğrulandı.

Ana Player kaynağı ile önceki 0.14.0 adayı karşılaştırıldı. Güncel 500 MiB indirme,
SP1/runtime güvenlik kontrolleri ve bootstrap düzeltmeleri korunarak eksik süre,
metadata/ses görünümü ve ayrı TEST ayar kimliği desteği birleştirildi. Sürüm,
eski 0.14.0 dosyalarıyla karışmaması için 0.14.1 olarak ayrıldı.

Yeni kurulumdaki backend adresi `https://xras.onrender.com/api`.
Kayıtlı ayar varsa mevcut adres ve şifreli anahtar yüklenmeye devam eder.
Stable, eski Package8 TEST ve Pilot014 TEST ayarları birbirine taşınmadı/silinmedi.
Yeni pilot aynı Pilot014 ayar, mutex ve autostart kimliğini korur.

## Panel gecikmesinin nedeni ve düzeltme

Komut gönderme API'si yalnız `pending` kabulünü döndürüyor. Eski panel bu yanıtı
yerel duruma almıyor, tüm cihaz listesini yeniden okuyordu. Sonraki durum okuması
10 saniyelik cihaz polling'ine kalıyordu. Ayrıca ACK yalnız komut sonucunu
kaydediyor; ses telemetrisi 5 saniyelik Player heartbeat'iyle ayrı güncelleniyor.
Cihaz listesi önbelleği gecikmenin ana nedeni değildi; fakat read-only telemetri
POST'larının müşteri önbelleğini gereksiz yere silmesi de giderildi.

Yeni akış:

- Gönderiliyor, sunucu kabul etti, Player onayladı, Player hata bildirdi ve
  sonuç doğrulanamadı durumları ayrıdır. POST kabulü başarı göstermez.
- Yalnız bu sekmeden gönderilen komutlar, mevcut tenant-korumalı telemetri API'si
  üzerinden izlenir. Başka müşteri veya Device Key istemciye taşınmaz.
- Bütün aktif kontroller tek ortak sorgu döngüsünü paylaşır. Aynı anda bir durum
  isteği, istekte en fazla 500 cihaz ve sağlıklı durumda yaklaşık 1 saniye aralık vardır.
- Tüm filo için 1 saniyelik polling eklenmedi. Normal 10 saniyelik polling korunur.
- ACK/failed, çevrimdışı cihaz, farklı komut, süre aşımı, sekme gizleme,
  sayfadan çıkma ve oturum değişikliği izlemeyi durdurur veya askıya alır.
- Takip en fazla 60 saniyedir; ağ hatasında geri çekilme ve en fazla üç başarısız
  durum okuması vardır. Komut POST'u otomatik tekrar gönderilmez.
- Geç gelen eski liste yanıtı yeni komutun ACK'ini ezmez. Çift tıklama senkron
  kilitle engellenir. Yeni komut reddedildiğinde eski başarı yeni başarı gibi görünmez.
- Play/Pause komut onayı ile son oynatma telemetrisi ayrı etiketlenir. Play ACK'i,
  gerçekten ses oynadığına dair uydurma bir `playing` telemetrisi oluşturmaz.

Kontrollü eski derleme ölçümü: ACK → panel **10–11 saniye**.
Yeni sabit saatli iki rol/38 senaryo testinde ACK → panel **1.000 ms**.

Ayrıca gerçek yerel HTTP, izole gerçek MongoDB, gerçek Player komut döngüsü,
sessiz Windows MCI ve Edge ile zaman damgaları ölçüldü:

| Rol / komut | İstek → kabul yanıtı | İstek → MCI uygulaması | İstek → başarılı ACK yanıtı | ACK → panel | İstek → panel |
|---|---:|---:|---:|---:|---:|
| XRAS Pause | 23 ms | 972 ms | 983 ms | 466 ms | 1.449 ms |
| XRAS Play | 19 ms | 509 ms | 518 ms | 876 ms | 1.394 ms |
| Manager Pause | 19 ms | 416 ms | 425 ms | 982 ms | 1.408 ms |
| Manager Play | 16 ms | 996 ms | 1.005 ms | 390 ms | 1.395 ms |

ACK zamanı Player'ın başarılı ACK HTTP yanıtını aldığı andır. Bunlar dört yerel,
ısınmış servis örneğidir; internet/Render gecikme garantisi veya akustik ölçüm değildir.
Önceki 7 saniye → yaklaşık 1 saniye Player iyileştirmesi korunur; heartbeat komut
tüketmez, oturum başına tek bağımsız tüketici çalışır. Mevcut claim/ACK güvenliği
korundu. Bağlantı kopmasında belirsiz komut otomatik yinelenmez; fiziksel
"tam bir kez" teslim garantisi verilmiyor.

## 500 MiB müzik

- Müzik dosyası sınırı **500 MiB**, multipart gövde sınırı **501 MiB**.
- Anons dosyası sınırı **25 MiB**, normal multipart gövde sınırı **26 MiB**.
- Büyük müzik için mevcut 900 saniyelik gövde bütçesi korundu. Büyük upload'lar
  worker başına birle sınırlandı; ikinci büyük yükleme 429 alır. Bağlantı kesilince
  yarım spooled dosya kapanır ve kapasite slotu bırakılır.
- Büyük dosyalar 1 MiB parçalarla sayılır, dosya nesnesinden doğrulanır ve storage'a
  dosya akışı olarak aktarılır. Parser okuması tek çağrıda 1 MiB, toplamda 16 MiB
  bütçelidir. Ogg'un küçük EOF-tail okuması bu bütçe içinde desteklenir.
- Büyük WAV'da kesik RIFF/data gövdeleri reddedilir. MP3 tag okuması mevcut 1 MiB
  sınırındadır. Süre, başlık, sanatçı ve albüm artık büyük dosyalarda da çıkarılır.
- Boş büyük-dosya form alanları gerçek sanatçı/albüm tag'lerini ezmez. Başlık boşsa
  dosyadan okunur; kullanıcı verdiği değeri koruyabilir. 500 MiB üstü dosya frontend
  submit sırasında da reddedilir. İlerleme %100 olsa bile sunucu sonucu beklenir.
- Storage 404 yeniden denemesi stream'i başa sarar. Yanlış storage yoluna ek olarak
  yanlış bildirilen büyük dosya boyutu da reddedilir. Başarısız kayıtlar mevcut
  gecikmeli GC aday mekanizmasıyla korunur; canlı obje silme yapılmadı.
- Track aktarım bütçesi 900 saniye; Player 500 MiB müzik ve 25 MiB anons sınırlarını
  ayrı uygular. Büyük parça 100 MiB cache'e kopyalanarak ikinci kez saklanmaz.

Gerçekçi testler:

| Kontrol | Sonuç |
|---|---|
| 500 MiB WAV, gerçek yerel HTTP upload → storage → Player download | **524.288.000 byte**, tüm SHA-256 değerleri eşit |
| Dosyanın gerçek süresi | **3:18:09** |
| Yerel upload süresi, storage 404 + tam yeniden gönderim dahil | **5,84 saniye** |
| İzlenen Python tahsis tepe değeri | **3,72 MiB**; toplam işletim sistemi RSS/cache ölçümü değildir |
| 500 MiB + 1 byte | 400; storage'a gönderilmedi, yeni track oluşmadı |
| 25 MiB üstü anons | Reddedildi |
| Gerçek kodlanmış 3 saatlik MP3 | **43.200.356 byte**, süre **10.800,065 saniye**, başlık/sanatçı korundu |
| MP3/WAV/M4A/AAC/OGG parser fixture'ları | Beşi de geçti |
| 500 MiB WAV'ın Windows 11 MCI'da sessiz açılışı, Pause/Resume | Geçti |

500 MiB zincirinde storage yerel akış sunucusu, veritabanı sentetik test adaptörüdür;
ayrı tam backend koşusu gerçek izole MongoDB transaction/HTTP sözleşmelerini sınar.
Frontend boyut sınırı testi tarayıcı RAM'ine 500 MiB ayırmadan File.size fixture'ı
kullanır; ilerleme testi sentetik XHR olayıdır. Bunlar gerçek 500 MiB HTTP testiyle
karıştırılmamalıdır. Üç-dört saat kesintisiz dayanım testi yapılmadı; uzun dosyanın
süresi, açılışı ve kısa Play/Pause işlemleri sınandı.

## Test ve derleme sonuçları

| Kontrol | Son sonuç |
|---|---|
| Tam backend, seri pytest, gerçek yerel replica set + standalone | **412 geçti, 357 alt test geçti, 0 atlanan** |
| Legacy x86 / Python 3.8.10 | **187/187**, 0 failure/error/skip |
| Legacy x64 / Python 3.8.10 | **187/187**, 0 failure/error/skip |
| Modern x86 / Python 3.14.9 | **187/187**, 0 failure/error/skip |
| Modern x64 / Python 3.12.10 | **187/187**, 0 failure/error/skip |
| Frontend üretim derlemesi, kaynak-hash artifact kontrolü | Geçti; gerçek subprocess exit 0 |
| ACK paneli | İki rolde **38 senaryo geçti** |
| Observer / önbellek / tek istek / oturum izolasyonu | Geçti |
| Mevcut beş müzik komutu, metadata, anons/zamanlama ve operasyon paneli browser regresyonları | Geçti |
| Büyük dosya UI sınırı/progress/hata | Üç senaryo geçti |
| Son Setup selector'ı | 9 kabul + 7 ret sentetik vaka ve native modern-x64 seçimi geçti |
| Aynı payload'larla ayrı TEST kimliğinde kurulum/onarım/kaldırma | Geçti; 8 frozen Tk/TLS/DPAPI/MCI kontrolü geçti |

Bütün Player runtime koşuları Windows 11 build 26200 host'ta çalıştı. Windows 7
üzerinde çalışmış gibi sunulmuyor. Mevcut pilot kurulum korunduğundan son Setup'ın
tam kurulumu aynı kayıt kimliğiyle yapılmadı; kurulum kabulü aynı payload'larla
ayrı kabul kimliğinde yapıldı. Son teslim dosyasının selector testi doğrudan son
dosyada çalıştı. Mevcut şifreli ayarlar/autostart hash kontrolleri değişmedi.

İlk koşularda yakalanıp giderilen sorunlar: komutsuz cihaz için null erişimi,
Ogg EOF-tail parser uyumsuzluğu, Python 3.8'de iki argparse diyaloğu ve eski yanıt
yarışı. Test fixture'larındaki eski tarih sırası ve tutulan XHR taşımasının ilerleme
varsayımı düzeltildi. İlk başarısız loglar saklandı. Son koşularda başarısız test
yok; testler kapatılmadı veya güvenlik sınırları gevşetilmedi.

## RAM ve sıralama

`.cache/build_playpause014.py` içindeki dört paralel executor kaldırıldı.
Profil testleri ve derlemeleri kesinlikle sırayla çalışır. Her profil öncesi ve
sonrası fiziksel RAM ölçülür; 1 GiB altında kullanılabilir RAM varsa yeni compiler
başlatılmaz. Bu çalışmada toplam görünen RAM 16.108 MiB idi:

| Profil | Derleme sonrası kullanım | Kullanılabilir RAM |
|---|---:|---:|
| Legacy x86 | %74 | 4.048 MiB |
| Legacy x64 | %74 | 4.090 MiB |
| Modern x86 | %75 | 3.898 MiB |
| Modern x64 | %76 | 3.831 MiB |

Backend ve frontend testleri paket derlemeleriyle paralel başlatılmadı.

## Değiştirilen kaynaklar

Bu liste görev değişiklikleridir; başlangıçtaki bütün dirty Git dosyaları bu işe
ait değildir. Önceki genel denetim değişiklikleri topluca geri alınmadı/dahil edilmedi.

- Backend: `server.py`, `production.py`, yeni `audio_file_validation.py`,
  yeni `tests/test_large_audio.py`.
- Frontend: `components/MusicControl.jsx`, `lib/api.js`, yeni
  `lib/musicCommandObserver.js`, `pages/Music.jsx`.
- Frontend testleri: `scripts/check-music-controls.py`, yeni
  `check-music-command-status.py`, `check-command-observer.cjs`, `check-large-music-upload.py`.
- Player: `player.py`, `playback.py`, `ui.py`, `bootstrap.py`, `desktop.py`, `release.py`;
  yeni `tests/test_large_music.py` ve önceki pilot testlerinden alınan `test_pilot_protocol.py`.
- Yerel `.cache/` hazırlama, sıralı build, ölçüm ve kabul yardımcıları ile bu rapor.

## Uyumluluk ve kalan kabul

| Hedef | Paket seçimi | Gerçek hedef OS kabulü |
|---|---|---|
| Windows 7 SP1 x86 / x64 | Legacy, Python 3.8.10 | **Yapılmadı** |
| Windows 8 / 8.1 x86 / x64 | Legacy, Python 3.8.10 | **Yapılmadı** |
| Windows 10 x86 / x64 | Modern | **Yapılmadı** |
| Windows 11 x64 | Modern x64 | Yerel native/sessiz otomatik kabul; saha/akustik kabul değil |

Windows 7'siz, Vista/XP, ARM64 ve desteklenmeyen seçimler reddedilir. PE başlığı
ve sentetik selector, Win7 API/CRT/CA/codec testinin yerine geçmez. Legacy
Python 3.8.10/OpenSSL 1.1.1k EOL durumu değişmedi. Dosya imzasız TEST'tir.

Yayına geçmeden önce gerçek hedeflerde kurulum/güncelleme/kaldırma, mevcut cihaz
eşlemesinin korunması, reboot/autostart, gerçek HTTPS/CA zinciri, fiziksel ses,
anons kesintisi/geri dönüş, ağ kopması ve uzun çalışma kabulü yapılmalıdır.
Gerçek browser → Render → gerçek storage 500 MiB kabulü ayrıca gereklidir.

Render Free kullanılıyorsa uyku/yeniden başlatma, geçici disk ve yüksek dış storage
trafiği kısıtları dikkate alınmalıdır. [Güncel Render Free dokümanı](https://render.com/docs/free).
Canlı planın RAM/disk/ingress gövde ve proxy timeout değerleri veya provider'ın
500 MiB garantisi bu yerel testten çıkarılamaz; hesap ayarları değiştirilmedi.
Uygulama limitleri reverse-proxy/rate-limit kabulünün yerine geçmez.

Frontend test derlemesi `https://example.invalid` adreslidir ve canlıya konmamalıdır.
Backend/frontend kaynakları yerelde hazırdır; canlı panel bu görevde değiştirilmedi.
Geri dönüş için yeni Player'ı kapatıp saklanan eski Setup/Player'ı kullanın;
şifreli ayarları ve ACK journal'ını silmeyin, aynı anahtarla iki Player çalıştırmayın.
