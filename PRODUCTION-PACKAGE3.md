# XRAS — Production Readiness Düzeltme Paketi 3

Tarih: 7 Ekim 2026. Çalışma: A02, A10, C01, C02, C03. Commit, push ve deploy yapılmadı.

Destek kapsamı düzeltmesi: Kullanıcının sonraki talimatıyla Windows 7'nin kapsam dışı olduğu ifadesi iptal edilmiştir. Player hedefleri Windows 7 SP1, Windows 10 ve Windows 11'dir. Bu düzeltme Paket 3 backend değişikliklerini geri almaz; gerçek Win7 cihaz doğrulaması hâlâ gereklidir.

## 1. Genel sonuç

**KISMEN TAMAMLANDI / ALTYAPI VE STORAGE PROVIDER DOĞRULAMASI GEREKİYOR.**

A02 bypass kapatıldı. A10 için mevcut customer transaction/parent-write lock ortak ilişki yazılarına genişletildi. C01 blocking işler threadpool'a alındı ve object GET streaming oldu. C02 N+1 ve sessiz cap sorunları giderildi. C03 güvenli, gecikmeli GC altyapısı ve tenant usage ölçümü eklendi; fiziksel silme varsayılan olarak kapalıdır.

Backend: **187 test; 144 PASS, 0 FAIL, 43 SKIP**. Paket 3'ün 41 yerel testi geçti; 21 yeni gerçek Mongo testi SKIP. Önceki 125 testin 103'ü geçti, 22'si gerçek Mongo ortamı nedeniyle SKIP kaldı. Mock transaction testleri gerçek Mongo izolasyonunun kanıtı olarak sayılmadı.

## 2. A02 — Pasif şube / cihaz taşıma

Eski davranışta Manager `branch_id=null` veya aktif bir şubeye geçiş yaparak pasif şube kontrolünden çıkabiliyordu.

Yeni politika:

- Manager pasif veya artık bulunamayan kaynak şubeden cihazı taşıyamaz; null, aktif ve başka pasif hedefler 403 olur.
- Aktif kaynak şubeden aynı tenant'ın aktif şubesine taşıma korunur; hedefte mevcut tek-cihaz kuralı devam eder.
- Manager başka tenant'a veya olmayan şubeye atama yapamaz; pasif hedefe atama yapamaz.
- XRAS pasif kaynaktan merkezi taşıma veya açık null ataması yapabilir. Bu işlem PATCH'te açıkça `branch_id` göndermeyi gerektirir.
- `branch_id=null`, şube suspension'ı bulunmayan cihaz anlamındadır; Player yine aktif customer ve aktif device gerektirir. Pasif şubedeki Manager bu duruma geçemez.
- Player config/playlist/audio erişimindeki pasif customer, branch ve device kontrolleri korunur. Cihaz silinirse eski Device Key geçersiz kalır; yeni cihaz oluşturma mevcut ayrı provisioning işlemidir.

## 3. A10 — İlişkiler, concurrency ve atomicity

Kod değişikliği öncesinde mevcut ilişkiler ve silme kararları çıkarıldı:

| İlişki | Invariant | Korunan silme politikası |
|---|---|---|
| Customer → child kayıtları | Child'ın customer'ı var olmalı | Customer: cihaz varsa RESTRICT; diğer ilişkili kayıtlar CASCADE, dosya kayıtları retirement |
| Branch → device | Varsa branch mevcut ve aynı tenant | Branch: atanmış cihaz varsa RESTRICT |
| Track → playlist.track_ids | Track mevcut ve aynı tenant | Track: playlist ID listelerinden DETACH; dosyalar retirement |
| Playlist → device.current_playlist_id | Playlist mevcut ve aynı tenant | Playlist: cihaz atamasını null yaparak DETACH |
| Playlist → schedule | `type=playlist`, geçerli tenant ref | İlgili schedule'ları CASCADE |
| Announcement → schedule | `type=announcement`, geçerli tenant ref | İlgili schedule'ları CASCADE; dosyalar retirement |
| Branch/device → announcement/schedule targets | Her hedef aynı tenant'ta mevcut | Hedefi DETACH; son açık hedef kaldırılırsa içerik pasifleştirilir, broadcast'a dönüşmez |

