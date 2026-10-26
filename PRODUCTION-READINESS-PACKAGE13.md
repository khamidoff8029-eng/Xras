# XRAS Paket 13 — pilot hazırlığı sonucu

22 Ekim 2026. **Müşteri pilotu için koşulsuz hazır değil.** Yerel entegrasyon
engeli kaldırıldı; canlı güvenlik yenilemesi ve hedef cihaz kabulü açık.

## Korunan çalışma

HEAD `e8497b2`; Paket 13 ve önceki güvenlik değişiklikleri commit edilmemişti ve
korundu. Commit/push/deploy/üretim DB işlemi yapılmadı. `.env` değiştirilmedi.
Dosya yolunun takip edilmediği ve ignore edildiği tekrar doğrulandı. Önceki
maskeleme ve log/SP1 düzeltmeleri yeniden uygulanmadı.

## Bu devam çalışmasında tamamlananlar

- `.gitignore` içindeki birleşmiş yedek dosya kuralı düzeltildi; ek log/ortam
  yedeği ve scratch kuralları eklendi. Salt okunur repository/staged güvenlik
  kontrolü ve regresyonları eklendi. 251 dosyalık son kod taramasında bulgu yoktu;
  eklenen bu raporla dosya sayısı değişebilir. Boş staging kontrolü de başarılı.
  Kontrol hook olarak kurulmadı, kapsamlı DLP/secret scanning iddiası yok.
- Atlanan testlerin nedenleri: sentetik HTTP hesabı/fixture yokluğu, replica-set
  URI yokluğu, standalone URI yokluğu ve frontend kabul artifact'i eksikliği.
  Mevcut kurulu MongoDB 8.3.9 binary'siyle ayrı loopback replica set ve standalone
  süreçleri açan güvenli runner tamamlandı. Mevcut Mongo servisi kullanılmadı.
- Eski HTTP testlerine sınıf başına yeni gerçek Mongo DB, rastgele sentetik
  parolalar, yerel API/storage eklendi. Eski testlerin URL token kabulü, şubesiz
  manager aktivasyonu ve geçersiz volume HTTP kodu beklentileri mevcut güvenli
  sözleşmeye uyarlandı; backend güvenlik kuralları gevşetilmedi.
- Runner'ın global logging kapatması ve panel kabul testinin sabit frontend
  origin bağımlılığı düzeltildi. Browser kabulü build metadata'sındaki sentetik
  `.invalid` origin'i kullanıyor; dış bağlantılar engelleniyor.
- Gerçek HTTP+Mongo üzerinden manager/admin parola değişikliğinin eski API/audio
  oturumlarını iptal ettiği, yeni girişin çalıştığı; sentetik JWT rotasyonunun
  eski token'ı reddedip cihaz anahtarı bağlantısını koruduğu test edildi.
- Paket 13 yayın kimliği, gerçek transaction eşzamanlılığı, kayıp commit yanıtı,
  ACK/tenant kapsamı, prepare sahipliği ve retry sınırı için yedi ek gerçek Mongo
  testi çalıştırıldı. Mock sonuçları gerçek DB sonucu gibi sunulmuyor.
- Legacy payload'a EXE yanında tüm DLL/PYD mimari ve minimum PE subsystem
  kontrolü eklendi. Ortam yedekleri, credential JSON, log ve cihaz journal'ının
  payload'a girmesi reddediliyor. Bu kontrol Win7 API import kabulü değildir.
- Win7 x86/x64 allowlist kaynak girdileri hazırlandı. Modern x64 TEST installer
  üretildi ve test kurulumundan geçirildi. İmzasız TEST artifact'i yayınlanmadı.

## Son doğrulama

