# XRAS Player kurulumunu üretme

Son kabul edilen test artifact'i:
`../../dist/package8/modern-x64/0.8.0/test-release/XRASPlayer-Setup-0.8.0-modern-x64.exe`.
Bu dosya **imzasız test paketidir**, yayınlanmış production güncellemesi değildir.
`0.8.0` altındaki diğer build denemelerini dağıtmayın.

## Profiller

Paket 9 doğrulaması: PyInstaller 5.13.2'nin [resmi gereksinimleri](https://pyinstaller.org/en/v5.13.2/requirements.html)
Windows 8 ve üzerini belirtir. Aşağıdaki legacy profil yalnız deneysel adaydır;
mevcut pinler Windows 7 için desteklenmiş bir build zinciri oluşturmaz.
Win7 üzerinde bootloader/UCRT/bağımlılık doğrulaması ve uygun toolchain seçimi
tamamlanmadan legacy çıktı üretim kabulü veya ticari uyumluluk iddiası yapılamaz.

| Profil | Build ortamı | Packager | Installer minimum OS |
|---|---|---|---|
| modern | Windows 10/11, Python >=3.12; yerel referans 3.12.10 x64 | PyInstaller 6.22.3 | Windows 10 |
| legacy candidate | Windows 7 SP1, CPython 3.8.10 x86 veya x64 | PyInstaller 5.13.2 | Windows 7 SP1 |

Legacy runtime ve tooling EOL/unsupported sınırı taşır. Legacy çıktısı bu
ortamda üretilmedi ve Windows 7 desteği saha testleriyle sertifikalanmadı.
Modern build Windows 7'de çalıştırılamaz; yanlış profil build script'inde reddedilir.
Python mimarisi EXE mimarisini belirler; x86/x64 ayrı build gerektirir. ARM64
kurulumları bu pakette desteklenmez. Windows 10/11 Python kurulumu düşürülmez.
Onaylı güncel güvenlik yamalı modern runtime ile yeni üretim build'i yapılmalıdır.

Build bağımlılıklarını uygulama runtime'ından ayrı bir venv'e kurun:

```powershell
# Proje kökünden, modern build örneği:
backend/.venv/Scripts/python.exe -m venv .cache/package8-build
.cache/package8-build/Scripts/python.exe -m pip install -r windows-player/packaging/requirements-modern.txt
.cache/package8-build/Scripts/python.exe -B windows-player/packaging/build.py --profile modern --iscc <ISCC.exe>
```

`build.py` uygulama kaynaklarını açık allowlist ile geçici dizine kopyalar;
dotenv, backend, müşteri ayarları, DPAPI kayıtları ve test verileri kopyalanmaz.
Windowed onedir EXE, Python DLL, stdlib, Tk, SSL/OpenSSL ve ilgili runtime
bağımlılıkları Inno Setup içine girer. Kullanıcıya Python veya tek tek kaynak
dosyaları kurdurulmaz. System.Speech/PowerShell ve seçilen dil sesi OS bileşenidir.
Build kimliği, hash'ler ve host bilgisi `build-manifest.json` içindedir.
Yeni build dizini oluşturulur; mevcut artifact'ler silinmez/üzerine yazılmaz.

Inno Setup 6.7.3 yerel kabulde kullanıldı. Resmi installer'ın Windows imzası
`Valid`, yayıncısı `Pyrsys B.V.` olarak doğrulandı. Ticari kullanım için sağlayıcının
lisans koşullarını inceleyin: https://jrsoftware.org/isdl.php

## Kurulum ve kaldırma

Kurulum mevcut kullanıcı hesabına yapılır; varsayılan konum
`%LOCALAPPDATA%\Programs\XRAS Player` (test paketinde `XRAS Player (Test)`).
Admin hesabına geçiş zorunlu değildir. Başlat menüsü kısayolu, isteğe bağlı
masaüstü kısayolu ve varsayılan seçili oturum açılışı başlangıcı vardır.
Otomatik başlangıç `XRASPlayer.exe --background` çağırır; kayıtlı eşleştirme
varsa tepsiye gizlenir, ilk eşleştirmede ekran görünür. Bu interaktif kullanıcı
uygulamasıdır; oturum açılmadan çalışan Windows servisi değildir.

İlk ekranda HTTPS backend ve panelden verilen cihaz anahtarı girilir. Backend
cihaz/müşteri/şube kapsamını doğrular; başarılı doğrulamadan sonra DPAPI ayarı
kaydedilir ve oynatma başlar. Yanlış/iptal edilmiş/pasif kapsam engellenir.
Müşteri, şube ve cihaz isimleri doğrulanmış config'den gösterilir. Eski backend
isim alanlarını paylaşmıyorsa mevcut müzik protokolü korunur.