Ortak strateji: referans doğrulaması ve yazı aynı session/transaction içindedir; önce mevcut customer `_integrity_revision` yazı kilidi alınır. Snapshot-only kontrolün write-skew riski böyle önlenir. Driver transaction retry'si kontrolleri yeni snapshot'ta yeniden çalıştırır. Session ContextVar işlem sonunda ve hata halinde sıfırlanır. Önceki customer delete CASCADE/RESTRICT tasarımı korunur.

Kontrollü testler her iki işlem sırasını kapsar: branch delete + device create/update; track delete + playlist update; playlist delete + device assignment ve schedule create/update; announcement delete + schedule create/update; branch/device delete + announcement target update. Track delete/file retirement/playlist detach rollback testi de vardır.

Announcement upload'un uzak PUT'u retryable transaction dışında kalır. DB attachment, eski path CAS kontrolü ve eski dosyaların retirement'ı ortak customer transaction içinde yürütülür. Commit yanıtı belirsiz olduğunda yeni dosyanın kullanımını taze okumayla kontrol eden önceki güvenlik korunur.

**Standalone sınırı:** mevcut create davranışı ve ilişki içermeyen ad/volume gibi PATCH'ler korunur. İlişkisel delete ve referans/suspension alanlarını değiştiren PATCH'ler 503 döndürür. Tam ilişkisel yazma işlevi için replica set veya uygun sharded Mongo gerekir. Bu bir uygulama içi mutex ile gizlenmedi; birden fazla worker için gerçek Mongo transaction gerekir.

## 4. C01 — Event loop ve object download

Doğrulanan blocking noktalar: storage PUT/GET başlangıcı, bcrypt login/hash/seed, Mutagen/WAV doğrulaması. Bunlar AnyIO/Starlette'in sınırlı threadpool'u üzerinden çalışır. Storage init cache'i aynı süreçte thread-safe hale getirildi.

GET artık bütün object'i `response.content` ile RAM'e almaz. Upstream `stream=True`, 64 KiB chunk'lar ve async response kullanılır. Chunk okumaları threadpool'dadır; completion, iterator hatası ve başlanmış stream'in kapanmasında upstream kapatılır. Dosya authorization, Content-Type ve mevcut Player protokolü korunur. Range/206 eklenmedi.

Connect timeout 5s; init read 10s, PUT read 120s, GET/DELETE read 60s. Redirect takibi kapalıdır, requests'in TLS doğrulaması korunur. GET için chunk aralarında kontrol edilen 300s toplam bütçe vardır; bu sert deadline değildir, devam eden read timeout'u nedeniyle aşılabilir. Threadpool'u dolduran yüksek eşzamanlı yük ayrıca ölçülmelidir. Upload hâlâ en fazla 25 MiB kontrollü buffer kullanır; bu Paket 2 limitidir.

## 5. C02 — N+1, pagination, index ve kapasite

N+1 noktaları customers (üç sorgu/item), branches (iki sorgu/item), devices (iki sorgu/item), Player announcements (schedule sorgusu/item) idi.

Yerel sorgu sayıları artık liste boyutundan bağımsızdır: customers 4, branches 3, devices 4 (status write dahil), Player announcements 2. HTTP authentication ve istenen total count ayrıca sabit sorgular ekleyebilir. Lookup map'leri customer+ID ile tenant'a bağlıdır.

Listeler mevcut JSON array formatını korur. İsteğe bağlı `limit=1..500`, `offset>=0`; sıralama `id` ile deterministiktir. `X-Total-Count`, `X-Has-More`, `X-Next-Offset` header'ları CORS ile expose edilir. Manager'ın satırları ve toplam sayısı aynı tenant filtresine tabidir. Parametresiz eski çağrılar tam liste döndürür; 500/1000/2000 sessiz kesmeleri kaldırıldı. Çok büyük tenant'larda bu uyumluluk yolu pahalıdır; frontend pagination migration'ı sonraki kontrollü adımdır. Offset, değişen veri üzerinde snapshot pagination garantisi sağlamaz.

Additive non-unique indexler: tenant+id listeleri, manager lookup, device playlist/status, schedule type/ref/active, dosya owner/path, GC state/due/path ve canlı object path. Eşdeğer legacy index yeniden kullanılır. İsim/options çakışması halinde unique index değiştirilmez ve generic operator uyarısı verilir. Mevcut Device Key, ID, email ve partial unique branch/device indexleri korunur; yeni unique şart getirilmez.

Capacity sanity: 100 sentetik customer, 1000 branch ve 1000 device, 2500 track, 3000 schedule. Ayrıca 600 Player announcement ve tek announcement için 55 schedule ile eski cap'lerin kaldırılması doğrulandı. Bu testler production load test değildir.

