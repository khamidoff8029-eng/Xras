# XRAS Windows 7 uyumluluk yeniden kontrolü — 7 Ekim 2026

## 1. Genel sonuç

Windows 7 SP1, Windows 10 ve Windows 11 destek hedefleri korunmaktadır. **Windows 7 static/compatibility kontrolleri geçti; gerçek Windows 7 SP1 cihaz testi hâlâ gerekli.** Win7 production certification verilmedi.

## 2. Paket 3 Win7 desteğini bozmuş mu?

Player kodu açısından hayır. Paket 3 backend/test/storage çalışmalarını yaptı; Player'a dokunmadı. Yanlış destek kapsamı yalnız Paket 3 raporundaydı ve bu kontrolde düzeltildi. Backend streaming değişikliği Player'ın mevcut 64 KiB download döngüsüyle protokol açısından uyumludur; gerçek Win7 uçtan uca testin yerine geçmez.

## 3. Paket 3'te değişen Player dosyaları

**Hiçbiri.** Git'te dirty görünen Player dosyaları Paket 3 başlangıcında da dirty idi. Bunlar önceki çalışmalardır; mevcut dirty durumu Paket 3'ün değişikliği olarak sayılmadı.

## 4. Mevcut Win7 uyumluluğu

`player.py`, `playback.py`, `desktop.py`, `ui.py`, `compatibility.py`, `check_https.py`, launcher'lar, requirements, README, compatibility raporu ve testler incelendi. Python 3.8 syntax hedefi, Win7 runtime seçimi, stdlib tabanı, Win32 W API'leri ve x86/x64 tray ayrımı korunuyor. Tkinter dark UI, Emergency Announcement placeholder ve ana ekranda Play/Pause bulunmaması full suite ile doğrulandı.

## 5. Python/runtime

Win7 için resmi CPython uyumluluk hattı 3.8'dir; modern Windows kurulumu 3.8'e düşürülmedi. `validate_runtime` Win7'de 3.8 ister; launcher'lar 6.1 için `py/pyw -3.8` seçer. 3.8.10 mevcut historical installer/test referansıdır. Python 3.8 EOL olduğundan güvenli production runtime seçimi hâlâ açıktır. Bu host'ta Python 3.8 runtime ve Win7 makinesi bulunmadı; grammar testi gerçek 3.8 çalıştırması değildir. [Python Windows desteği](https://docs.python.org/3.10/using/windows.html), [Python 3.8 lifecycle](https://peps.python.org/pep-0569/).

## 6. Dependency

Player requirements yalnız açıklama içerir: harici pip runtime dependency yoktur. HTTP için urllib, tray için ctypes/Win32, UI için Tkinter kullanılır; requests/pystray/Pillow pinlemek gerekmiyor. Tcl/Tk, OpenSSL ve launcher seçilen runtime dağıtımının bileşenleridir. Backend/frontend dependency değiştirilmedi. Güvenlik bakımlı Win7 runtime kombinasyonu kanıtsız biçimde seçilmedi.

## 7. HTTPS/TLS

Remote HTTP reddi ve loopback development istisnası korunur. TLS >=1.2, CERT_REQUIRED, hostname kontrolü, strict certificate flag ve NoRedirect hem JSON hem audio akışında mevcuttur. SSLKEYLOGFILE session-secret logging açamaz. `verify=False`, HTTP fallback veya sertifika bypass eklenmedi. TLS, Python/OpenSSL ile kurulur; eski Windows kök sertifikaları, saat, server chain ve runtime crypto sürümü gerçek cihazda doğrulanmalıdır. Gerçek XRAS HTTPS domain'i/provisioned key kullanılmadı; production TLS testi yapılmadı.

## 8. DPAPI

Current-user CryptProtectData/CryptUnprotectData, UI-forbidden flag ve LocalFree cleanup korunur. Plaintext fallback yoktur. Native save/load tests Windows 11'de geçti. API'nin Win7 öncesi istemcilerde bulunması Win7 makinesinin testi olarak sayılmaz. [Microsoft DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).

## 9. Audio playback

MCI `mpegvideo`, aynı worker thread'inde native komutlar, sequential playback/loop, volume, manual stop ve temp cleanup korunur. Windows 11 gerçek MP3/WAV native testleri geçti. Win7 codec/driver ve N/KN media component koşulları test edilmedi; M4A/OGG/AAC codec bağımlılığı devam eder. [Microsoft MCI](https://learn.microsoft.com/en-us/previous-versions/dd757161(v=vs.85)).

## 10. Tray/autostart/single instance

Shell_NotifyIconW, Explorer TaskbarCreated repair, x86 SetWindowLongW / x64 SetWindowLongPtrW; per-user HKCU Run; session-local mutex/event tasarımı korunur. Suite içinde fake registry/tray lifecycle ve native mutex testleri geçti. Gerçek Explorer tray tıklamaları, logon autostart ve Win7 x86/x64 kabulü ayrıca gerekir. [Microsoft tray yapısı](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/ns-shellapi-notifyicondataw).

