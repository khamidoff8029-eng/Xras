# Ücretsiz Windows 7 legacy TEST — 23 Ekim 2026

**Güncel self-test düzeltmesi:** Gerçek Win7'de GUI açıldığı kullanıcı tarafından
bildirildi. `--self-test` çıktı yolu gerektirir; GUI kullanım hatası düzeltildi ve
yeni x64 TEST paketi üretildi. [Tam komut ve son paket](WIN7-SELFTEST-FIX.md).

Ücretsiz deneysel çözüm üretildi: **PyInstaller 5.13.2 + resmi Python 3.8.10**.
Ticari Nuitka lisansı bu TEST için zorunlu değildir. Önceki raporlardaki ticari
erişim engeli mevcut onaylı importer yoluna aittir; ücretsiz deneysel yolların
teknik olarak imkânsız olduğu anlamına gelmez.

## Araştırma ve seçim

| Seçenek | Teknik değerlendirme | Bu çalışmanın sonucu |
|---|---|---|
| PyInstaller 3.6 | Eski dokümanda Windows XP+ bulunur; Python sürüm desteği ve çok eski bootloader/hook sorunları ayrıca ele alınmalı | Daha eski bir sürüme gereksiz dönülmedi |
| PyInstaller 4.x/5.x | Win7 resmi destek hedefi değildir; 5.13.2 dağıtım metni Win7'de çalışmasının beklendiğini söyler. Bootloader geçmişinde Win7 feature level açıkça ayarlanır | 5.13.2, x64 ve x86 gerçek derleme ve yerel kabulü geçti; Win7 onayı verilmedi |
| Nuitka Community | Ücretsiz binary üretimi lisans istisnasıyla mümkündür. Python 3.8, MSVC 14.0/14.1/14.2 gibi eski uyumlu toolset ve CRT ile araştırılabilir; Community'nin her kombinasyonda Win7'ye uygun binary ürettiği varsayılamaz | Bu hostta cl/gcc ve eski SDK bulunmadı; derleme yapılmadı. Büyük toolchain kurulumuna ihtiyaç duymadan PyInstaller ile aday üretildi |
| Eski MSVC/SDK veya MinGW-w64 ile bootloader yeniden derleme | Teknik alternatif; Win7 hedef makroları, subsystem, CRT, importlar ve seçilen araç sürümünün lisansı doğrulanmalı | Hazır bootloader ile aday üretilebildiğinden yeni compiler kurulmadı; başarısız diye raporlanmıyor |
| cx-Freeze | Mevcut ayrı requirements-legacy pinleri korundu | Bu çalışmada test edilmedi |

