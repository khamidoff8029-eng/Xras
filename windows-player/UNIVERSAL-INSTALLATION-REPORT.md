# XRAS evrensel Windows kurulumu — 23 Ekim 2026

**En güncel araştırma:** Ücretsiz PyInstaller yöntemiyle x64/x86 deneysel Win7
aday kurulumları üretildi; fiziksel Win7 kabulü bekliyor. Ticari lisans bu TEST
için zorunlu değil. [Dosyalar ve fiziksel test talimatı](FREE-LEGACY-WIN7-TEST.md).

**Sonraki düzeltme çalışması tamamlandı:** önceki 15 native test sorunu kısıtlı
çalıştırma ortamından kaynaklandı. Normal kullanıcı erişimiyle son tam testler
x64 ve x86 için ayrı ayrı 156/156 geçti; iki modern TEST kurulumu kabulü geçti.
Modern x86 ortamı artık hazır. Legacy/evrensel kurulum hâlâ dış engellere bağlı.
Aşağıdaki kayıt ilk çalışmanın tarihçesidir; güncel sonuçlar ve dosyalar için
[kurulum düzeltme raporuna](UNIVERSAL-INSTALLATION-REPAIR.md) bakın.

Zorunlu hedef: Windows 7 SP1, 8, 8.1, 10 için x86/x64; Windows 11 için x64.
Bu hedef henüz doğrulanmış destek beyanı değildir. Paket 13, Player sürümü
0.13.0, backend sözleşmeleri, cihaz kayıtları ve mevcut Git değişiklikleri korunur.

## Hazırlanan yapı

Inno Setup aynı EXE içinde dört payload taşıyabilir. `GetWindowsVersionEx`
Windows sürümünü; `IsWin64` işletim sistemi mimarisini seçer. Windows 7 SP1/8/8.1
legacy, Windows 10/11 modern bileşeni alır. x64 işletim sistemi x64 bileşeni alır;
x86 sistem x86 alır. ARM64 kapsam dışıdır. MinVersion=6.1sp1 korunur.
Mevcut tek profil paketleme de korunur. Windows Server desteği değerlendirilmedi.

`packaging/universal.py` yalnız TEST paketi üretir. Dört güncel kaynak hash'li,
aynı sürümde, doğru profil/mimaride yerel build zorunludur; payload hash'leri,
native PE mimarileri ve legacy minimum subsystem başlıkları doğrulanır.
Legacy importer kontrollerinden geçen ticari derleme çıktısı gerekir.
Bu kontroller ithal API uyumluluğu veya sağlayıcı imzası kanıtı değildir.
Evrensel production yayını/kataloğu bu hazırlığın kapsamında etkinleştirilmedi.

```powershell
.cache/package8-build/Scripts/python.exe -B windows-player/packaging/universal.py --legacyx86 <legacy-x86-build> --legacyx64 <legacy-x64-build> --modernx86 <modern-x86-build> --modernx64 <modern-x64-build> --iscc .cache/package8-tools/inno/ISCC.exe --output dist/player/universal/test-new
```

TEST AppId, mutex, başlangıç kaydı ve DPAPI alanı ayrıdır. Kurulum kullanıcı
başınadır; otomatik başlatma HKCU Run üzerinden oturum açılışındadır.
Kaldırma cihaz ayarlarını/ACK günlüğünü silmez. Profil/mimari yükseltmesinde
eski DLL kalıntıları ve eski uninstall kaydı için temiz kaldırma testi gerekir.

## Güvenlik ve bağımlılıklar

Legacy 3.8 seçimi Windows 8/8.1'e de genişletildi. Bu, bütün eski sistemlerde
aynı bileşeni kullanma kararıdır; Python 3.12'nin 8.1 desteğini reddeden bir iddia
değildir. Modern build Windows 10/11 ile sınırlandırılmaya devam eder.
Python 3.8 upstream EOL: güvenli veya bakımı sürüyor olarak gösterilemez.
Lisanslı Nuitka legacy ortamı, Python/OpenSSL/Tcl/Tk/CRT envanteri, güvenlik
yaması kaynağı ve işletim sistemi yaşam döngüsü ayrıca değerlendirilmelidir.
Ticari paketleyici lisansı güvenlik bakımı garantisi değildir.