| Kontrol | Sonuç |
|---|---|
| Tam backend, gerçek replica set + standalone + sentetik HTTP, iki pytest worker | **361 PASS, 0 FAIL, 0 SKIP**, 355 alt test; 244.31 saniye |
| Sonradan eklenen Paket 13 gerçek Mongo testleri, ayrı hedefli koşu | **7 PASS**, 12.13 saniye |
| Player tam unittest, Windows 11 build 26200 / Python 3.12.10 x64 | **149 PASS**, 17.562 saniye |
| Frontend `npm.cmd run build` | **PASS**, `https://example.invalid` ile; deployment yok |
| Paket 13 browser sağlık/kesinti/toparlanma, polling, audit/ACK | **PASS**, xras ve manager |
| 1.001 cihaz browser polling/batch/tam yenileme | **PASS**, xras ve manager; production yük kanıtı değil |
| Yayın kimliği: Node ve browser timeout/reload/bilinçli yeni yayın | **PASS**, otomatik tekrar gönderim yok |
| Modern TEST installer kurma/onarım/yeniden açma/kaldırma | **PASS**, TEST registry/dosyaları temizlendi |
| Bilinen yerel sır/private-file kontrolü ve whitespace | **PASS** |

Tam koşu yedi yeni testi içeren dosya eklenmeden önce toplandı; bu yedi test ayrıca
çalıştırıldı. Son başarılı sonuçlar iki koşu olarak veriliyor. Önceki 259/112
özetinin yerine, mevcut collector ve izole runner sonuçları kullanılmalı.
FastAPI lifecycle ve test bağımlılıklarından deprecation uyarıları var; bunlar
başarısız test değil. Gerçek 130 saniyelik offline/heartbeat döngüsü çalıştırıldı.

İlk denemede log kapatma ve sabit browser origin nedeniyle 2 altyapı hatası,
HTTP fixture açılınca 5 eski sözleşme/fixture hatası görüldü. Düzeltilip yeniden
çalıştırıldılar. Son koşularda kalan başarısız veya atlanan test yok.

Kanıtlar yalnızca ignore edilmiş `.cache/pilot-*.txt` dosyalarında. Tüm runner
Mongo süreçleri kapatıldı; replica set ve standalone için kalan test DB sayısı
**0** olarak doğrulandı. Üretim kimlik bilgileri runner ortamına aktarılmadı.

## Engeller ve kullanıcı onayı

**Onay gerekli:** Tarihsel olarak açığa çıkmış yönetici ve iki başlangıç manager
parolası, oturum iptali/JWT yenilemesi; olay kapsamına göre Emergent ve Device Key
yenilemesi. Gerçek hesapların halen varlığı/rolü canlıda kontrol edilmedi.
Kod/geçmiş eşleşmeleri, etki alanı, bakım sırası ve doğrulama adımları
[güvenlik ve pilot planında](SECURITY-PILOT-RUNBOOK.md). Gizli değer yoktur.

