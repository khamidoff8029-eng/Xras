# XRAS Player 0.13.0 dağıtımı

Ücretsiz deneysel Win7 araştırması ve gerçek x64/x86 TEST dosyaları artık
hazır: [ücretsiz legacy TEST raporu ve fiziksel Win7 talimatı](../FREE-LEGACY-WIN7-TEST.md).
PyInstaller 5.13.2 ile ayrı `legacy-experimental` çıktı üretildi; bu yol ticari
lisans gerektirmez. Win7'de çalıştığı veya güvenli production desteği doğrulanmadı.
Aşağıdaki ticari importer koşulları onaylı dağıtım yoluna aittir; ücretsiz TEST
paketi üretiminin teknik olarak imkânsız olduğu anlamına gelmez.

Güncel düzeltme/kabul sonuçları: [23 Ekim kurulum düzeltme raporu](../UNIVERSAL-INSTALLATION-REPAIR.md).
Modern x64 ve izole x86 TEST kurulumları Windows 11 üzerinde kabulü geçti.
Modern x86 ortamı `.cache/modern-x86-3149/build/Scripts/python.exe` konumunda
hazırdır. Bu sonuçlar eski Windows veya gerçek Windows 10 x86 kabulü değildir.
Paketleyici Tk/Tcl initialization ve bundle kitaplıklarını kontrol eder; testler
normal Windows kullanıcı erişimiyle çalıştırılmalıdır. Ham günlük ve gerçek
exit code için `run_tests.py --output <yeni-kanit-dizini>` kullanılır.

23 Ekim 2026 evrensel kurulum hazırlığı: Windows 7 SP1/8/8.1/10 x86/x64 ve
Windows 11 x64 hedeflenir. Dört bileşenli TEST assembler `universal.py` ve
gerçek test sonuçları/engeller için [evrensel kurulum raporu](../UNIVERSAL-INSTALLATION-REPORT.md).
Önceki profil açıklamaları doğrulanmış OS destek sertifikası değildir.

## Ayrı paketleme profilleri

| Profil | Yöntem | Durum |
|---|---|---|
| Windows 7 SP1 x86/x64 | Nuitka Commercial, sağlayıcının legacy container/toolchain'i; Python 3.8 uyumlu kaynak | Girdi hazırlama ve çıktı doğrulama hazır; lisanslı ortam ve gerçek cihaz kabulü gerekli |
| Windows 10/11 x86/x64 | Ayrı Python >=3.12 ortamı, PyInstaller 6.22.3 + Inno Setup | x64 imzasız TEST kurulumu yerelde üretilebilir; x86 için x86 Python gerekir |

