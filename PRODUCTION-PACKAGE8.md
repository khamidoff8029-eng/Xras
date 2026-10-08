# XRAS — Paket 8: Windows Player EXE ve kurulum

Tarih: 8 Ekim 2026. Proje: `C:\faz\yinede yenı\app`.

## Sonuç

Paket 1–7 üzerine Windows Player 0.8.0 için EXE ve Inno Setup kurulum altyapısı,
ilk açılış eşleştirme ekranı, frozen otomatik başlangıç ve güvenli manuel
güncelleme kontrolü eklendi. **Modern x64 test kurulum EXE'si üretildi**.
Windows 11 test hostunda native kurma/onarma/kaldırma/yeniden kurma ve EXE
process restart kabulü geçti. Bu sonuç tüm Windows sürümleri için saha
sertifikasyonu veya production yayını değildir.

Son Player: **133 TOTAL / 133 PASS / 0 FAIL / 0 SKIP**.
Son backend: **253 TOTAL / 252 PASS / 0 FAIL / 1 SKIP**.

## Teslim edilen artifact

Kullanılacak test installer:

`dist/package8/modern-x64/0.8.0/test-release/XRASPlayer-Setup-0.8.0-modern-x64.exe`

- Boyut: **10.131.992 byte**.
- SHA256: `e1f51973831bb491354bb1d670111eece5cd4e718e4471f8861fe582fbc9fc1b`.
- Windows Authenticode: **NotSigned**. Sertifika sağlanmadı; imza uydurulmadı.
- Target: **Windows 10/11 x64**, ARM64 hariç; Windows 7 için değildir.
- Test AppId, autostart, mutex ve `%LOCALAPPDATA%\XRASPlayerTest` alanı,
  mevcut normal Player kurulumundan ayrıdır. Mevcut cihaz kaydıyla otomatik
  eşleşmez. Production kimliği `--production` ile build edilir; bu seçenek
  imza atmaz ve bu oturumda production kurulum yapılmadı.
- `build-manifest.json`: staged kaynak hash'i, payload dosya hash'leri,
  sürüm/runtime/host, test identity ve installer hash'i.
- `installer-test-results.json`, `smoke-1/2/3.json`, install/uninstall logları:
  native test kanıtları, aynı artifact dizininde.

`0.8.0` altındaki önceki kısmi build, `test-final` ve `test-isolated` denemeleri
korunmuştur; dağıtım için seçilmemelidir. Son artifact **test-release**'dir.

## OS/runtime/paketleme kararı

| Profil | Runtime/build | Packager | Durum |
|---|---|---|---|
| Modern x64 | Windows 11 host, CPython 3.12.10 x64 | PyInstaller 6.22.3, hooks 2026.7 | EXE/installer üretildi; yerel native kabul geçti |
| Modern x86 | Ayrı x86 Python >=3.12 build gerekir | Aynı modern pinler | Artifact ve native test yapılmadı |
| Windows 7 SP1 legacy candidate x86/x64 | Ayrı Win7 SP1 build VM, CPython 3.8.10 | PyInstaller 5.13.2, hooks 2023.8; ayrı dependency pinleri | Altyapı hazır; runtime/VM olmadığı için build ve saha kabulü yapılmadı |