## 6. C03 — Storage lifecycle ve usage

Upload öncesinde DB'de object candidate oluşturulur. PUT veya file insert başarısız olsa da requested path izlenebilir kalır. Varsayılan grace period **24 saat**; testlerde sentetik saat/grace kontrol edilebilir. Legacy retired file ilk keşifte yeni grace alır; yaşına bakılarak hemen silinmez.

GC sırası: bounded candidate discovery → due selection → referans kontrolü → customer transaction/lock altında yeniden kontrol ve `deleting` claim → transaction dışında DELETE → `deleted`. Canlı track, announcement veya aktif file kaydı nesneyi korur. Playlist ses dosyasını track üzerinden kullanır; olmayan doğrudan playlist-object ilişkisi uydurulmadı. Claim sonrası aynı path'i yeni track/file/announcement'a bağlama reddedilir. Timeout ve 404/repeated delete idempotent biçimde ele alınır; başarısız claim tekrar denenebilir. Korunan nesneler sonraki batch'leri aç bırakmaz.

**Fiziksel GC otomatik çalışmaz.** `run_storage_gc()` varsayılan dry-run'dır. `execute=True` ayrıca provider DELETE sözleşmesinin doğrulandığını açıkça gerektirir; transaction desteği de zorunludur. Public destructive endpoint ve startup delete worker yoktur. Provider'ın gerçek DELETE API davranışı bu çalışma içinde denenmedi veya varsayılıp etkinleştirilmedi.

`GET /api/storage/usage?customer_id=...`: Manager kendi tenant'ını, XRAS açık seçtiği tenant'ı görür. Aynı path duplicate sayılmaz. Aktif bytes/object, retired kayıt bytes ve bilinmeyen size bilgisi döner; provider billing ölçümü değildir. `quota_bytes=null`; keyfi GB sınırı veya ücret uygulanmaz.

Konservatif olarak aktif ama owner attachment'ı belirsiz file kayıtları korunur. Eski, DB'de hiçbir metadata izi olmayan storage object'leri için provider inventory/audit gerekir. C03 bu nedenle production lifecycle açısından tamamen kapanmış sayılmaz.

## 7. Bu pakette değiştirilen mevcut dosyalar

- `backend/server.py`
- `backend/tests/audit_support.py`
- `backend/tests/test_announcement_audio_replacement.py`
- `backend/tests/test_audio_authorization.py`
- `backend/tests/test_patch_updates.py`
- `backend/tests/test_player_active_scope.py`
- `backend/tests/test_player_audio_hardening.py`
- `backend/tests/test_role_tenant.py`
- `backend/tests/test_track_upload_diagnostics.py`

Test uyarlamaları streamed body tüketimini, session parametresini, cursor pagination'ı ve HTTP response cleanup'ını destekler. Eski authorization/PATCH/replacement assertion'ları korunur. Unit session rollback simulation, gerçek Mongo olarak raporlanmaz.

## 8. Yeni dosyalar

- `backend/relationships.py`
- `backend/storage_lifecycle.py`
- `backend/scripts/check_package3.py`
- `backend/tests/test_package3_relationships.py`
- `backend/tests/test_package3_storage_performance.py`
- `backend/tests/test_package3_mongo.py`
- `PRODUCTION-PACKAGE3.md`

## 9. Test tablosu

| Kontrol | PASS | FAIL | SKIP / sınır |
|---|---:|---:|---|
| Backend toplam | 144 | 0 | 43 gerçek Mongo testi |
| Önceki backend regression | 103 | 0 | 22 gerçek Mongo testi |
| Paket 3 policy/controlled race | 16 | 0 | Unit session simulation |
| Paket 3 fake/local storage + lifecycle + streaming | 13 | 0 | Gerçek provider doğrulanmadı |
| Paket 3 event-loop | 5 | 0 | Deterministic worker gate |
| Paket 3 capacity sanity | 5 | 0 | Production load değildir |
| Paket 3 index compatibility | 2 | 0 | Gerçek query planner doğrulanmadı |
| Paket 3 real Mongo | 0 | 0 | 21 SKIP; yerel replica set yok |
| Player full suite / native Windows 11 | 78 | 0 | Windows 10 fiziksel runtime yok |
| Frontend browser | 24 | 0 | Önceki geçici production build, mocked API |
| Frontend CSP/blob audio | 1 | 0 | Local browser |
| Frontend calendar/config | 16 + 12 assertion | 0 | Node regression |
| Yeni frontend production build | — | — | SKIP; frontend değişmedi |
| git diff --check | PASS | 0 | CRLF uyarıları whitespace hata değildir |