PyInstaller 4.x/5.x Windows 7 için resmi destek sağlamaz. Eski legacy pinleri
kaldırıldı; modern EXE Windows 7 paketi olarak etiketlenemez.
[PyInstaller resmi gereksinimleri](https://pyinstaller.org/en/v4.10/requirements.html),
[Nuitka resmi legacy desteği](https://nuitka.net/doc/commercial/legacy-windows-support.html).
Nuitka'nın ücretsiz/güncel genel derlemesi legacy container'ın yerine kabul edilmez.

Python 3.8 upstream EOL'dir. Ticari legacy build erişimi tek başına runtime güvenlik
bakımını kanıtlamaz: sağlayıcıyla Python/OpenSSL güvenlik yamaları, CA güncellemeleri,
DLL/VC runtime gereksinimleri ve imza zinciri ayrıca doğrulanmalıdır.
Bu bilgisayarda gerçek Windows 7 SP1 ve Windows 10 kabulü yapılmadı.

## Yerel üretim

Proje kökünden; mevcut sistem Python'u düşürülmez:

```powershell
.cache/package8-build/Scripts/python.exe -B windows-player/packaging/build.py --profile modern --iscc .cache/package8-tools/inno/ISCC.exe --build-id test-new
backend/.venv/Scripts/python.exe -B windows-player/packaging/build.py --profile legacy --prepare-legacy --architecture x86 --build-id vendor-new
backend/.venv/Scripts/python.exe -B windows-player/packaging/build.py --profile legacy --prepare-legacy --architecture x64 --build-id vendor-new
```

Private legacy girdileri .cache/player-legacy-input/0.13.0 altında kalır; müşteriye
ve Git'e gönderilmez. Sağlayıcının lisanslı container talimatlarını kullanın;
burada bilinmeyen image adı veya lisans anahtarı uydurulmaz. Her mimari ayrı derlenir.
Standalone çıktı XRASPlayer/XRASPlayer.exe olmalı; Tk, SSL, DLL ve kaynak gereksinimleri
sağlayıcı ortamında çözümlenmeli, bootstrap.py giriş noktası kullanılmalıdır.
Nuitka derlenmiş giriş noktası mevcut frozen autostart davranışına uyarlanmıştır.

Sağlayıcı çıktısının yanına legacy-build.json operatör kanıtı ekleyin:
- schema: 1; builder: nuitka-commercial-legacy; target_windows: 7sp1
- version, architecture, test_build, source_sha256: build-input.json ile aynı
- python: gerçek 3.8.x runtime; container_digest: gerçek sha256 container kimliği
- files: XRASPlayer altındaki göreli dosya yolları ve SHA-256 değerleri

Container kaynağını/lisansını ve build raporunu ayrıca sağlayıcıyla doğrulayın.
Bu JSON bir sağlayıcı imzası veya Windows 7 PASS belgesi değildir. Kaynak hash'i,
payload hash'leri, x86/x64 ve minimum PE subsystem sürümü importer tarafından
kontrol edilir; import edilen API'lerin gerçek Win7 uyumluluğu cihazda doğrulanır.
`build.py --profile legacy --legacy-build <vendor-output> --iscc <ISCC.exe>`
çıktıyı TEST kimliğiyle paketler. Dizinler üzerine yazılmaz.

## Üretim imzası ve sürüm kataloğu

Varsayılan TEST paketinde ayrı AppId, mutex, HKCU Run ve DPAPI alanı vardır.
Canlı Player'ın yerine geçmez. Sertifikasız --production reddedilir.
Production için Windows certificate store/HSM'deki Authenticode sertifikası,
Windows SDK SignTool ve sağlayıcının HTTPS RFC3161 timestamp adresi gerekir:

```powershell
<build-python> -B windows-player/packaging/build.py --profile modern --production --iscc <ISCC.exe> --signtool <signtool.exe> --signer-thumbprint <public-certificate-thumbprint> --timestamp-url <https-timestamp-url> --build-id release-new
```

Legacy üretimde ek olarak --legacy-build gerekir; vendor girdisini --production
ile hazırlayın. Özel anahtar, PFX veya parola repo/payload/komuta yazılmaz.
EXE önce imzalanır; Inno installer ve uninstaller'ı imzalar. SHA-256 ve RFC3161
kullanılır; uygulama ve installer'ın Valid imzası ve beklenen yayıncısı doğrulanır.
Win7 SHA-2/CA/VC runtime önkoşulları gerçek hedef imajda ayrıca test edilir.

build-manifest.json sürüm, kaynak/payload/installer hash'leri ve build kimliğini
kaydeder. Gerçek cihaz kabul raporu şu alanları içermelidir:
version, source_sha256, architecture, installer_sha256, runtime_security_approved,
tested_systems. Legacy için windows7_sp1:true; modern için windows10:true ve
windows11:true gerekir. Bunlar operatörün gerçek test beyanıdır; otomatik yazılmaz.

```powershell
backend/.venv/Scripts/python.exe -B windows-player/packaging/catalog.py --build <build-directory> --url <public-installer-https-url> --acceptance <real-device-acceptance.json>
```

Sadece imzalı, değiştirilmemiş, production kimlikli ve kabul edilmiş paket için
release-candidate.json oluşturur. Backend kataloguna yazmaz, hosting/deploy yapmaz.
Onay sonrası kanal/mimari kayıtları backend/player_releases.json protocol:1
kataloguna kontrollü birleştirilir; mevcut kayıtlar korunur. Katalog şu an değiştirilmedi.
Player Device Key korumalı HTTPS katalogunu kullanır; SHA-256 + Authenticode Valid
+ beklenen yayıncı olmadan güncelleme dosyasına güvenmez. --verify-update dosyayı
kontrol eder, otomatik indirme/kurulum/EXE çalıştırma yapmaz. HTTPS doğrulaması/TLS1.2
minimumu korunur; yanındaki bağımsız JSON güven kaynağı değildir.

## Kaynak ve veri koruması

Derleme yalnız açık runtime allowlist'ini alır. .env, backend, kullanıcı ayarları,
DPAPI, bağlantı dosyaları ve özel anahtarlar alınmaz. Payload içinde açık .py/.pyw,
C/C++ kaynakları ve bilinen gizli dosyalar reddedilir. Build cache ve dist Git dışındadır.
PyInstaller bytecode tersine mühendislikle çıkarılabilir; mutlak kod gizliliği iddiası
 yoktur. Nuitka da mutlak tersine mühendislik koruması sağlamaz. Yetki TLS/backend/DPAPI'ye dayanır.

## Kurulum ve kabul

Kullanıcı başına kurulum, isteğe bağlı HKCU Run, XRASPlayer.exe --background korunur.
Bu oturum açılışında başlayan uygulamadır; login öncesi servis değildir. Çalışan
Player mutex'i kurulum/kaldırmayı engeller. Uninstall kendi exact startup kaydını
kaldırır; DPAPI ve ACK günlüğünü silmez. Profil/mimari geçişinde eski kurulumu kontrollü kaldırın.

```powershell
# windows-player dizininde:
../backend/.venv/Scripts/python.exe -B -m unittest discover -s tests
# proje kökünde, yalnız TEST kimlikli artifact:
backend/.venv/Scripts/python.exe -B windows-player/packaging/check_installer.py <build-directory>
```

Native runner yalnız owned geçici dizin/TEST registry kullanır; install, mutex,
frozen launch, process restart, DPAPI, Tk/TLS/mute MCI, repair, uninstall ve retention
kontrolleri yapar. Gerçek reboot, mağaza ağı, Türkçe TTS ve 24–48 saat soak yerine geçmez.
Her OS/mimaride temiz cihazda HTTPS/sertifika, eşleştirme, müzik/playlist, hedefli anons
ve completed ACK, uzaktan ses, internet kesintisi/yeniden bağlantı, reboot/autostart,
kurulum/güncelleme/kaldırma ve 24–48 saat kullanım test edilir. Win7 PASS yalnız gerçek
Windows 7 SP1 testi sonrası verilebilir.
