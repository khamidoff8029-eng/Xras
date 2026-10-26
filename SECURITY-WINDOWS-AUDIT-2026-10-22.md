# XRAS güvenlik ve Windows uyumluluk kontrolü — 22 Ekim 2026

## Git ve çalışma alanı

- Son commit: `e8497b2` — Complete XRAS packages 10–12: performance, CORS security and JWT test clock fix.
- Önceki referans `c1e7d62`, mevcut HEAD değil. Paket 13 çalışmaları başlangıçta kaydedilmemiş durumdaydı.
- Başlangıçtaki değişiklikler korundu. Commit, push, deployment, stash, reset veya geçmiş yeniden yazımı yapılmadı. Üretim verisine bağlanılmadı.
- Bu rapor bir commit/release kabul belgesi değildir; çalışma ağacının incelenen halini anlatır.

## Tamamlanan düzeltmeler

- Takip edilen `auth_testing.md` ve `test_reports/iteration_3.json`, `iteration_4.json`, `iteration_5.json` içindeki mevcut yerel yönetici/başlangıç kullanıcı şifreleri maskelendi. Dosyalar silinmedi.
- Üç upload temizleme hata kaydında ham exception/traceback yazımı kaldırıldı. Sabit hata mesajları korunuyor; veritabanı/altyapı istisnalarının içerdiği özel bilgiler bu kayıtlardan sızmıyor. Asıl hata davranışı değişmedi.
- Player doğrudan başlatıldığında Windows 7'nin Service Pack seviyesini de kontrol ediyor; SP1 altını reddediyor. Kurulumun mevcut `MinVersion=6.1sp1` koşuluyla tutarlı hale getirildi. Windows 10/11 kontrolü korunuyor.
- Upload temizleme hatalarında sır saklama ve SP1/otomatik OS algılama için üç regresyon testi eklendi.

## Güvenlik bulguları ve yenileme sırası

`backend/.env` indeks tarafından takip edilmiyor; ignore kuralına giriyor. Bu dosya yolu erişilebilir Git geçmişinde bulunmadı. Ancak dosyanın takip edilmemesi şifrelerin başka dosyalarda sızmasını engellememiş.

Mevcut `.env` içindeki JWT, yönetici parolası, Emergent anahtarı ve iki başlangıç kullanıcı parolasının birebir kopyaları, takip edilen/ignore edilmeyen mevcut dosyalarda ve `git rev-list --objects --all` ile erişilebilen tarihsel blob'larda değerler yazdırılmadan arandı. Temizleme sonrasında mevcut dosyalarda eşleşme yok. Geçmişte yönetici ve iki başlangıç parolası; eski test kodu, rapor ve seed kodunda bulundu. JWT ve Emergent anahtarının mevcut değerleri için bu taramada eşleşme bulunmadı. Bu kontrol eski, farklı değerlerin veya harici kopyaların sızmadığını kanıtlamaz; ignore edilmiş yedek/arşivler bu taramanın dışında.

Kullanıcı onayıyla uygulanacak sıra:

1. Yönetici hesabının veritabanındaki parolasını değiştirin; aynı parolanın yeniden kullanıldığı diğer hesapları değerlendirin. Sadece `ADMIN_PASSWORD` değiştirmek mevcut hesabı güncellemez: seed mevcut hash'i koruyor.
2. Başlangıç kullanıcılarından oluşturulmuş gerçek hesapların parolalarını değiştirin; `SEED_KAHVE_PASSWORD` / `SEED_MAVI_PASSWORD` ortam değerlerini kaldırın veya yenileyin. Aktif seed demo kullanıcı oluşturmuyor; devre dışı eski demo kodu halen kaynakta bulunuyor.
3. Açığa çıkan hesaplardan üretilmiş token'ları geçersiz kılma planıyla JWT anahtarını kontrollü yenileyin. Bu işlem mevcut oturumları etkiler; yapılmadı.
4. Emergent anahtarının repo içi birebir sızıntısı bulunmadı. Ortam/yedek erişiminden şüphe varsa sağlayıcıda yeni anahtar oluşturma, kontrollü geçiş ve eski anahtarı iptal etme sırasını izleyin. Depolama erişimini bozabilecek değişiklik yapılmadı.
5. Git geçmişi ve harici repo kopyalarını ayrı bir temizlik planıyla ele alın. Mevcut dosyalardaki maskeleme geçmişi temizlemez; geçmiş temizliği anahtar yenilemesinin yerine geçmez.

## Windows 7 / 10 / 11

