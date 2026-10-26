# XRAS Windows Player kurulum düzeltme raporu

**Sonraki araştırma:** Ücretsiz PyInstaller yöntemiyle ayrı x64/x86 deneysel
legacy TEST dosyaları üretildi. Önceki ticari erişim engeli bu TEST için zorunlu
değildir. Güncel dosyalar ve gerçek Win7 deneme adımları:
[ücretsiz legacy raporu](FREE-LEGACY-WIN7-TEST.md). Aşağıdaki kayıt önceki çalışmadır.

Tarih: 23 Ekim 2026. Kaynak: önceki UNIVERSAL-INSTALLATION-REPORT.md.
Sonuç: Windows 11 üzerinde x64 ve x86 Player testleri ve modern TEST kurulum
kabulü başarılı. Windows 7/8/8.1 ve Windows 10 üzerinde gerçek kabul yapılmadı.
Evrensel hedefin tamamlandığı veya üretime hazır olduğu iddia edilmiyor.

## 1. Önceki 15 sorunun nedenleri

Önceki çalıştırma Windows sandbox içinde yapılmıştı. Aynı interpreter ve aynı
uygulama/test kaynakları normal Windows kullanıcı erişimiyle, herhangi bir test
silinmeden veya beklenti gevşetilmeden 153/153 geçti. Bu karşılaştırma sorunların
uygulama regresyonu yerine erişim/çalıştırma ortamından kaynaklandığını gösteriyor.
Sandbox'ın her bir reddini hangi iç kuralın ürettiği ayrıca izlenmedi.

| Grup | Sayı | Önceki bulgu ve doğrulanmış neden |
|---|---:|---|
| Tcl/Tk GUI | 7 error | `init.tcl` bulunamıyor mesajı yanıltıcıydı: dosya gerçek Python kurulumunda mevcut (25.722 byte), normal kullanıcı ortamında Tcl/Tk 8.6.15 açılıyor. Sandbox içindeki arama/erişim başarısızlığı. Eksik dosya indirmek veya uyumsuz Tcl kopyalamak gerekmedi. |
| MCI | 4 error + 1 failure | Kod 277, media device başlatma/açma başarısızlığı. Aynı sentetik WAV/MP3, dosya yolları ve winmm kodu normal ortamda geçti; eksik codec veya Player yol hatası yeniden üretilemedi. Worker/UI thread kapatma, iki eşzamanlı engine, pause/volume/continue kontrolleri de geçti. |
| DPAPI | 2 error | CryptProtectData kod 2, kısıtlı kullanıcı/profil erişimi. Normal kullanıcıda cihaz ayarı ve ACK journal şifreleme/çözme testi geçti. Şifrelemeyi kaldırma veya plaintext fallback ekleme gerekmedi. |
| System.Speech | 1 error | Kısıtlı ortamda PowerShell/System.Speech alt süreci başarısız. Aynı İngilizce sentetik TTS testi normal ortamda geçti. Eksik Türkçe ses bulunduğu iddia edilmiyor. |

15 sorunun test kimlikleri:

| # | Test | Grup |
|---|---|---|
| 1 | test_manual_stop.WindowsStopTests.test_auto_connect_manual_stop_new_key_and_stale_events | Tcl/Tk |
| 2 | test_package8_installation.PackagingTests.test_first_launch_pairing_visible_masked_and_not_connected | Tcl/Tk |
| 3 | test_player.WindowsTests.test_window_starts_and_closes_without_network | Tcl/Tk |
| 4 | test_ui.NativeLayoutTests.test_announcement_window_limits_text_and_requires_real_quota | Tcl/Tk |
| 5 | test_ui.NativeLayoutTests.test_poll_metadata_and_stop_reset_controls_preserving_401 | Tcl/Tk |
| 6 | test_ui.NativeLayoutTests.test_settings_hidden_key_masked_and_not_on_main_screen | Tcl/Tk |
| 7 | test_ui.NativeLayoutTests.test_track_details_volume_and_missing_branch_are_honest | Tcl/Tk |
| 8 | test_manual_stop.WindowsStopTests.test_audio_created_on_worker_is_closed_from_ui_thread | MCI (failure) |
| 9 | test_package6_announcements.NativeDualAudioTests.test_two_native_muted_engines_and_music_survives_announcement_close | MCI |
| 10 | test_playback.NativeAudioTests.test_real_windows_wav_and_mp3_play_and_stop (.wav) | MCI |
| 11 | test_playback.NativeAudioTests.test_real_windows_wav_and_mp3_play_and_stop (.mp3) | MCI |
| 12 | test_ui.NativeControlTests.test_real_muted_wav_pause_volume_continue_and_cleanup | MCI |
| 13 | test_player.WindowsTests.test_dpapi_save_load_no_plaintext_key | DPAPI |
| 14 | test_package7_emergency.EmergencyTests.test_native_dpapi_journal_roundtrip | DPAPI |
| 15 | test_package7_emergency.EmergencyTests.test_native_english_speech_wav | System.Speech |