**Dış engel:** Gerçek Windows 7 SP1 ve Windows 10 cihaz/VM kabulü, lisanslı legacy
build ortamı/çıktısı ve güvenlik bakımı doğrulanmış legacy Python/OpenSSL/CA
dağıtımı mevcut değil. Python 3.8 EOL; commercial builder tek başına güvenlik
bakımını garanti etmez. [Python yaşam döngüsü](https://peps.python.org/pep-0569/),
[Nuitka koşulları](https://nuitka.net/doc/commercial/legacy-windows-support.html).

**Saha kabulü gerekli:** Gerçek hostname sertifika zinciri ve cloud storage,
production Mongo sürümü/topolojisi/indeks explain/kapasitesi, imzalı release ve
güncelleme, gerçek hoparlör/Türkçe TTS, reboot ve 24–48 saat çalışma. Windows 11
kaynak/TEST installer başarısı Windows 7/10 veya x86 kabulü değildir.

## Artifact ve geçici dosyalar

- `dist/player/modern-x64/0.13.0/pilot-20261022-modern/`: yeni **imzasız TEST**
  installer, payload ve manifest. Müşteriye gönderilecek production paket değil.
- `.cache/player-legacy-input/0.13.0/x86-pilot-20261022-x86/` ve
  `x64-pilot-20261022-x64/`: vendor'a özel kaynak girdileri; installer değil.
- `.cache/pilot-*.txt`: bu devam çalışmasının build/test logları. Önceki
  `.cache/security_scan.py`, `redact_reports.py`, `security-*.txt` denetim
  yardımcıları/çıktıları da geçicidir. Tekrarlı başarısız koşu logları kabul
  sonrasında kaldırılabilir; bu görevde kullanıcı verisi veya eski cache silinmedi.
- `frontend/build/`: sentetik origin içeren doğrulama artifact'i; canlıya
  dağıtılmamalı. Yeni TEST kurulumunun geçici registry/dosyaları runner ile temizlendi.
- Üstteki cache/dist/build yolları Git ignore kapsamındadır; ortak kontrol
  betikleri ve test kaynakları bilerek takip edilebilir dosyalardır.

## Pilot kararı

Yerel yazılım/entegrasyon hazırlığı ilerletildi. Müşteri pilotu; güvenlik
yenilemesine onay ve uygulama, gerçek Win7/10/11 kabulü, güvenlik bakım onayı,
imzalı paket ve saha kontrol listesinin tamamlanması sonrasında değerlendirilmeli.
Commit/push/deployment/pilot başlatma için ayrıca kullanıcı onayı gerekir.

## Mevcut tüm kaydedilmemiş değişiklikler

Alttaki Git listesi önceki Paket 13 ve güvenlik değişikliklerini de kapsar.
Bu devam çalışmasının ana kod değişiklikleri `.gitignore`, repository kontrolü,
backend test runner/HTTP fixture ve testleri, legacy dağıtım kontrolü ve bu iki
hazırlık belgesidir. Diğer mevcut uygulama değişiklikleri korunmuştur.

```text
 M .gitignore
 M auth_testing.md
 M backend/player_controls.py
 M backend/scripts/check_package3.py
 M backend/scripts/check_package6.py
 M backend/server.py
 M backend/tests/backend_test.py
 M backend/tests/test_announcement_audio_replacement.py
 M backend/tests/test_package7_controls.py
 M backend/tests/test_package9_network.py
 M backend/tests/test_patch_updates.py
 M backend/tests/test_role_tenant.py
 M frontend/src/pages/Announcements.jsx
 M frontend/src/pages/Dashboard.jsx
 M frontend/src/pages/Devices.jsx
 M test_reports/iteration_3.json
 M test_reports/iteration_4.json
 M test_reports/iteration_5.json
 M windows-player/WINDOWS-COMPATIBILITY.md
 M windows-player/announcements.py
 M windows-player/bootstrap.py
 M windows-player/compatibility.py
 M windows-player/packaging/README.md
 M windows-player/packaging/XRASPlayer.iss
 M windows-player/packaging/build.py
 M windows-player/packaging/requirements-legacy.txt
 M windows-player/release.py
 M windows-player/tests/test_compatibility.py
 M windows-player/tests/test_package8_installation.py
?? PRODUCTION-PACKAGE13.md
?? PRODUCTION-READINESS-PACKAGE13.md
?? SECURITY-PILOT-RUNBOOK.md
?? SECURITY-WINDOWS-AUDIT-2026-10-22.md
?? backend/operations.py
?? backend/scripts/check_repository_safety.py
?? backend/tests/http_contract_support.py
?? backend/tests/test_package13_mongo.py
?? backend/tests/test_package13_operations.py
?? backend/tests/test_repository_safety.py
?? frontend/scripts/check-package13-broadcast.cjs
?? frontend/scripts/check-package13-broadcast.py
?? frontend/scripts/check-package13-browser.py
?? frontend/scripts/check-package13-fleet.py
?? frontend/src/components/OperationsPanel.jsx
?? frontend/src/hooks/useDevicePolling.js
?? frontend/src/hooks/usePolling.js
?? frontend/src/lib/broadcastRequests.js
?? windows-player/packaging/catalog.py
?? windows-player/packaging/distribution.py
?? windows-player/packaging/prepare_free_legacy.py
?? windows-player/tests/test_distribution.py
?? windows-player/tests/test_package13_delivery.py
```