Çalışan Player varken kurulum/kaldırma AppMutex ile engellenir. Gerçek Çıkış'ı
kullanın; X yalnız tepsiye gizler. Kaldırma, kurulumun kaydettiği dosyaları ve
aynı EXE'ye işaret eden kendi autostart değerini temizler. DPAPI ayarları ve ACK
günlüğü yeniden kurulum için korunur. Veri silmek isteyen yönetici bunu ayrı,
bilinçli işlem olarak yapmalıdır; uninstaller toplu AppData silmez.
Farklı architecture/install mode arasında geçişte önce eski kurulumu kaldırın.

Varsayılan build **TEST kimliği** kullanır: ayrı AppId, autostart, mutex ve
`%LOCALAPPDATA%\XRASPlayerTest` ayar alanı. Mevcut Player ile eşleşmez. Production
kimliği yalnız `--production` ile üretilir; bu seçenek dijital imza atmaz.

## Güncelleme güvenliği

Player sürümü `release.py` içindeki 0.8.0'dır; EXE dosya sürümü ve heartbeat
bunu kullanır. Ayarlar > Güncelleme kontrolü, eşleştirilmiş backend'in Device Key
korumalı `/api/player/releases` katalogunu okur. Catalog varsayılan boş gelir.
OS/runtime kanalı, mimari ve daha yüksek semver seçilir. Otomatik download,
kurulum veya EXE çalıştırma yoktur. Catalog kontrolü dosya imzası kontrolü değildir.

Production yayın işlemi: uygulama EXE'sini kurumun Authenticode sertifikasıyla
imzalayın; imzalı payload ile installer oluşturun; installer'ı ve gerekiyorsa
uninstaller'ı imzalayıp timestamp ekleyin. Son installer'ın SHA256 ve doğrulanmış
yayıncı sertifikası thumbprint'ini public release kataloguna girin. Sertifika
özel anahtarı/token/parola repo veya pakete yazılmaz. İmza sertifikası bu görevde
sağlanmadığı için imzalama/publishing yapılmadı.

Catalog kaydı biçimi (değerleri gerçek imzalı dosyadan doldurun):

```json
{
  "protocol": 1,
  "releases": [{
    "version": "0.9.0",
    "channel": "modern",
    "architecture": "x64",
    "url": "https://your-approved-host/player-setup.exe",
    "sha256": "<64 hexadecimal characters>",
    "signer_thumbprint": "<40 hexadecimal characters>"
  }]
}
```

Şablon placeholder'ları geçerli katalog değildir. `backend/player_releases.json`
operator tarafından yönetilir; schema yanlışsa endpoint 503 döner. Deployment
bu JSON dosyasını da içermelidir. Güncelleme helper'ı manuel alınmış installer'ı
kimliği HTTPS backend'den edinerek doğrular:

```powershell
XRASPlayer.exe --verify-update C:\path\XRASPlayer-Setup.exe
```

Bu komut önce mevcut eşleştirmeyi tekrar doğrular, yeni sürüm/mimari/kanalı seçer,
SHA256, Windows Authenticode `Valid` durumu ve beklenen public signer thumbprint
eşleşmesini ister. Başarılı durumda bile EXE'yi çalıştırmaz. Güncelleme ile
beraber gelen bağımsız JSON bir güven kaynağı sayılmaz. Catalog HTTPS üzerinden
merkezden gelmelidir; hash tek başına yayıncı kimliği kanıtı değildir.

PyInstaller uygulama bytecode'unu paketler. **Tam tersine mühendislik koruması
sağlamaz**; bytecode/arşiv çıkarılabilir. Güvenlik backend yetkilendirmesine,
TLS ve DPAPI'ye dayanır; gömülü bir gizli anahtara dayanmaz.

## Testler

```powershell
# Test kimliği taşıyan artifact için; production identity runner tarafından reddedilir:
backend/.venv/Scripts/python.exe -B windows-player/packaging/check_installer.py <build-directory>
# windows-player dizininde:
../backend/.venv/Scripts/python.exe -B -m unittest discover -s tests
```

Native installer runner, owned geçici dizine kurar; yalnız TEST registry
değerlerini kullanır; PATH'ten Python'u çıkarır, EXE'yi yeniden başlatır,
DPAPI/mutex/Tk/TLS/mute MCI, repair/reinstall/uninstall ve data retention'ı
doğrular. Günlükler ve JSON sonuçları artifact dizininde tutulur. Gerçek reboot,
logon/tray soak ve Python bulunmayan temiz OS kabulünü taklit etmiş sayılmaz.
Windows 7 SP1/10/11 saha checklist'i `../WINDOWS-COMPATIBILITY.md` ve proje
kökündeki `PRODUCTION-PACKAGE8.md` içindedir. Türkçe TTS gerçek cihaz kabulü bekler.