Kurulumun ayrı hatası da günlükle belirlendi: `SHGetFolderPath` 0x80070002,
`Failed to expand shell folder constant "localappdata"`. Bu sandbox kullanıcı
ortamı sorunuydu. DefaultDirName veya Windows klasörlerini sabit bir yola zorlayan
uygulama değişikliği yapılmadı; normal kullanıcı erişiminde kurulum geçti.

## 2. Uygulanan düzeltmeler

- `packaging/build.py`: Gerçek Tk penceresini başlatan izole interpreter ön
  kontrolü eklendi. Tk/Tcl çalışmazsa paketleme başlamadan durur; import başarısı
  yeterli sayılmaz. Tcl/Tk/OpenSSL envanteri manifestte saklanır. PyInstaller
  bundle'ında `_tkinter`, `_ssl`, Tcl/Tk script kitaplıkları doğrulanır.
- Yeni modern x86 Python 3.14.9 dağıtımında Tcl/Tk 9.0.4 scriptleri DLL içindeki
  zipfs arşivlerindedir. Bunları eksik `init.tcl` saymak yanlış olduğundan, gerçek
  başlatılan runtime zipfs bilgisi ve iki kaynak DLL'in SHA-256'sı alınır;
  frozen paket aynı DLL'leri taşımak zorundadır. Eksik veya farklı DLL reddedilir.
  Gerçek frozen Tk açılışı da installer kabulünde ayrıca doğrulandı.
- `packaging/run_tests.py`: Bütün testleri çalıştırır; stdout/stderr'ı ham dosyaya
  ve gerçek süreç çıkış kodunu JSON'a yazar. PowerShell'in stderr çıktısını
  `NativeCommandError` olarak biçimleyip başarılı unittest için bile shell exit 1
  göstermesiyle test sonucunun karışmasını önler. Test atlamaz veya yükseltmez.
- `packaging/check_installer.py`: Kurulum exit code'u sonuç JSON'una eklenir;
  başarısızlık mesajı log dosyasına yönlendirir. Korumalı geçici kurulum, TEST
  kimliği ve tam temizleme davranışı korunur.
- `tests/test_build_runtime.py`: Bozuk Tk initialization, scriptleri eksik bundle
  ve gömülü DLL hash uyuşmazlığını reddeden üç regression testi eklendi.
- Önceki rapora güncel durum bağlantısı eklendi; bu rapor oluşturuldu.

Player ses motoru, DPAPI ve TTS mantığında bu hataları örtmek için değişiklik
yapılmadı. Yeni Windows API, TLS bypass veya codec fallback eklenmedi.
Paket 13, önceden mevcut Git değişiklikleri, backend ve kayıtlı cihazlar korundu.

## 3. Son tam Player testleri

| Çalıştırma | Ortam | Sonuç |
|---|---|---|
| x64 | Windows 11 build 26200, CPython 3.12.10, Tcl/Tk 8.6.15 | 156/156 OK, 0 failure/error/skip; exit 0 |
| x86 | Aynı Windows 11, WOW64, CPython 3.14.9, Tcl/Tk 9.0.4, OpenSSL 3.5.9 | 156/156 OK, 0 failure/error/skip; exit 0 |

