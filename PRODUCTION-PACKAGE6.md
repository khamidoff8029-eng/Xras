# XRAS — Paket 6: Anons ve zamanlama motoru

Tarih: 8 Ekim 2026. Çalışma dizini: `C:\faz\yinede yenı\app`.

## Sonuç

Normal panel anonsu, backend saatine göre playlist/anons zamanlaması ve Windows Player oynatma entegrasyonu tamamlandı. Paket 1–5 çalışmalarının mevcut kaynakları ve güvenlik kuralları korundu. Bu sonuç yerel kabul kapsamındadır; production veya fiziksel Windows cihaz sertifikasyonu değildir.

Son backend koşusu: **229 TOTAL / 228 PASS / 0 FAIL / 1 SKIP**. İzole gerçek MongoDB 8.3.9 replica seti kullanıldı. Player ve frontend sonuçları aşağıdadır.

## 1. Normal anons akışı

1. Panelde anons oluşturulur, ses dosyası yüklenir ve hedef şube/cihazlar seçilir.
2. Aktif, ses dosyalı anonsun **Yayınla** düğmesi yeni yayın kimliğiyle backend'e istek gönderir. Create/edit/upload tek başına normal yayın başlatmaz. Zamanlanmış yayın ayrı olarak otomatik işler.
3. Player 5 saniyede bir bekleyen olayları alır; dosyayı Device Key ile kendi backend origin'inden indirir. Metadata başka origin'e veya başka owner endpoint'ine yönlendiremez.
4. Oynatma öncesi claim transaction'ı müşteri/şube/cihaz aktivasyonunu, güncel key'i, tenant'ı, hedefi ve olayın süresini tekrar doğrular. Cihaz+olay kimliği MongoDB'de atomik tüketilir.
5. Ayrı MCI motoru anonsu oynatırken müzik kendi parçasında devam eder. Müzik seviyesi %20'ye iner. Anons tamamlanınca önceki seviyeye dönülür; anons sırasında slider/backend değeri değişmişse güncel tercih uygulanır.

Panel hata retry'ı aynı request_id'yi korur, eşzamanlı form/buton gönderimleri engellenir. Kuyruğa alındı mesajı fiziksel cihazın ses çıkardığını iddia etmez. Aynı anonsun yeni normal yayını, henüz alınmamış önceki normal yayının yerini alır; bu alan birden fazla manuel yayın saklayan tarihçe değildir.

Normal yayın ve zamanlanmış anons başlangıcı en fazla **5 dakika** içinde alınabilir. Daha eski olaylar reconnect sonrası topluca oynatılmaz. Anonslar öncelik yüksekten düşüğe, ardından başlangıç ve sabit olay kimliği sırasıyla seri oynar; başlayan anons başka anons tarafından kesilmez. Aynı anonsun aynı UTC başlangıcına denk gelen birden fazla zamanlaması tek occurrence olur. Oynatma için üst süre sınırı 10 dakikadır.

## 2. Zamanlama kuralları

- Saat kararını backend verir. IANA `timezone` alanı kullanılır; mevcut kayıtların varsayılanı `Europe/Istanbul`'dur. Player'a zoneinfo veya yeni bağımlılık eklenmedi; backend'in mevcut tzdata bağımlılığı kullanılır.
- `date` ve `days` birlikte seçilirse kesişim uygulanır. Tarih/gün yoksa her gün uygulanır. Başlangıç HH:MM; bitiş aynı gün içinde daha geç olmalıdır.
- Playlist zamanlaması başlangıç–bitiş aralığında cihazın normal playlist atamasını geçici olarak geçersiz kılar. Bitiş boşsa yerel gece yarısına kadar sürer. DB'deki kalıcı cihaz ataması değiştirilmez.
- Playlist çakışmasında yüksek `priority` (1–10), sonra en geç başlangıç, sonra alfabetik sabit schedule ID kazanır. Aktif olmayan/eksik/yabancı tenant playlist seçilmez. Kazanan sona erince hâlâ geçerli diğer zamanlama veya cihazın normal playlist'i kullanılır.
- Anons zamanlaması başlangıçta tek olay üretir. Beş dakikalık catch-up penceresi açık bitişten daha geçe uzamaz. Anonsun kendi hedefi ile schedule hedefi birlikte sağlanmalıdır.
- Her hedef kümesinin içinde şube ve cihaz seçimi birleşimdir. Ancak iki liste de boşsa tüm müşteri cihazları hedeflenir. Panel seçenekleri müşteriye göre filtrelenir; backend foreign-reference doğrulaması korunur.
- DST'de olmayan yerel saat atlanır. Tekrarlanan saatin ilk occurrence'ı kullanılır; aynı yerel gün için ikinci occurrence tekrar yayın oluşturmaz.
- Backend yeniden başlatmasında zamanlama DB'den deterministik çözülür. Player yeniden başlatmasında tüketilmiş olay Mongo ledger nedeniyle tekrar verilmez. Geçerli playlist aralığı yeniden hesaplanır.
- Playlist değişimi çalan parçada mevcut yaklaşık 30 saniyelik config kontrolünde fark edilir; yeni anons kontrolü yaklaşık 5 saniyedir. HTTP/download ve ağ gecikmesi bu süreleri uzatabilir. Kesin milisaniye senkronizasyonu iddia edilmez.