Python belgeleri Windows 7 için 3.8'i belirtir; mevcut Python 3.12 Windows
10/11 ortamı düşürülmedi. [Python Windows belgeleri](https://docs.python.org/3/using/windows.html)

PyInstaller'ın güncel ve 5.13.2 belgeleri resmi Windows gereksinimini 8+ olarak
belirtir. Legacy profile “candidate” olarak tutulur; eski sürüm seçmek Win7
desteğini kanıtlamaz. Win7 runtime, bootloader, UCRT, TLS/root, Tk ve driver
birlikte hedef cihazda doğrulanmalıdır. CPython 3.8.10 EOL uyumluluk referansıdır,
güncel güvenlik runtime'ı diye sunulmaz.
[Güncel PyInstaller gereksinimleri](https://pyinstaller.org/en/stable/requirements.html),
[5.13.2 gereksinimleri](https://pyinstaller.org/en/v5.13.2/requirements.html).

Inno Setup **6.7.3** kullanıldı. Resmi installer `Valid` imza ve `Pyrsys B.V.`
yayıncı kimliğiyle doğrulandı, derleyici proje `.cache/package8-tools/inno`
dizinine kuruldu. Installer modern profilde MinVersion=10.0; legacy'de
MinVersion=6.1sp1 uygular. [Inno indirme kaynağı](https://jrsoftware.org/isdl.php),
[MinVersion](https://jrsoftware.org/ishelp/topic_setup_minversion.htm).

Yerel modern runtime 3.12.10 üretim için güncel patch seviyesi iddiası taşımaz;
imzalı production paket onaylı, güncel güvenlik yamalı runtime ile tekrar
üretilip kabulden geçirilmelidir. Build yanlış OS/runtime/packager profilini
reddeder; x86/x64 hedefi build Python mimarisinden belirlenir.

## Kurulum/kaldırma davranışı

- Build Python'u, stdlib, Tk, SSL/OpenSSL ve uygulama bytecode'unu içerir.
  Son kullanıcıda Python veya kaynak dosyalarını ayrı ayrı kurmak gerekmez.
  Uygulama `.py` dosyaları payload'a dağıtılmaz; DLL/Tcl/runtime dosyaları
  kurulumun içindedir. Userland PowerShell/System.Speech ve dil sesi OS gereksinimidir.
- Kurulum kullanıcı hesabına, varsayılan `%LOCALAPPDATA%\Programs\XRAS Player`
  dizinine yapılır; HKCU autostart ve Başlat menüsü kısayolu oluşturur.
  Masaüstü kısayolu isteğe bağlıdır. Installer Türkçe/İngilizce arayüzlüdür.
- Otomatik başlangıç varsayılan seçilidir; `XRASPlayer.exe --background`
  çağrılır. Eşleşmiş Player tepside başlar; ilk eşleştirmede ekran görünür.
  Oturum açılışı uygulamasıdır; login öncesi Windows servisi değildir.
- SingleInstance mutex, duplicate launch'u engeller ve mevcut pencereyi açar.
  Installer/uninstaller aynı profile mutex'ini kontrol eder. Çalışan Player
  varken değiştirme/kaldırma engellenir; uygulama zorla öldürülmez.
  [Inno AppMutex](https://jrsoftware.org/ishelp/topic_setup_appmutex.htm)
- Kaldırma installed dosyaları ve aynı EXE'ye ait kendi autostart komutunu
  temizler. DPAPI cihaz ayarları/ACK günlüğü AppData'da korunur; yeniden
  eşleştirme/crash dedup davranışı kaybolmaz. Toplu AppData silme yoktur.
- Mimari/32–64-bit install mode değişiminde eski kurulum önce kaldırılmalıdır.
  Sessiz installer `/NORESTART` kullanır; kullanıcı bilgisayarı reboot edilmedi.

## İlk eşleştirme ve korunan Player özellikleri

İlk açılış veya bozuk kayıt durumunda Cihaz Eşleştirme ekranı açılır. HTTPS
backend ve maskeli Device Key girilir. Config dependency'si mevcut müşteri,
şube, cihaz aktivasyonu ve key'i doğrular. Doğrulanmadan kayıt/oynatma başlamaz.
Config'e tenant'a ait customer/branch isim ve ID alanları eklendi; key veya
gizli alanlar döndürülmez. Başarılı config'den müşteri/şube/cihaz bilgisi gösterilir.

Device Key mevcut current-user DPAPI ile saklanır. Yanlış key 401, pasif veya
iptal edilmiş kapsam 403 ile durdurulur. Otomatik reconnect transient ağ
hatasında sürer; 401/403 sonrası bilinçli yeniden eşleştirme gerekir.
Müzik lease/cache, normal anons, acil TTS, öncelik/duck, yerel/panel ses revizyonu,
ACK recovery, gerçek Exit, tray ve TLS doğrulaması tam regresyonlarda korunmuştur.

## Güncelleme güvenliği

- Public sürüm: **0.8.0**; heartbeat ve PE dosya sürümü aynı kaynağı kullanır.
- Ayarlar'daki kontrol, Device Key ile aynı backend'in `/api/player/releases`
  endpoint'ini okur. Katalog `backend/player_releases.json` üzerinden operator
  tarafından yönetilir; varsayılan boş, uydurma release yoktur. Geçersiz
  schema/secret alanları kabul edilmez; bozuk katalog 503 verir.
- Runtime kanalı, mimari ve yükselen numeric semver seçilir. HTTP, eksik hash,
  eksik signer thumbprint ve downgrade reddedilir. Kontrol elle tetiklenir;
  otomatik dosya indirme veya EXE çalıştırma yoktur.
- `XRASPlayer.exe --verify-update <installer.exe>` mevcut HTTPS eşleştirmeyi
  yeniden doğrular, trusted backend'den release kimliğini alır, dosyanın SHA256,
  Windows Authenticode `Valid` durumu ve expected signer sertifika thumbprint
  eşleşmesini ister. Başarılı doğrulama bile installer'ı çalıştırmaz.
- Yanında gelen bağımsız JSON veya hash tek başına güven kaynağı değildir.
  Release katalogu merkez HTTPS backend'den gelmelidir. Özel imza anahtarı,
  token, parola veya Device Key build içine gömülmez.
- Imzalı production uygulama/installer/uninstaller oluşturmak için kurumun
  Authenticode sertifikası ve timestamp/signing süreci gereklidir. Bunlar
  sağlanmadığı için bu oturumda imzalama veya güncelleme yayını yapılmadı.

**PyInstaller paketlemesi tam tersine mühendislik koruması sağlamaz.** Uygulama
bytecode/arşivleri çıkarılabilir. Güvenlik embedded sır saklamaya dayanmaz;
backend yetkilendirmesi, TLS ve DPAPI korunur.

## Test sonuçları ve kapsam

Host: **Windows 11 10.0.26200 x64 / Python 3.12.10**.

| Kontrol | Sonuç ve sınır |
|---|---|
| Tam backend | 253 total, 252 pass, 0 fail, 1 skip; 36,969 saniye |
| Backend Mongo | Izole Mongo 8.3.9 replica set, writable primary; test DB=0 cleanup |
| Paket 8 backend | 4 pass: scope/identity/key gizliliği, authenticated release API, schema/bozuk catalog |
| Tam Player | 133 pass, 0 fail, 0 skip; son koşu 12,173 saniye |
| Paket 8 Player | 7 pass; frozen startup komutu, profil reddi, ilk eşleştirme UI, semver/target, hash/imza/publisher ve native unsigned reddi |
| Python 3.8 grammar/TLS/runtime | Tam Player suite içinde pass; gerçek Win7 runtime kabulü değildir |
| Modern frozen build | Pass; allowlisted kaynaklar, source/payload hash'leri, windowed EXE, no dotenv/settings/application .py |
| Kurma + running mutex engeli | Test identity ile gerçek Inno install pass |
| Autostart | HKCU TEST komutu doğrulandı; gerçek reboot/logon testi değildir |
| EXE process restart | PATH'te Python dizinleri yokken iki native launch; her birinde frozen/runtime/TLS/DPAPI restart/autostart command/mutex/Tk/mute MCI pass |
| Repair/reinstall | Pass; sentetik DPAPI kaydı korundu |
| Uninstall + data retention | Pass; EXE ve TEST startup kaldırıldı, sentetik eşleştirme verisi korundu |
| Uninstall sonrası reinstall | Pass; üçüncü frozen self-test geçti |
| Test cleanup | Owned kurulum/startup/uninstall kayıtları ve geçici dizin temizlendi; yalnız test kimliği kullanıldı |
| git diff --check | Pass |

İlk testte Tk teardown fixture'ı zaten kapanmış root'u sorguluyordu; düzeltildi.
Bekleyen first-pair callback'i Exit'te iptal edilir. İlk installer derlemesinde
Pascal code bölümündeki yorum sözdizimi düzeltildi. Türkçe çalışma yolu nedeniyle
console encoding hatası güvenli escaped output ile giderildi. Mevcut çalışan
Player ilk test mutex'iyle çakışınca test kimliği tam ayrıldı; mevcut Player
kapatılmadı. Runner repair sonrası hardcoded `unins000` yerine registry'deki
owned uninstaller'ı doğrular. Inno clone'unun kısa süreli log lock'u için
yalnız verified owned temp dizinin cleanup'ı bounded retry yapar. Son koşu geçti.
Başarısız eski testten kalan yalnız exact-owned TEST registry kayıtları temizlendi.
Son compatibility incelemesinde imza helper'ındaki PowerShell 3+ ConvertTo-Json
gereksinimi kaldırıldı; Win7 varsayılan PowerShell 2.0 için iki sabit ASCII alan
okunur. Native imza testi ve installer bu son kaynakla yeniden doğrulandı.

## Açıkça bekleyen kabul işleri

- **Windows 7 SP1 gerçek cihaz/VM: TEST EDİLMEDİ.** Legacy EXE üretilmedi.
  CPython 3.8.10 + ilgili packager build ve x86/x64 UCRT/codec/Tk/DPAPI/TLS
  kabulü gerekir. Win7 SP1 hedefi kaynak ve profile seviyesinde korunur.
- **Windows 10 gerçek cihaz: TEST EDİLMEDİ.** Installer hedef politikası hazırdır;
  yerel Windows 11 sonucu Windows 10 PASS sayılmaz.
- **Windows 11 tam saha kabulü: TEST EDİLMEDİ.** Bu hostta native testler geçti,
  fakat temiz imaj, Python'suz ayrı cihaz, gerçek logon/reboot, uzun süreli
  tray/audio/network outage, sınırlı kullanıcı/DPI/driver kombinasyonları denenmedi.
- **Python bulunmayan temiz OS: TEST EDİLMEDİ.** Bundled runtime ve Python'suz
  PATH testleri geçti; hostta Python'un gerçekten kaldırıldığı iddia edilmez.
- **Türkçe TTS gerçek cihaz: BEKLİYOR.** Bu hostta tr-TR voice kurulu değil.
  Native İngilizce sentez mevcut regresyonda geçti; Türkçe kabulü yerine sayılmaz.
- **İmzalı production update, signer rotation, signing certificate provisioning:
  BEKLİYOR.** Fake trust contract ve gerçek unsigned rejection geçti; kurumsal
  imzalı update uçtan uca denenmedi.
- **Gerçek XRAS HTTPS/Device Key/storage eşleştirmesi: TEST EDİLMEDİ.** Sentetik
  API ve izole DB kullanıldı; production verisiyle işlem yapılmadı.
- Backend tek SKIP: ayrı standalone Mongo reddi testi; runner yalnız replica set kurar.

## Dosyalar ve tekrar çalıştırma

Yeni: `windows-player/release.py`, `bootstrap.py`, `updates.py`, `frozen_smoke.py`,
`packaging/build.py`, `packaging/XRASPlayer.iss`, `packaging/check_installer.py`,
iki profile requirements dosyası ve packaging README; Paket 8 Player/backend
testleri; `backend/player_releases.py`, `backend/player_releases.json`.
Güncellenen: Player entry/UI/desktop/requirements/README, sürüm contract testi,
backend config ve release route. Frontend kaynakları bu pakette değiştirilmedi.

```powershell
# Proje kökünden:
.cache/package8-build/Scripts/python.exe -B windows-player/packaging/build.py --profile modern --iscc .cache/package8-tools/inno/ISCC.exe
backend/.venv/Scripts/python.exe -B windows-player/packaging/check_installer.py dist/package8/modern-x64/0.8.0/test-release
backend/.venv/Scripts/python.exe -B -u backend/scripts/check_package6.py --mongod 'C:\Program Files\MongoDB\Server\8.3\bin\mongod.exe'
# windows-player çalışma dizininde, normal Windows erişimiyle:
../backend/.venv/Scripts/python.exe -B -m unittest discover -s tests
```

Kullanım, profile/signing/update katalogu ayrıntıları:
`windows-player/packaging/README.md`.

## Koruma teyidi

Paket 1–7 geri alınmadı; mevcut code/diff ve kaynaklar korunmuştur. Git
reset/clean/restore yapılmadı. `.env`, gizli bilgiler ve production verisi
okunmadı/değiştirilmedi. Test ayarları sentetiktir; gerçek Device Key yoktur.
Production kurulum kimliğiyle kurulum yapılmadı. **Commit, push veya deploy yapılmadı.**