Yeni 3 test ve önceki evrensel hazırlıktaki 4 test dahil tüm suite çalıştırıldı.
İlgili ön kontrol testleri değişikliklerden sonra ayrıca geçti. İlk ortam
karşılaştırmasının 153 testi ve ara aşamanın 155 testi son sonuçla karıştırılmamalı.

Ham kanıtlar:

- `.cache/universal-repair-final2-x64/unittest.log`, `result.json`
- `.cache/universal-repair-final2-x86/unittest.log`, `result.json`
- Her build dizininde `installer-test-results.json`, `install.log`,
  `uninstall.log`, `smoke-1.json`, `smoke-2.json`, `smoke-3.json`

Tekrar çalıştırma (normal Windows kullanıcı erişimi; yeni output dizini seçin):

```powershell
.cache/package8-build/Scripts/python.exe -B windows-player/packaging/run_tests.py --output .cache/player-next-x64
.cache/modern-x86-3149/build/Scripts/python.exe -X utf8 -B windows-player/packaging/run_tests.py --output .cache/player-next-x86
```

## 4. Kurulum kabulü ve gerçek dosyalar

İki dosya da imzasız, ayrı TEST kimlikli modern pakettir:

| Mimari | Dosya |
|---|---|
| x64 | `dist/player/modern-x64/0.13.0/universal-repair-20261023/XRASPlayer-Setup-0.13.0-modern-x64.exe` |
| x86 | `dist/player/modern-x86/0.13.0/universal-repair-tk9-20261023/XRASPlayer-Setup-0.13.0-modern-x86.exe` |

SHA-256:

```text
x64 35593afa6df85da0ecf7fbee75db38105b70fa2977eb3f1a454b8efb1b425d1e
x86 9388216d413d390d2e8696569eeaf851ee8f357f6b1062521fa3e4a89d06e2e0
```

İki paket için de Windows 11 üzerinde runner exit 0: çalışan Player mutex'i
kurulumu engeller; kurulum, doğru HKCU Run, ayrı süreçlerde frozen başlatma,
runtime/TLS/Tk/MCI/DPAPI/mutex, repair sırasında sentetik ayarın korunması,
kaldırmada başlangıç kaydının temizlenmesi ve ayarın korunması, yeniden kurulum
başarılı. TEST kayıtları ve geçici dosyalar temizlendi.

Bu kabul login/reboot, gerçek hoparlör çıkışı, Türkçe TTS, gerçek mağaza ağı,
canlı cihaz bağlantısı veya 24–48 saat soak yerine geçmez. Bağlantı/heartbeat,
müzik/anons/ses kontrolü otomatik testleri sentetik/yerel girdilerle çalıştı.
Üretim cihaz anahtarı, müşteri verisi veya gerçek mağaza müziği kullanılmadı.
`device_acceptance` manifestte bilerek `pending` kaldı.

## 5. Evrensel kurulum ve mimari durumu

Mevcut `XRASPlayer.iss` ve dört bileşenli `universal.py` korunur. Kaynak ve mevcut
otomatik sözleşme testleri incelendi: `MinVersion=6.1sp1`, `GetWindowsVersionEx`,
`Version.Major >= 10`, `IsWin64`, ARM64 dışlama ve dört Check koşulu mevcut.
Beklenen seçim:

| OS | x86 işletim sistemi | x64 işletim sistemi | Gerçek OS kabulü |
|---|---|---|---|
| Windows 7 SP1 | legacy x86 | legacy x64 | Yapılmadı |
| Windows 8 | legacy x86 | legacy x64 | Yapılmadı |
| Windows 8.1 | legacy x86 | legacy x64 | Yapılmadı |
| Windows 10 | modern x86 | modern x64 | Yapılmadı |
| Windows 11 | Hedef değil | modern x64 | Modern x64 ve x86/WOW64 testleri geçti |

Bu tablo seçim kuralıdır; eski sistemlerde çalıştırılarak doğrulanmış sonuç değildir.
Modern paketlerin gerçek host sürüm/mimari bilgisi Inno install.log içinde bulunur.
Evrensel paket dört gerçek payload olmadan üretilmedi; sahte/stub legacy payload
kullanılmadı. Önceki derleyici probu tekrarlanmadı.