- Runtime standart kütüphane kullanıyor. Python 3.8 kaynak grameri, TLS >=1.2, sertifika/hostname doğrulaması, redirect reddi, cihaz anahtarı, DPAPI, otomatik başlangıç ve oynatma/anons regresyon kontrolleri mevcut testlerde korunuyor. Yeni bağımlılık veya Windows API eklenmedi.
- Legacy ve modern kurulum profilleri ayrı. Mevcut legacy üretim yolu Nuitka Commercial legacy çıktısı, kaynak/payload hash ve hedef mimari kanıtı istiyor. Bu oturumda yeni EXE/installer üretilmedi.
- `prepare_free_legacy.py` ve legacy dependency dosyası EOL Python 3.8.10 için izole test hazırlığıdır; mevcut legacy üretim kapısını veya güvenlik onayını karşılamaz.
- Windows 7 SP1 x86/x64: gerçek cihaz/VM ve Python 3.8 runtime testi yapılmadı. Lisanslı legacy build çıktısı, güvenlik bakımı doğrulanmış Python/OpenSSL/CA ortamı ve cihaz kabulü eksik.
- Windows 10: bu oturumda cihaz testi yapılmadı.
- Windows 11: build 26200, Python 3.12.10 x64 üzerinde tüm kaynak Player testleri geçti. Bu bulgu x86, imzalı kurulum, gerçek hoparlör, mağaza ağı, reboot veya uzun süreli kullanım kabulü değildir.
- Python 3.8 EOL: https://peps.python.org/pep-0569/ ; Inno SP1 koşulu: https://jrsoftware.org/ishelp/topic_setup_minversion.htm

## Testler

| Kontrol | Sonuç |
|---|---|
| Backend `python -m pytest tests -q --tb=short` | **259 başarılı, 112 atlanan, 309 alt test başarılı**; 85 deprecation uyarısı |
| Player `python -m unittest discover -s tests` | **148 başarılı**, Windows 11'de sandbox dışındaki son koşu |
| Frontend `npm.cmd run build` | **Başarılı**, yalnızca derleme için `REACT_APP_BACKEND_URL=https://example.invalid`; dağıtım yapılmadı |
| `git diff --check` | **Başarılı** |
| Bilinen mevcut sırların çalışma ağacı taraması | **Eşleşme yok**, Git geçmişindeki sızıntılar devam ediyor |

İlk denemelerde PATH Python erişimi, PowerShell npm script politikası ve yerel CORS ayarı nedeniyle çalıştırma/toplama hataları oldu; yerel venv, npm.cmd ve izole test ortamıyla giderildi. İlk sandbox Player koşusunda 1 failure / 14 error oluştu (Tcl/Tk, DPAPI, MCI, TTS); Windows API erişimi olan son koşuda tamamı geçti. Testleri başarılı göstermek için atlama veya TLS gevşetmesi eklenmedi.

Backend atlamaları: izole HTTP test sunucusu/hesapları ve gerçek MongoDB entegrasyon altyapısı gerektiren kontroller. Testler canlı URL'ye yönlendirilmedi; `XRAS_TEST_BACKEND_URL` ve `XRAS_TEST_MONGO_URL` boş tutuldu. Backend import ortamında test Mongo adresi, test JWT, test yönetici bilgileri, localhost CORS ve example.invalid depolama kökü kullanıldı. Gerçek servis başlatılmadı.

## Bu görevde değiştirilen dosyalar

- `auth_testing.md`
- `test_reports/iteration_3.json`, `test_reports/iteration_4.json`, `test_reports/iteration_5.json`
- `backend/server.py` — yalnızca üç log çağrısı
- `backend/tests/test_announcement_audio_replacement.py` — bir regresyon testi
- `windows-player/compatibility.py`
- `windows-player/tests/test_compatibility.py` — iki regresyon testi
- `SECURITY-WINDOWS-AUDIT-2026-10-22.md`

Önceden değişmiş dosyaların tam listesi başlangıç `git status` çıktısında doğrulandı; bu dosyalardaki diğer Paket 13 değişiklikleri bu görevin düzeltmesi olarak sunulmuyor. Yerel `.cache/security_*` kontrol betikleri/logları ile frontend build çıktısı Git dışında kaldı.

## Pilot kararı

**Gerçek müşteri pilotuna henüz hazır olarak onaylanamaz.** Açığa çıkmış hesap parolalarının yenilenmesi, oturum iptal planı, gerçek Mongo/izole HTTP entegrasyon kabulü, güvenlik bakımlı legacy runtime ve Windows 7/10 cihaz kabulü gerekiyor. Sonrasında her hedef OS/mimaride imzalı kurulum/güncelleme/kaldırma, reboot/otomatik başlangıç, gerçek API sertifika zinciri, cihaz eşleme, müzik/anons/ses, ağ kesintisi ve 24–48 saat süre testi yapılmalı. Mevcut başarılı testler bu saha kabulünün yerine geçmez.