Mevcut DPAPI, mutex, tray ve winmm MCI API'leri Windows 7 tabanını korur;
pointer genişliğine göre SetWindowLongW/SetWindowLongPtrW seçimi mevcuttur.
Yeni Windows API bağımlılığı eklenmedi. Native DLL import tablolarının bütün
vendor payload'larında taranması ve gerçek hedefte yüklenmesi henüz yapılmadı.
TLS >=1.2, hostname/sertifika doğrulaması ve Device Key redirect koruması korunur.
Win7 SHA-2/UCRT/VC runtime ve kök sertifika güncellemeleri, N/KN medya bileşenleri,
Türkçe TTS sesleri hedefte kontrol edilmelidir. Rastgele DLL/codec indirilmedi.

Kaynaklar: [Python Windows desteği](https://docs.python.org/3/using/windows.html),
[Python yaşam döngüsü](https://devguide.python.org/versions/),
[Nuitka legacy](https://nuitka.net/doc/commercial/legacy-windows-support.html),
[Inno Setup](https://jrsoftware.org/isinfo.php).

## Gerçek sonuçlar ve engeller

Host: Windows 11 10.0.26200 x64, Python 3.12.10, PyInstaller 6.22.3.
İşletim sistemi bilgisi Python platform çıktısıyla alındı; CIM erişimi reddedildi.

- Modern x64 imzasız TEST kurulum üretimi başarılı:
  `dist/player/modern-x64/0.13.0/universal-prep-20261023/`.
  Bu dosya evrensel değildir ve kabul testini geçmemiştir.
- Evrensel Inno koşulları gerçek compiler ile derlendi. Yalnız derleyici kontrolü
  için aynı x64 payload dört alana verilmişti; bu geçici EXE silindi. Bu çalışma
  x86/legacy veya OS seçiminin gerçek hedefte çalıştığına kanıt değildir.
- Tam Player suite: 149 test; 1 failure ve 14 error. Tcl `init.tcl` bulunamıyor;
  native MCI tarafında kod 277 hatası var. Ortam/medya önkoşulu araştırılmalı;
  sonuçlar PASS değildir. Log: `.cache/universal-player-tests.txt`.
- Yeni evrensel kontroller 4/4; uyumluluk 10/10; dağıtım 12/12;
  Paket 13 teslimat 2/2 başarılı. Bunlar gerçek eski OS testi değildir.
- Native TEST installer runner `Install failed` ile durdu; başarılı kurulum,
  repair, kaldırma veya frozen runtime kabulü iddia edilmiyor.
  Log: `.cache/universal-installer-tests.txt`.
- Legacy x86/x64 kaynak girdileri `.cache/player-legacy-input/0.13.0/`
  altında `*-universal-20261023` dizinlerine hazırlandı; dağıtılabilir EXE değildir.
- Vendor legacy container erişimi/lisansı ve doğrulanmış iki legacy payload yok.
  Modern x86 build Python ortamı yok. Bu nedenle evrensel TEST Setup üretilemedi.
  İmzalı üretim için yayıncı sertifikası/SignTool yapılandırması da doğrulanmadı.

## Gerçek sistem kabul matrisi

| Sistem | Mimari | Gerçek kurulum ve işlev kabulü |
|---|---|---|
| Windows 7 SP1 | x86, x64 | Yapılmadı |
| Windows 8 | x86, x64 | Yapılmadı |
| Windows 8.1 | x86, x64 | Yapılmadı |
| Windows 10 | x86, x64 | Yapılmadı |
| Windows 11 | x64 | Yerel suite ve installer denendi; kabul başarısız |

Her satırda temiz standart kullanıcıyla kurulum/kaldırma, tekrar kurulum,
login/reboot otomatik başlatma, DPAPI tekrar açılış, yetkili TEST cihazıyla bağlantı,
heartbeat, MP3/WAV müzik, anons ve completed ACK, yerel/uzak ses kontrolü,
offline/yeniden bağlantı, tray/Exit, Türkçe yol ve DPI, 24–48 saat soak gerekir.
Canlı cihaz eşleme veya gerçek hoparlör/mağaza testi yapılmadı. Mevcut otomatik
testlerin sentetik ağ/ses kontrolleri bunların yerine geçmez.

Commit, push, deployment, katalog yayını ve canlı cihaz eşleme yapılmadı.
`.env`, cihaz verileri veya kimlik bilgileri paketleme girdisine alınmadı.
