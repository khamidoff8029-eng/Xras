# XRAS Player 0.14.0 — Play/Pause gecikme düzeltmesi

Tarih: 25 Ekim 2026. Kapsam yalnız Player komut gecikmesi ve yeni evrensel TEST Setup'tır.

## Sonuç ve dosya

Yeni dosya: `dist/player/0.14.0-playpause-test-20261025/XRASPlayer-Setup-0.14.0-PlayPause-TEST.exe`

- Boyut: 29.999.312 byte.
- SHA-256: `a1290cacd4533903c1d2621344654f7982d57680f9a33181227c0c400821a033`.
- Sürüm 0.14.0, imzasız TEST; dört runtime Setup içine gömülüdür.
- Windows 7 SP1 x86/x64 için Python 3.8.10; Windows 10 x86/x64 ve Windows 11 x64 için mevcut modern profiller korunur.
- Yeni bağımlılık, Windows API veya backend deployment gereksinimi eklenmedi.

## Doğrulanan neden

Önceki 0.14.0 kaynağında `Client.heartbeat()` şu işleri aynı sırada yapıyordu:

1. Yerel IP için hostname çözümleme.
2. Ses motorundan telemetri okuma.
3. Bekleyen anons/ACK kayıtlarını uzlaştırma.
4. Heartbeat HTTP isteği.
5. Müzik komutunu alma, uygulama ve ACK.
6. `run_session()` içinde ayrıca 5 saniye bekleme.

Bu nedenle komut, bir sonraki heartbeat turunu ve o turun önceki işlerini bekliyordu.
HTTP çağrılarının mevcut timeout'u 10 saniye olduğundan yavaş ağ/yanıt bu beklemeyi büyütebiliyordu.
Backend kodunda Play/Pause için ek 5 saniyelik zamanlayıcı yok: mevcut
`GET /api/player/music-command`, pending komutu atomik olarak dispatched yapıp hemen döndürüyor.

Kontrollü tekrar üretimde heartbeat HTTP yanıtına 2 saniye gecikme eklendi.
Ses sürücüsü ve gerçek ağ kullanılmadan komut uygulama/ACK zamanı ölçüldü:

| Komut | Önceki 0.14.0 | Yeni TEST adayı |
|---|---:|---:|
| Pause | 7,000 saniye | 1,016 saniye |
| Play | 7,015 saniye | 1,000 saniye |

Bu ölçüm gerçek Windows 7 hoparlör gecikmesi değildir. Kod yolundaki beklemeyi
yeniden üretir ve bu beklemenin kaldırıldığını doğrular. Gerçek cihaz/ağ/codec
gecikmesi ayrıca ölçülmelidir.

## Düzeltme

- Komut alımı heartbeat'ten ayrıldı. Doğrulanmış her oturum için yalnız bir komut
  tüketicisi çalışır; sağlıklı bağlantıda aralık 1 saniyedir.
- Heartbeat 5 saniyede kalır; DNS, heartbeat yanıtı ve anons uzlaştırması komut
  tüketicisini bekletmez. Heartbeat artık ikinci kez komut tüketmez.
- Mevcut komut claim/ACK sözleşmesi, kayıp ACK tekrar denemesi, next/previous
  tekrar önleme ve açık play/pause davranışı korunur.
- Ağ hatasında 5 saniye geri çekilme uygulanır. 401/403 sesi ve oturumu durdurur.
- Oturum kapanınca tüketici durdurulur ve parent thread tarafından join edilir;
  eski oturumdan komut işleyen sahipsiz thread bırakılmaz.
- Komut alma trafiği cihaz başına sağlıklı durumda yaklaşık 0,2 GET/s'den
  1 GET/s'ye çıkar. Daha kısa aralık veya sunucuda değişiklik gerektiren long-poll
  eklenmedi.

Paneldeki "Uygulandı / Duraklatıldı" yazısı mevcut heartbeat ve frontend yenileme
aralıklarına bağlıdır. Setup bu paneli değiştirmez. Sesin komutu uygulamasıyla
panelin yeni durumu göstermesi ayrı zamanlardır; panelin yaklaşık 10 saniyelik
yenilemesi bu çalışmada değiştirilmedi. Ağ isteği veya sürücü takılırsa gerçek
cihazda koşulsuz 1 saniye garantisi yoktur.

## Otomatik testler