Panel saat dilimi, öncelik ve cihaz hedeflerini oluşturma/düzenleme payload'ına gönderir. Bitişsiz playlist zaman çizelgesinde gece yarısına kadar gösterilir.

## 3. Windows Player ve bağlantı devamlılığı

Anons worker'ı müzik/heartbeat'ten bağımsızdır; aynı oturumun stop sinyalini kullanır. Stop/Exit iki ses motorunu kapatır, worker drain tamamlanır ve geçici sesler temizlenir. Tray, DPAPI, otomatik müzik, eski event generation izolasyonu ve ses kontrolü korunur. Yeni Windows API veya pip bağımlılığı eklenmedi; runtime kaynakları Python 3.8 grammar kontrolünden geçer.

Müzik oturum içinde geçici, en fazla 100 MiB cache kullanır. Bağlantı kopunca daha önce indirilen müzik ve mevcut parça son doğrulamadan itibaren en fazla 5 dakika devam edebilir; playlist zamanlamasının daha erken bitişi lease'i kısaltır. Süre monotonic clock ile ölçülür, cihaz duvar saatindeki değişiklik lease'i uzatmaz. Süre dolunca ses kesilir ve bağlantı tekrar denenir. Yeni/henüz indirilmemiş parça offline indirilemez; restart'ta cache korunmaz.

İndirilmiş anons transient network hatasında devam edebilir; 5 dakikalık yetki yenileme sınırı ve 10 dakikalık maksimum oynatma sınırı vardır. Bağlı durumda anons sırasında scope yaklaşık 5 saniyede tekrar kontrol edilir. HTTP 401/403 ortak oturumu durdurur. Offline cihazda pasifleştirme veya key rotation anında öğrenilemez; bu gecikme sınırı açık bir tasarım sınırıdır.

## 4. Tekrar önleme ve güvenlik sınırı

`broadcast_deliveries` kayıtlarının `_id` değeri cihaz+event hash'idir. Transaction içindeki müşteri write lock ve MongoDB benzersiz `_id` kuralı eşzamanlı tüketimi serileştirir. Oynatma başlamadan tüketim kalıcılaştırılır; bu **at-most-once** seçimidir. Claim sonrası process crash, motor hatası veya Stop olayı anonsun kaçırılmasına yol açabilir. Fiziksel ses çıkışının exactly-once veya tamamlanmış oynatma garantisi verilmez. Gerektiğinde operatör yeni normal yayın başlatabilir.

Ledger için 30 günlük TTL ve tenant/device index eklendi. Cihaz/anons/müşteri silmede ilgili kayıtlar aynı mevcut transaction içinde temizlenir. Mevcut cascade/rollback regresyonları geçti. Yeni endpoint'ler rol, tenant, aktivasyon ve Device Key kontrollerini kullanır. HTTPS/TLS 1.2+, sertifika/hostname doğrulaması, redirect reddi, strict audio MIME/boyut/transport doğrulaması ve DPAPI değiştirilmedi.

## 5. API ve veri modeli

- `POST /api/announcements/{aid}/broadcast`: tenant yönetici yetkisiyle normal yayın; `request_id`.
- `GET /api/player/announcements`: eski `announcements` alanı korunur; `events` ve `server_time` eklenir. Legacy listede mevcut iki-query batch davranışı korunur; pending event ledger sorgusu gerektiğinde eklenir.
- `POST /api/player/announcements/{aid}/claim`: Device Key ile olay tüketimi; `event_id`, boolean `claimed`.
- `GET /api/player/config` ve `/playlist`: aktif zamanlamaya göre etkin playlist. Config `schedule_id` ve `valid_for_seconds` ekler; eski alanlar korunur.
- Schedule: IANA timezone, priority 1–10; announcement priority de 1–10 doğrulanır. Eski kayıtlar timezone/priority varsayılanlarıyla okunur; geçersiz tarihi saat dilimi/saat kayıtları fail-closed olur.
- Announcement: normal yayın için `broadcast_id`, `broadcast_at`. Yeni collection: `broadcast_deliveries`.