Sandbox Player denemesi 1 failure ve 10 native API error verdi: Tcl, MCI ve DPAPI erişimi. Aynı full suite normal Windows erişimiyle yeniden çalıştırıldı ve 78/78 geçti; bu sandbox hataları gizlenmedi.

## 10. Backend toplam sonucu

187 / 144 PASS / 0 FAIL / 43 SKIP. Güvenli tekrar komutu:

```powershell
& .\backend\.venv\Scripts\python.exe -B -u backend/scripts/check_package3.py
```

Runner dotenv'i devre dışı bırakır, inherited environment'ı sentetik test ayarlarıyla değiştirir. Production Mongo/storage testi çalıştırmaz.

## 11. Real Mongo sonucu

**SKIP.** Yeni 20 race testi (10 senaryo × iki sıra) ve bir gerçek rollback testi oluşturuldu. Önceki 22 Mongo testinin SKIP sonucu korunur. Yerel replica set runtime/test URI bulunmadığından gerçek transaction garantisi doğrulanmadı.

Yalnız kullanıcıya ait izole loopback replica set için opt-in:

```powershell
& .\backend\.venv\Scripts\python.exe -B -u backend/scripts/check_package3.py --local-mongo 'mongodb://127.0.0.1:27017/?replicaSet=xras-test'
```

Bu komut burada çalıştırılmadı. Runner remote/authenticated URI'yi reddeder; suite yalnız invocation'a ait UUID database'leri oluşturur ve düşürür.

## 12. Storage sonucu

Fake ve gerçek loopback HTTP GET/PUT/DELETE, timeout, redirect reddi, 404, repeated delete, grace, reference protection, candidate retention ve retry testleri PASS. Gerçek bucket/object kullanılmadı. Production provider silme sözleşmesi doğrulanmadı.

## 13. Event-loop sonucu

5/5 PASS. Worker threading gate ile bilerek bekletildi; async timer ve heartbeat worker serbest bırakılmadan tamamlandı. PUT, GET headers, bcrypt hash/verify, audio parse kapsandı. Makine hızına dayalı performans iddiası yapılmadı.

## 14. Capacity sanity sonucu

5/5 PASS. Cap üstü tam liste, 500'lük sayfalarda tam coverage, tenant total count izolasyonu, HTTP validation/CORS ve sabit sorgu sayısı doğrulandı. Gerçek Mongo latency veya production yük kapasitesi ölçülmedi.

## 15. Frontend sonucu

Bu pakette frontend source/lockfile/build değiştirilmedi. Paket 2'nin mevcut geçici build'i üzerinde 24 browser senaryosu ve CSP/blob audio PASS. Calendar 16, config 12 assertion PASS. Yeni build/deploy yapılmadı. Browser testleri gerçek production backend entegrasyonu değildir.

## 16. Player Windows 10/11 sonucu

Windows 11 x64 build 26200, Python 3.12.10: full suite 78 PASS. Windows 10 native certification için ayrı makine testi gerekiyor; PASS sayılmadı. Player kodu bu pakette değişmedi. **Windows 7 SP1 destek hedefi korunmaktadır; gerçek Win7 cihaz testi henüz yapılmadı.** Paket 3'te yeni Win7 kodu/workaround/runtime/test eklenmedi; legacy dosyalar silinmedi.

## 17. Paket 1 regression

Password policy/72 UTF-8 byte sınırı, token-version iptali, admin seed preservation, role/tenant allowlist, volume, schedule validation ve announcement replacement testleri PASS. Frontend customer seçim/type-ref/PATCH/Settings/login davranışları browser testleriyle korundu. Player HTTPS/NoRedirect/DPAPI davranışları full suite ile korundu.

## 18. Paket 2 regression

25 MiB file / 26 MiB request, precheck/stream counting, upload timeout/field limitleri; production config/CORS/startup DB kontrolü; liveness/readiness; storage redirect reddi testleri PASS. Npm graph ve build dosyaları değiştirilmedi. CSP ve blob audio tekrar PASS. Readiness'in DB ping'i transaction kapasitesinin kanıtı değildir; deployment öncesi replica-set doğrulaması ayrıca gereklidir.