## 11. Yapılan düzeltmeler

Gerekli Player kod/dependency/launcher düzeltmesi bulunmadı; bu dosyalar değiştirilmedi. Yalnız Paket 3 raporundaki yanlış Windows 7 destek kapsamı ifadeleri düzeltildi. Bu yeniden kontrol raporu eklendi.

## 12. Değiştirilen dosyalar

- `PRODUCTION-PACKAGE3.md`: destek kapsamı düzeltmesi; backend/test sonuçları korunur.
- `WINDOWS7-RECHECK.md`: yeni rapor.

## 13. Testler

| Kontrol | PASS | FAIL | SKIP / sınır |
|---|---:|---:|---|
| Full Player suite / Windows 11 Python 3.12.10 | 78 | 0 | Native MCI, DPAPI, Tk ve mutex dahil |
| Ayrı compatibility suite | 8 | 0 | Full suite'in alt kümesidir; 78'e ek toplam sayılmaz |
| Python 3.8 grammar | PASS | 0 | Mevcut compatibility testinde tüm runtime .py dosyaları |
| Gerçek Python 3.8 runtime | — | — | SKIP; runtime yok |
| Gerçek Windows 7 SP1 | — | — | SKIP; cihaz yok |
| Windows 10 native | — | — | SKIP; ayrı cihaz yok |
| Gerçek XRAS TLS/API | — | — | SKIP; gerçek credential/domain kullanılmadı |
| git diff --check | PASS | 0 | Documentation düzeltmesi dahil |

Full suite normal Windows erişimiyle çalıştırıldı; sandbox kaynaklı native API kısıtlarına test sonucu yüklenmedi. Bu görevde backend/frontend kodu değişmediği için Paket 3 backend suite'i tekrar çalıştırılmadı; önceki 144 PASS / 43 SKIP sonucu yeni Win7 kanıtı olarak kullanılmadı.

## 14. Windows 10/11 regression

Windows 11 build 26200 x64, Python 3.12.10: 78/78 PASS. Modern runtime seçimi, HTTPS, Device Key, config/heartbeat/playlist/download, sequential loop, volume, manual stop, cleanup, settings, UI ve native bileşenler korundu. Windows 10 fiziksel runtime doğrulaması ayrıca gereklidir.

## 15. Gerçek Win7 SP1 kabul planı — henüz uygulanmadı

1. SP1, x86/x64 ve edition; runtime provenance/signature/security maintenance; Tcl/Tk/OpenSSL/CA inventory. Türkçe kullanıcı/kurulum/TEMP yolları ile konsolsuz launcher açılışı.
2. Doğru sistem saatiyle gerçek final HTTPS hostname/TLS 1.2/chain kontrolü. Kontrollü untrusted, expired ve wrong-host sertifikalarının reddi; redirect ve remote HTTP reddi.
3. İzole test tenant'ında güvenli provision edilmiş test Device Key ile config, immediate/periodic heartbeat, playlist ve authorized audio; yanlış key ve inactive customer/branch/device reddi.
4. MP3/WAV otomatik playback, parça sırası/loop, local/backend volume, manual stop, yeni bağlantı ve stale response kontrolü.
5. X→tray, restore/Exit, Explorer restart; tekrar launch ile single instance; autostart aç/kapat ve gerçek logoff/logon.
6. Uygulama restart/DPAPI reopen; network disconnect/reconnect; download/timeout/playback sırasında clean Exit, worker/temp/mutex cleanup.
7. DPI/dark UI/settings masking, Play/Pause olmaması ve anons placeholder. Sonra aynı kabul planını Windows 10/11'de tekrarlayın.

Gerçek müşteri/production verisi bu planın test verisi değildir. Gelecekteki provision edilmiş test anahtarları loglara veya rapora yazılmamalıdır.

## 16. Bilinen riskler

Static uyumluluk gerçek Win7 runtime/driver/codec/Tk/TLS davranışını ispatlamaz. EOL CPython 3.8.10'u güvenli production kombinasyonu diye önermiyoruz; security maintenance ve CA lifecycle kararı gerekiyor. WSH/launcher yokluğu veya policy kısıtı, x86 pointer davranışı, root store, media codecs, DPI, antivirus/file lock ve uzun read/exit süreleri kabul testinde değerlendirilmelidir. Güvenlik bu riskleri aşmak için zayıflatılmadı.

## 17. git status --short

Mevcut dirty çalışmalar korunmuştur. Aşağıdaki durum önceki Paket 1/2/3 ile bu raporları birlikte içerir.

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
?? WINDOWS7-RECHECK.md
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

## Koruma teyidi

Paket 1, 2 ve 3 geri alınmadı. `.env`/`*.env` açılmadı veya değiştirilmedi. Korunan dosyalar değiştirilmedi. Gerçek secret kullanılmadı/yazdırılmadı; tests sentetik veriler kullandı. Production data değiştirilmedi. Commit/push/deploy yapılmadı. Player, backend ve frontend kaynakları bu kontrolde değiştirilmedi.