Backend ve yeni Player birlikte güncellenmelidir. Eski Player yeni backend'de mevcut müzik sözleşmesini kullanabilir, fakat yeni anons worker'ını içermez. Yeni Player eski backend'de anons event/claim desteğini bulamaz; müzik döngüsü ayrı kalır. Bu görevde dağıtım yapılmadı.

## 6. Değişen dosyalar

Backend:

- `backend/server.py`: publish/claim, etkin playlist ve due events; schema, scope, ledger index/cleanup.
- Yeni `backend/broadcast_engine.py`: saf server-clock/IANA/DST/hedef/öncelik kararları.
- Yeni `backend/tests/test_package6_broadcast.py`: 6 saf politika, 9 fake DB, 9 gerçek DB test metodu.
- Yeni `backend/scripts/check_package6.py`: mevcut MongoDB servisine bağlanmadan kendi geçici replica setini başlatır, tam runner'ı çalıştırır ve kapatır.

Frontend:

- `frontend/src/pages/Announcements.jsx`: Yayınla, retry request ID, cihaz hedefleri.
- `frontend/src/pages/Scheduling.jsx`: timezone/priority/cihaz hedefleri, doğru bitişsiz playlist çizelgesi.
- Yeni `frontend/scripts/check-package6-browser.py`: iki rol için 6 sentetik API browser senaryosu.

Player:

- `windows-player/player.py`: anons event/claim ve ortak güvenli audio download.
- `windows-player/playback.py`: duck/restore, ikinci motor stop/pause/volume, worker drain, bounded session cache/lease.
- Yeni `windows-player/announcements.py`: normal/zamanlanmış anons worker'ı.
- Yeni `windows-player/tests/test_package6_announcements.py`: 18 yeni test metodu.
- `windows-player/README.md`: yeni akış, öncelik, reconnect ve tekrar önleme sınırları.

Rapor: yeni `PRODUCTION-PACKAGE6.md`. Git HEAD'e göre toplam diff önceki paketleri de içerir; tamamı Paket 6 değişikliği değildir.

## 7. Doğrulama sonuçları

| Kontrol | Sonuç ve kapsam |
|---|---|
| Tam backend / gerçek Mongo replica set | **229 TOTAL, 228 PASS, 0 FAIL, 1 SKIP**; son koşu 29,726 saniye |
| Mongo metadata | **8.3.9**, `xrasPackage6`, writable primary=true, wire=28, session timeout=30 |
| Yeni gerçek Mongo anons kabulü | **9 PASS**; publish/idempotent retry, hedef kesişimi, öncelik/dedup, scope/key kontrolü, etkin playlist, claim rollback/cleanup, HTTP Player akışı |
| Eşzamanlı claim | 8 istekten yalnız 1 claimed=true; tek ledger kaydı, restart/re-read'de aynı olay verilmez |
| Gerçek Player HTTP akışı | urllib Client loopback HTTP API'den WAV indirir, transaction claim yapar, duck/restore ve duplicate suppression çalışır. DB gerçek/fake iki fixture'da; storage ve ses motoru sentetiktir |
| Tam Windows Player suite | **104 PASS, 0 FAIL**; mevcut 86 + yeni 18 test |
| Native dual MCI | Test hostunda iki mute WAV motoru birlikte playing; anons close sonrası müzik playing kalır. Hoparlör/mikrofonla akustik ölçüm değildir |
| Python 3.8/Windows static compatibility | PASS; runtime dosyalarının grammar kontrolü, OS/runtime/TLS politikaları tam Player suite içindedir; toplam test sayısına tekrar eklenmez |
| Clean npm ci / dependency graph / CI production build | PASS; dotenv içermeyen geçici build, ESLint/syntax başarılı |
| Artifact | PASS; current frontend source digest, dirty metadata, CSP HTML, tek main bundle, source map yok |
| Paket 1 browser | 24 PASS: 6 anons/schedule, 6 cihaz, 5 login, 7 playlist |
| Paket 4 browser | 21 PASS |
| Paket 6 browser | 6 PASS: iki rolde yayın retry/disabled kontrolleri, anons cihaz hedefi, timezone/priority ve gün sonuna playlist çizelgesi |
| CSP browser | PASS: own scripts, inline/untrusted block, blob audio |
| Calendar/timing | 16 assertion PASS |
| Pagination helper | 12 assertion PASS |
| Frontend config/template | 12 assertion PASS |
| git diff --check | PASS |