| Kontrol | Sonuç |
|---|---|
| Çalışma ağacı Player tam suite, Python 3.12.10 x64 | 176/176 geçti |
| Yeni 0.14.0 aday tam suite, Python 3.8.10 x86 | 154/154 geçti |
| Yeni 0.14.0 aday tam suite, Python 3.8.10 x64 | 154/154 geçti |
| Yeni 0.14.0 aday tam suite, Python 3.14.9 x86 | 154/154 geçti |
| Yeni 0.14.0 aday tam suite, Python 3.12.10 x64 | 154/154 geçti |
| İlgili backend müzik/acil komutları, izole gerçek Mongo replica seti | 38 geçti, 0 atlanan |
| Son evrensel Setup'ın derlenmiş selector kontrolü | 9 kabul + 7 ret vakası geçti |
| Aynı payload'larla ayrı TEST kimliği altında kurulum/onarım/kaldırma | Geçti |
| Kurulu modern-x64 payload, frozen Tk/TLS/DPAPI/MCI kontrolleri | 8/8 geçti |
| Eski universal Setup + önceki dört profil Setup/payload hash kontrolü | Değişmedi |
| İlgili kaynaklarda `git diff --check` | Geçti |

Tüm runtime testleri Windows 11 build 26200 host üzerinde çalıştı; legacy Python
ile test yapmak gerçek Windows 7 testi anlamına gelmez. Testler devre dışı
bırakılmadı. Adayın ilk test koşusunda eksik test destek dosyaları ve eski
heartbeat-tüketici beklentisi düzeltildi; son dört koşunun tamamı başarılıdır.

Mevcut pilot kurulum tespit edildiğinden teslim edilen Setup'ın tam kurulumu
aynı kayıt kimliğiyle yapılmadı. Mevcut pilot korunarak, aynı Player payload'ları
ve selector ile yalnız kurulum kimliği ayrılmış bir kabul Setup'ı kullanıldı.
Onarım, yanlış runtime klasörünü reddetme ve kaldırma bunun üzerinde sınandı.
Teslim edilen Setup'ın kendi selector testi doğrudan son dosyada çalıştırıldı.

## Kaynaklar ve kanıt

- `windows-player/player.py`: ortak Player komut döngüsü düzeltmesi.
- `windows-player/tests/test_command_latency.py`: bloke heartbeat sırasında Pause/Play,
  yinelenen Pause, tek tüketici, yetki reddi, backoff ve Stop regresyonları.
- `.cache/player-playpause-014-20261025/source/windows-player/`: önceki 0.14.0
  pilot kaynağından ayrı oluşturulan tam aday; 0.14.0 arayüz ve süre gösterimi korunur.
- Adaydaki `tests/test_pilot_protocol.py`: heartbeat'in tek HTTP isteği yaptığı ve
  ayrı komut tüketiminin mevcut API'yi kullandığı doğrulanır.
- `.cache/prepare_playpause014.py`, `build_playpause014.py`, `accept_playpause014.py`,
  `measure_playpause014.py`, `test_playpause_backend.py`, `finalize_playpause014.py`:
  yalnız yerel hazırlama/derleme/test yardımcıları.
- Teslim klasöründeki `PLAYER-CHANGES.patch`, `TEST-MANIFEST.json`, `SHA256SUMS.txt`
  ve `validation/`: değişiklik, dört payload'ın hash'leri ve ham test kanıtları.

Backend ve frontend için bu görev kapsamında işlev değişikliği yapılmadı.
Kapsam düzeltmesinden önce bu oturumda yapılan ilgisiz denetim değişiklikleri
geri alındı; oturum başındaki kullanıcı değişiklikleri korundu.

## Windows 7 kabulü ve geri dönüş

1. Yeni Setup'ın SHA-256 değerini kontrol edin. Eski Setup dosyasını saklayın.
2. Eski Player'ı tray üzerinden Çıkış ile kapatın. Aynı cihaz anahtarıyla iki
   Player çalıştırmayın. Yeni TEST Setup'ı kurun; doğru legacy x86/x64 seçimini doğrulayın.
3. Aynı parçanın ortasında en az 10 Pause/Play çifti deneyin. Tıklama zamanı,
   duyulan ses değişimi ve panel durum güncellemesini ayrı ayrı kaydedin.
   Panel onayı gelmeden yeni komut gönderilmesine ilişkin mevcut panel kuralı korunur.
4. Müzik, anons, ses seviyesi, ağ kesintisi/geri gelişi, Stop/Çıkış ve yeniden
   başlatma kontrollerini yapın. Yetki reddinde sesin durduğunu doğrulayın.
5. Sorunda yeni Player'ı kapatıp eski Setup/Player'a dönün; şifreli ayarları ve
   ACK journal'ını silmeyin.

Gerçek Windows 7 SP1 ve Windows 10 cihaz testleri bekliyor. Legacy runtime'ın
mevcut EOL durumu değişmedi; bu dosya imzasız TEST'tir. Canlı Atlas, Render,
GitHub, cihaz eşleme veya dağıtıma dokunulmadı; commit/push yapılmadı.