## 6. Araçlar ve dış engeller

Modern x86 engeli kaldırıldı: [resmi Windows release manifestindeki](https://www.python.org/ftp/python/3.14.9/windows-3.14.9.json)
tam runtime ZIP'i SHA-256 ve `Valid` Python Software Foundation Authenticode
imzasıyla doğrulandı. Yalnız `.cache/modern-x86-3149/runtime` dizinine çıkarıldı;
PATH, Python Launcher veya sistem Python'u değiştirilmedi. Embed ZIP kullanılmadı.
Venv, mevcut `requirements-modern.txt` pinleri, gerçek x86 PyInstaller bootloader
ve mevcut Inno Setup 6.7.3 kullanıldı. Ek ücretli araç gerekmedi.
Hazırlama scripti `.cache/prepare_modern_x86_repair.py`; kaynak/hash/signature
kaydı `.cache/modern-x86-3149/origin.json`. pip konsolunda Türkçe yolun cp1251 ile
yazılamaması UTF-8 ve dosya günlüğüyle giderildi; uygulama hatası değildi.

Legacy x86/x64 için doğrulanmış Nuitka Commercial container erişimi ve çıktısı
mevcut değil. Sağlayıcı [container için iletişim ve erişim talep edilmesini](https://nuitka.net/doc/commercial/legacy-windows-support.html)
istiyor. Lisans satın alınmadı ve dış hesap erişimi yapılmadı. Mevcut ücretsiz
modern toolchain ile üretilen bir dosya Windows 7 payload diye etiketlenmedi.

[Python 3.8 upstream desteği sona ermiştir](https://devguide.python.org/versions/).
Lisans tek başına bakım kanıtı değildir: Python/OpenSSL/Tcl/Tk/CRT envanteri,
güvenlik yama kaynağı, DLL importları, Win7 SHA-2/UCRT/CA önkoşulları ve hedef
cihaz kabulü gerekir. x64 TEST'teki Python 3.12.10 da güncel güvenlik yaması
garantisiyle sunulmuyor; production öncesi bakımlı güncel runtime gerekir.
İmzalı üretim için ayrıca yayıncı sertifikası ve SignTool yapılandırması gerekir.

## 7. Fiziksel Windows 7 x64 bilgisayar için sonraki adım

Windows 7 Enterprise SP1 build 7601 x64, i5-3317U ve 8 GB RAM için **hazır ve
doğrulanmış çalışabilir Win7 TEST Setup.exe yoktur**. Yukarıdaki modern paketleri
bu bilgisayara aktarıp Win7 paketi olarak çalıştırmayın; MinVersion=10.0'dır.
`.cache/player-legacy-input/0.13.0/x64-universal-20261023` kaynak girdisidir,
kurulum dosyası değildir. Mevcut resmi 3.8.10 download/layout önbelleği de tek
başına Player payload veya güvenliği bakımlı runtime değildir.

Somut sonraki adım: Nuitka sağlayıcısından legacy x86/x64 container erişimini ve
kullanılacak runtime'ın güvenlik bakım kapsamını doğrulayın. Erişim/lisans
sağlandıktan sonra aynı güncel kaynak hash'iyle iki gerçek payload derlenmeli;
importer ve hash/PE/DLL kontrolleri geçmeli. x64 TEST Setup ancak bundan sonra
fiziksel bilgisayara SHA-256 kontrolüyle aktarılabilir. O aşamada önce ağdan
ayrılmış, yedeklenmiş standart kullanıcı ortamında sentetik medya/anahtarlarla
kurulum, frozen açılış, DPAPI, Tk, MCI, başlangıç ve kaldırma testleri yapılmalıdır.
Sentetik uçtan uca bağlantı için müşteri verisiz ayrı test backend/cihaz kaydı gerekir.
Gerçek işletim sistemi testi yapılmadan Windows 7 PASS verilemez.

Commit, push, deployment, canlı eşleme ve yayın kataloğu değişikliği yapılmadı.