Player host: **Windows 11 10.0.26200 x64, Python 3.12.10**. Native MCI, Tk ve DPAPI erişimi normal Windows izinleriyle çalıştırıldı. Sandbox içindeki ilk native koşu Tcl/Tk erişimi ve MCI 277 hataları verdi; normal erişimde geçti. Yeni outage testinin ilk koşusunda sentetik monotonic fixture eksik tick nedeniyle bir assertion başarısızdı; fixture düzeltildi, runtime güvenlik politikası gevşetilmedi. Son incelemede duplicate occurrence birleştirmesinin başka olayların öncelik sırasını bozabileceği hata düzeltildi; yüksek/düşük duplicate arasına giren üçüncü olayın sırası fake ve gerçek Mongo'da yeniden doğrulandı.

Temiz son frontend build: `C:\Users\User\AppData\Local\Temp\xras-package2-clean-ltaf0r83\build`. Backend origin `https://backend.example.invalid` sentetiktir; artifact canlı kullanım için yapılandırılmadı. Dependency deprecation uyarıları sürer; bu çalışma yeni bir npm security audit sonucu iddia etmez.

## 8. İzolasyon ve yeniden çalıştırma

```powershell
backend/.venv/Scripts/python.exe -B -u backend/scripts/check_package6.py --mongod 'C:\Program Files\MongoDB\Server\8.3\bin\mongod.exe'
```

Runner boş geçici `xras-package6-*` dizininde yalnız loopback'e bağlı, rastgele portlu kendi mongod sürecini başlatır; mevcut Windows MongoDB servisini kullanmaz. Recursive cleanup öncesi geçici dizinin resolve edilmiş yolu doğrulanır. Testler UUID isimli veritabanları kullanır. Sonunda kalan test veritabanı sayısı **0** doğrulandı, yalnız owned süreç kapatıldı ve runtime/log dizini kaldırıldı. Mevcut MongoDB servisi Running kaldı. `.env` yüklemesi kapalı, application environment sentetiktir; production URI/secret kullanılmadı.

Player:

```powershell
# windows-player çalışma dizininde, normal Windows erişimiyle:
../backend/.venv/Scripts/python.exe -B -m unittest discover -s tests
```

Frontend:

```powershell
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package2-clean.py
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package1-browser.py --production-dir <build>
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package4-browser.py <build>
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package6-browser.py <build>
```

Browser API/storage tümü sentetik; gerçek müşteri verisi yoktur.

## 9. SKIP ve gerçek ortamda bekleyen işler

- Runner'ın tek SKIP'i ayrı gerçek standalone MongoDB reddi testidir; bağımsız standalone instance yapılandırılmadı. Gerçek replica-set transaction/rollback/race kabulü geçti.
- Fiziksel **Windows 7 SP1**, **Windows 10**, **Windows 11** cihazlarda codec/driver, sesin gerçekten kısılması/geri gelmesi, hoparlör çıkışı, uzun süreli dual MCI, tray/logon/autostart ve ağ kesintisi kabulü: **SKIP**. Windows 11 test hostundaki native test fiziksel saha kabulü değildir.
- Gerçek Python 3.8 runtime / Win7 TLS-root/DPAPI/Tk kombinasyonu: **SKIP**. Python 3.8 grammar geçmesi runtime veya OS kabulü değildir; önceki destek sınırlamaları korunur.
- Gerçek XRAS HTTPS domain'i, provisioned test Device Key, storage sağlayıcısı ve ses dosyasıyla tam cihaz yayını: **SKIP**. Loopback HTTP yalnız izole geliştirme/kabul yoludur; uzak HTTP açılmadı.
- Çok düğümlü replica set failover/network partition/majority dayanıklılığı, sharded cluster ve production Mongo ACL/FCV/TLS: **SKIP**. Tek düğümlü disposable replica set kullanıldı.
- Çok cihazlı senkron ses başlangıcı, fleet/load/soak testleri, acoustic completion telemetry ve alert/tarihçe sistemi bu paketin yerel kabulünde doğrulanmadı.
- Player'ın yerel **ACİL ANONS** metin/TTS/hak ekranı mevcut tasarım placeholder'ı olarak kalır. Bu paket panelde ses dosyasıyla oluşturulan normal anons ve schedule motorunu tamamlar; yeni TTS veya hak sistemi eklenmedi.

## Koruma teyidi

Paket 1–5 geri alınmadı. `.env`, secret ve korunan dosyalar değiştirilmedi. Gerçek müşteri/production verisi kullanılmadı. Windows launcher, TLS/DPAPI politikası ve dependency/lockfile değiştirilmedi. **Commit, push veya deploy yapılmadı.**