## 19. git diff --check

PASS. Başlangıçtan gelen tüm working-tree değişiklikleri dahil kontrol edildi. LF/CRLF uyarıları dışında whitespace hata yok.

## 20. Bilinen kalan riskler

- Gerçek Mongo yarış/rollback doğrulaması SKIP; A10'un production kabulü bunun tamamlanmasını gerektirir.
- Standalone'da ilişkisel delete/reassignment 503. Replica-set doğrulaması yapılmadan bu davranışın deployment etkisi kabul edilmemelidir.
- Customer lock yoğun tenant yazılarında contention yaratabilir; transaction boyutu/time limitleri gerçek Mongo'da ölçülmeli.
- Provider DELETE sözleşmesi ve GC scheduler/operasyon sahipliği doğrulanmadı; fiziksel GC kapalı.
- Ambiguous aktif file metadata konservatif korunur; DB metadata'sı olmayan legacy orphan'lar inventory gerektirir.
- Legacy parametresiz liste yolu tam sonucu RAM'e alır. UI paging migration ve gerçek query planner/load analizi sonraki işlerdir.
- Offset pagination eşzamanlı insert/delete altında snapshot değildir.
- Streaming başladıktan sonraki upstream read hatası HTTP status değiştiremez; Player retry/manual gerçek medya testi gerekir.
- Threadpool starvation ve best-effort download total budget gerçek eşzamanlı yükte ölçülmedi.
- Paket 2'de belirtilen kalan dependency advisory ve release artifact meseleleri bu paketle çözülmüş sayılmaz.

## 21. Production öncesinde ayrıca gerekenler

1. İzole local replica-set suite'ini çalıştırıp gerçek race/rollback sonuçlarını alın. Production DB'yi test verisi için kullanmayın.
2. Production Mongo'nun transaction/session kapasitesini read-only operasyonel doğrulamayla kontrol edin; standalone'a ilişkisel yazı deployment'ı yapmayın.
3. Query index preflight ve planner/latency ölçümü yapın; çakışma uyarılarını değerlendirin. Mevcut unique/partial indexleri düşürmeyin.
4. Provider DELETE endpoint, auth, 404 ve retry sözleşmesini ayrı test bucket'ında doğrulayın. Sonra GC execute/scheduler kararını açıkça verin; önce dry-run adaylarını inceleyin.
5. Aktif/legacy object envanterini DB metadata'sıyla karşılaştırın. Belirsiz object'leri otomatik silmeyin.
6. Windows 10 ve Windows 11 üzerinde gerçek Player + streaming endpoint smoke testi yapın; inactive customer/branch/device ve merkezi taşıma politikasını doğrulayın.
7. Gerçek tenant boyutları için paging/transaction contention/threadpool yük testini ayrıca yapın. Yetkili production origin ile release artifact üretin; eski `frontend/build`'i yanlışlıkla deploy etmeyin.

Production'a çıkışı gerçekten engelleyenler: transaction-capable Mongo'nun doğrulanması ve izole gerçek race/rollback kabul testlerinin tamamlanması. Provider DELETE kararı, GC'nin fiziksel silme özelliğini açmak için blocker'dır; kapalı dry-run altyapısının deployment'ı için zorunlu değildir. Diğer release blocker'lar için Paket 2 raporunun açık maddeleri geçerlidir.

## 22. Kalan Astra/Codex maddeleri

- A02 kod/regression bakımından kapandı; production taşıma/Player smoke gerekir.
- A10 kod ve kontrollü unit race bakımından tamamlandı; gerçek Mongo kabulü açık.
- C01 ve C02 regression bakımından tamamlandı; gerçek yük/planner ölçümü açık.
- C03 kısmen tamamlandı; provider DELETE, scheduler, legacy inventory ve varsa ürün quota kararı açık.
- D01 announcement execution, D03 EXE/installer, D04 playback telemetry, D05 playlist revision/hash bu paketin dışında kaldı.
- D02 Windows 7 SP1 destek hedefidir; gerçek cihaz/runtime kabul testi açık kalmaktadır.
- AI voice/credit/offline/shuffle/resume/Range206/updater/UI redesign yapılmadı.
- Önceki güvenlik düzeltmeleri yeniden eski bulgu olarak sayılmadı; bu rapor tüm 27 bulgunun yeni baştan denetimi değildir, Paket 3 kapsamının sonucudur.

## 23. Git durumu