Birincil kaynaklar:
[PyInstaller 5.13.2 dağıtım açıklaması](https://pypi.org/project/pyinstaller/5.13.2/),
[resmi gereksinimler](https://pyinstaller.org/en/v5.13.2/requirements.html),
[bootloader derleme](https://pyinstaller.org/en/v5.13.2/bootloader-building.html),
[lisans ve binary istisnası](https://pyinstaller.org/en/v5.13.2/license.html),
[Nuitka toolchain/CRT tablosu](https://nuitka.net/user-documentation/tips.html),
[Nuitka lisansı](https://github.com/Nuitka/Nuitka/blob/develop/LICENSE.txt).
Lisans istisnası, başka bağımlılıkların lisanslarını ortadan kaldırmaz.
Üretilen uygulamada Python/bileşenleri, Tcl/Tk ve PyInstaller bildirimleri bulunur.

## Bağımlılıklar ve API incelemesi

Runtime yalnız standart Python kitaplığı kullanır; pip paketleri build içindir.

| Bileşen | Gerçek deneysel envanter / gereksinim |
|---|---|
| Python | Resmi imzalı 3.8.10 x86/x64; Win7 için uyumluluk referansı, güvenlik bakımlı runtime değildir |
| Tcl/Tk | Aynı dağıtımdan 8.6.9, _tkinter ve script kitaplıkları; başka sürümden DLL karıştırılmadı |
| TLS | Aynı dağıtımdan OpenSSL 1.1.1k; TLS >=1.2, sertifika/hostname doğrulaması korunur |
| CA | Windows güvenilir kök depoları; saat/CA zinciri hedefte kontrol edilmeli. Sabit CA paketi eklenmedi, sertifika doğrulaması kapatılmadı |
| CRT | Python dağıtımının VCRUNTIME140 bileşeni; UCRT sistem önkoşulu. Rastgele Windows 10 DLL'leri kopyalanmadı |
| Win7 loader | SP1 ve KB2533623 veya yerine geçen güvenli DLL yükleme güncellemesi gerekir |
| Ses | Windows winmm/MCI mpegvideo, geçerli ses aygıtı/sürücüsü ve codec; N/KN sistemlerde medya bileşenleri kontrol edilmeli |
| TTS | Windows PowerShell, .NET System.Speech, seçilen dilde kurulu ses; Türkçe ses varlığı hedefte doğrulanmalı |

Player API incelemesi: CreateMutexW/CreateEventW/WaitForSingleObject,
CryptProtectData/CryptUnprotectData/LocalFree, Shell_NotifyIconW,
SetWindowLongW (x86)/SetWindowLongPtrW (x64), winmm mciSendStringW ve HKCU Run
korunuyor. Yeni OS API eklenmedi. DPI için Win10-only API çağrısı yok.
Kaynaklar Python 3.8 ile gerçek testte çalıştı. TTS .NET/PowerShell önkoşulları
yalnız native EXE'nin import tablosundan anlaşılamaz.

[Python Win7 güncelleme koşulu](https://docs.python.org/pl/3.8/using/windows.html),
[Microsoft UCRT dağıtımı](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment?view=msvc-170).
Güncelleme kurulumları bu çalışma sırasında fiziksel bilgisayarda yapılmadı.

## Üretilen TEST dosyaları

```text
dist/player/experimental-legacy-pyinstaller-x64/0.13.0/free-pyinstaller-notices-20261023/XRASPlayer-EXPERIMENTAL-Win7-TEST-x64.exe
SHA256: 53fe6f70012d51d761072aeb94d194a0a63cc4fb0dcb0acf843db068ebf1cb83

dist/player/experimental-legacy-pyinstaller-x86/0.13.0/free-pyinstaller-notices-20261023/XRASPlayer-EXPERIMENTAL-Win7-TEST-x86.exe
SHA256: 64a302afe4c35bd713af1a542696a68ccf526142af2be1730cb29f1c2ad40db3
```

İkisi de imzasız ve TEST kimliklidir. Kurulum kullanıcı başına yapılır;
Windows 7 SP1 altı ve uygun olmayan mimari Inno koşullarıyla engellenir.
Kullanıcının fiziksel Windows 7 Enterprise SP1 build 7601 x64 bilgisayarı için
**aktarılabilir deneysel x64 aday dosyası hazırdır**; o bilgisayarda çalıştığı
henüz gösterilmedi. x86 paketi 32-bit işletim sistemleri için ayrı adaydır.

Her dizinde build-manifest.json, native-audit.json ve installer-test-results.json
bulunur. Profil `legacy-experimental`, runtime_security_approved:false,
windows7_device_acceptance:pending olarak kaydedildi. Bu profil mevcut production
release importer/kataloğuna veya evrensel assembler'a otomatik kabul edilmez.
Gerçek Win7 sonucundan sonra deneysel yolun kabul kuralları ayrıca gözden geçirilmeli.
Mevcut modern x86/x64 dosyaları değiştirilmedi; önceki SHA-256'ları aynı kaldı.

## Denetim ve test sonuçları

- PE denetimi payload içindeki tüm EXE/DLL/PYD dosyalarını taradı; mimari,
  minimum OS ve subsystem başlıklarını kaydetti. x64/x86 adaylarında başlık
  engeli bulunmadı. Normal ve delay import fonksiyonları native-audit.json içinde.
- Bu denetim Win7 sistem DLL export tablosuyla tam sembol eşleştirmesi değildir.
  Dinamik GetProcAddress/API seçimleri, sürücüler, CA ve codec uygunluğu fiziksel
  sistemde sınanmalı. Başlığı düşük göstermek için PE dosyası yamanmadı.
- Son Python 3.8.10 x64: **158/158 test OK**, exit 0, atlanan test yok.
- Son Python 3.8.10 x86: **158/158 test OK**, exit 0, atlanan test yok.
- İki yeni regression testi deneysel payload'ın onaylı evrensel/üretim yoluna
  sessizce alınmasını engelliyor. İlk 156 testlik sonuçlar ara aşamaya aittir.
- Son iki installer yerel kabul runner'ıyla kurulum, mutex, HKCU başlangıç kaydı,
  frozen Tk/SSL/DPAPI/MCI, process restart, repair, uninstall ve reinstall kontrolü
  için çalıştırıldı. Sonuç JSON'ları gerçek sonuç kaynağıdır.
- Host Windows 11 build 26200 x64; x86 testleri WOW64 altındadır. Python 3.8'in
  platform etiketi bu hostu Windows-10 diye yazsa da build 26200 Windows 11'dir.
  Windows 7/8/8.1/10 gerçek testleri yapılmadı. Hoparlörden duyulan ses,
  login/reboot otomatik başlatma ve uzun süreli mağaza testi yapılmadı.
- Müzik testlerinde yalnız sentetik WAV ve repository'deki silence.mp3 fixture'ı
  kullanıldı. Canlı backend, üretim anahtarı ve müşteri müziği kullanılmadı.

Son ham suite kanıtı: `.cache/free-legacy-final-tests-x64/` ve
`.cache/free-legacy-final-tests-x86/` içindeki unittest.log/result.json.

## Güvenlik sınırı

Python 3.8 ve OpenSSL 1.1.1'in topluluk güvenlik desteği sona ermiştir; 3.8.10 ve
1.1.1k son güvenlik düzeltmelerini de içermez. Eski packager/hook/toolset ayrıca
bakım riski taşır. Ücretsiz çalışabilir TEST adayının varlığı güvenli production
desteği anlamına gelmez; ticari lisans almak da tek başına bunu sağlamaz.
[Python yaşam döngüsü](https://devguide.python.org/versions/),
[OpenSSL yayın politikası](https://openssl-library.org/policies/releasestrat/).
İlk fiziksel deneme ağdan ayrılmış, müşteri verisiz ortamda yapılmalıdır.

## Fiziksel Windows 7 x64 denemesi

1. TEST makinesinin geri yükleme/yedek imkânını hazırlayın. SP1 build 7601,
   doğru saat, UCRT, güvenli DLL yükleme güncellemeleri ve ses aygıtını kontrol
   edin. Eksik güncelleme varsa yalnız resmi Microsoft paketini kullanın;
   rastgele DLL/codec indirmeyin. Hata olursa bypass yerine hata metnini kaydedin.
2. Yukarıdaki **x64** Setup.exe'yi ve bu talimatı USB ile aktarın. Yanına
   build-manifest.json/native-audit.json koyabilirsiniz. `.env`, cihaz ayarı,
   anahtar, backend veya proje kaynak dizinini aktarmayın.
3. Win7'de `certutil -hashfile XRASPlayer-EXPERIMENTAL-Win7-TEST-x64.exe SHA256`
   çalıştırıp yukarıdaki hash ile karşılaştırın. Hash, imza veya güvenlik bakım
   garantisi değildir. Dosya bilerek imzasızdır; güvenlik yazılımını kapatmayın.
4. Aynı TEST kimliğiyle eski kurulum/çalışan TEST Player varsa önce kapatıp
   kontrollü kaldırın. Canlı Player'a dokunmayın. Standart kullanıcıyla Setup'ı
   açın; ilk denemede otomatik başlatmayı seçmeyin, son ekranda Player'ı açmayın.
5. Ağ bağlantısı kapalıyken aşağıdaki PowerShell komutuyla frozen smoke çalıştırın.
   Komut yalnız sentetik DPAPI verisi ve sessiz WAV üretir; backend'e bağlanmaz.

```powershell
$probeDir = Join-Path $env:TEMP ('xras-package8-win7-' + (Get-Date -Format yyyyMMddHHmmss))
New-Item -ItemType Directory -Path $probeDir | Out-Null
$playerExe = Join-Path $env:LOCALAPPDATA 'Programs\XRAS Player (Test)\XRASPlayer.exe'
$probeJson = Join-Path $probeDir 'smoke.json'
$probeArgs = '--self-test "' + $probeJson + '"'
$probeProcess = Start-Process -FilePath $playerExe -ArgumentList $probeArgs -WindowStyle Hidden -Wait -PassThru
$probeProcess.ExitCode
Get-Content -LiteralPath $probeJson
```

6. ExitCode=0 ve tüm sonuçlar PASS olmalı. Başlatılamama, DLL hatası veya JSON
   oluşmaması başarısız sonuçtur; tam mesajı, Windows sürümünü ve güncelleme
   durumunu kaydedin. Self-test Windows 7'de çalıştırılmadan PASS yazmayın.
7. Player'ı normal açın; eşleştirme ekranı görünmeli, üretim anahtarı girmeyin.
   Pencere/tray/Exit davranışını gözlemleyin. İnternet, müzik/anons/uzak ses için
   sonraki aşamada ayrı müşteri verisiz yerel test backend'i gerekir. Bu paket
   kendiliğinden böyle bir backend veya sahte çalışan müzik akışı sağlamaz.
8. Otomatik başlatmayı ayrıca deneyecekseniz TEST ayarıyla açıp oturumu kapatın/açın;
   sonra kapatın. Registry kontrolü login testinin yerine geçmez.
9. Çıkış için tray menüsünden Exit kullanın. Denetim Masası > Programlar'dan
   **XRAS Player (Test)** uygulamasını kaldırın. Kurulum klasörü ve TEST HKCU Run
   girdisi kalkmalı; canlı XRAS Player girdilerine dokunmayın.
10. Kaldırıcı tasarım gereği TEST DPAPI verisini koruyabilir. Sentetik smoke
    klasörü `$probeDir` altında kalır; sonucu aldıktan sonra yalnız bu klasörü
    silebilirsiniz. Genel XRAS/AppData dizinlerini veya kayıtlı cihazları silmeyin.

## Tekrar üretim

```powershell
.cache/package8-build/Scripts/python.exe -B windows-player/packaging/prepare_free_legacy.py --architecture x64 --runtime-only --sevenzip 'C:/Program Files/7-Zip/7z.exe'
.cache/free-legacy/x64/build/Scripts/python.exe -I -X utf8 -m pip install --progress-bar off -r windows-player/packaging/requirements-free-pyinstaller.txt
.cache/free-legacy/x64/build/Scripts/python.exe -X utf8 -B windows-player/packaging/build_free_legacy.py --build-id new-test-id --iscc .cache/package8-tools/inno/ISCC.exe
```

Normal Windows kullanıcı erişimi gerekir. x86 için architecture/venv yolunu x86
yapın. MSI çıkarma helper'ı Python 3.12 `_msi` ve mevcut 7-Zip kullanır; Python
kurulum kaydı veya PATH değiştirmez. İmzalı resmi architecture-specific MSI'ların
File/Component/Directory tablolarıyla doğru hedef yolları oluşturur. İlk /a
yönetimsel çıkarma denemesi bu ortamda tamamlanmadı; hizmete ihtiyaç duymayan
7-Zip yolu başarıyla kullanıldı.

Runtime kaynakları ve Paket 13 değişiklikleri korunmuştur. Commit, push,
deployment, canlı eşleme veya yayın kataloğu değişikliği yapılmamıştır.