Başlangıç working tree zaten dirty idi; Package 1/2 frontend, backend, deployment ve Player çalışmalarının hiçbirisi reset/restore/clean/checkout ile geri alınmadı. Aşağıdaki durum bu çalışmalarla Paket 3'ü birlikte içerir. `git diff` toplamları yalnız Paket 3 büyüklüğü olarak yorumlanmamalıdır.

```text
 M backend/requirements-test.txt
 M backend/requirements.txt
 M backend/server.py
 M backend/tests/audit_support.py
 M backend/tests/backend_test.py
 M backend/tests/test_announcement_audio_replacement.py
 M backend/tests/test_audio_authorization.py
 M backend/tests/test_mongo_audit_integration.py
 M backend/tests/test_patch_updates.py
 M backend/tests/test_player_active_scope.py
 M backend/tests/test_player_audio_hardening.py
 M backend/tests/test_role_tenant.py
 M backend/tests/test_track_upload_diagnostics.py
 M frontend/craco.config.js
 M frontend/package-lock.json
 M frontend/package.json
 M frontend/public/index.html
 M frontend/src/components/FormDialog.jsx
 M frontend/src/lib/api.js
 M frontend/src/pages/Announcements.jsx
 M frontend/src/pages/Devices.jsx
 M frontend/src/pages/Login.jsx
 M frontend/src/pages/Music.jsx
 M frontend/src/pages/Scheduling.jsx
 M frontend/src/pages/Settings.jsx
 D frontend/yarn.lock
 M render.yaml
 M windows-player/README.md
 M windows-player/player.py
 M windows-player/start.cmd
 M windows-player/tests/test_player.py
?? PRODUCTION-PACKAGE2.md
?? PRODUCTION-PACKAGE3.md
?? "Player connection and heartbeat\357\200\242"
?? XRAS-ASTRA-KONTROL.txt
?? backend/production.py
?? backend/relationships.py
?? backend/scripts/
?? backend/server_before_role_fix.py
?? backend/storage_lifecycle.py
?? backend/tests/test_package1_regressions.py
?? backend/tests/test_package2_regressions.py
?? backend/tests/test_package3_mongo.py
?? backend/tests/test_package3_relationships.py
?? backend/tests/test_package3_storage_performance.py
?? frontend/.node-version
?? frontend/.npmrc
?? frontend/scripts/build-production.cjs
?? frontend/scripts/check-device-create.py
?? frontend/scripts/check-login-runtime.py
?? frontend/scripts/check-package1-browser.py
?? frontend/scripts/check-package1-calendar.cjs
?? frontend/scripts/check-package2-artifact.cjs
?? frontend/scripts/check-package2-clean.py
?? frontend/scripts/check-package2-config.cjs
?? frontend/scripts/check-package2-csp.py
?? frontend/scripts/check-playlist-create.py
?? frontend/scripts/package1-preview.cjs
?? frontend/src/lib/scheduling.js
?? test-muzik.wav
?? windows-player/AGENTS.md
?? windows-player/WINDOWS-COMPATIBILITY.md
?? windows-player/check_https.py
?? windows-player/compatibility.py
?? windows-player/desktop.py
?? windows-player/errors.py
?? windows-player/launch.vbs
?? windows-player/playback.py
?? windows-player/requirements.txt
?? windows-player/tests/test_compatibility.py
?? windows-player/tests/test_desktop.py
?? windows-player/tests/test_manual_stop.py
?? windows-player/tests/test_playback.py
?? windows-player/tests/test_transport_policy.py
?? windows-player/tests/test_ui.py
?? windows-player/ui.py
```

## Son koruma teyidi

- `.env` ve `*.env` açılmadı/değiştirilmedi. Test imports sırasında dotenv devre dışı bırakıldı.
- Gerçek secret/credential/Device Key/JWT/storage key kullanılmadı, yazdırılmadı veya rapora konmadı; sentetik test değerleri kullanıldı.
- Production Mongo/storage/customer verisi değiştirilmedi; gerçek provider DELETE denenmedi.
- `XRAS-ASTRA-KONTROL.txt` ve `backend/server_before_role_fix.py` değiştirilmedi; başlangıç SHA256 değerleriyle eşleşti.
- `memory/test_credentials.md` açılmadı/değiştirilmedi.
- Başlangıç dirty çalışmalar, Paket 1 ve Paket 2 korundu.
- Frontend build yanlışlıkla deploy edilmedi.
- Commit, push ve deployment yapılmadı.
