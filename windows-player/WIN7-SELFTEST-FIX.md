# Windows 7 self-test komutu ve GUI hata düzeltmesi

23 Ekim 2026. Kullanıcı gerçek Windows 7 Enterprise SP1 x64 bilgisayarda
kurulumun ve GUI açılışının başarılı olduğunu bildirdi. Bu, henüz self-testin
veya bütün Player işlevlerinin Win7 üzerinde geçtiği anlamına gelmez.

## Mevcut EXE ile tam doğru komut

`bootstrap.py` içindeki `--self-test` bir çıktı dosyası yolu gerektirir.
`frozen_smoke.py` ayrıca çıktı dosyasının üst dizininin `xras-package8-` ile
başlamasını şart koşar. Tek başına `--self-test` geçersizdir.

Varsayılan kurulum konumu için **Komut İstemi'nde (cmd.exe)** aşağıdaki satırları
ayrı ayrı çalıştırın. Bunlar PowerShell komutları değildir:

```bat
set "XRAS_TEST_DIR=%TEMP%\xras-package8-win7-%RANDOM%-%RANDOM%"
mkdir "%XRAS_TEST_DIR%"
start "" /wait "%LOCALAPPDATA%\Programs\XRAS Player (Test)\XRASPlayer.exe" --self-test "%XRAS_TEST_DIR%\smoke.json"
echo ExitCode=%ERRORLEVEL%
type "%XRAS_TEST_DIR%\smoke.json"
```

Özel kurulum dizini seçtiyseniz yalnız EXE yolunu gerçek konumuyla değiştirin.
Bu doğru komut önceki EXE ile de çalışır; önce yeniden kurulum şart değildir.
`start /wait`, konsolsuz GUI programının bitmesini bekler. Beklenen çıkış kodu
0 ve JSON içindeki bütün kontrollerin PASS olmasıdır. Kod 1 test başarısızlığı;
kod 2 kullanım/çıktı yolu sorunudur. JSON oluşmaması veya bir FAIL bulunması
başarısız sonuçtur. Yeni ve benzersiz klasör eski bir raporun okunmasını önler.
Bu mod canlı sunucuya bağlanmaz; sentetik DPAPI verisi ve sessiz WAV kullanır.

## Hata nedeni ve kod değişikliği

İlk istisna beklenen argparse kullanım hatasıdır: çıktı yolu verilmemiş.
İkinci istisna GUI EXE'de `sys.stderr`/`sys.stdout` None olduğunda argparse'ın
mesajı bir akışa yazmaya çalışmasından kaynaklanır.

`bootstrap.py` içindeki PlayerArgumentParser mesaj yazımını güvenli yönetir:
normal konsolda stderr korunur; konsolsuz veya frozen GUI çalıştırmada kullanım
mesajı Tk penceresiyle gösterilir. GUI açılamazsa ikinci istisna üretmeden asıl
argparse çıkış kodu korunur. Komut satırı değerleri diske loglanmaz.
`--self-test OUTPUT_JSON` ve mevcut diğer seçeneklerin anlamı korunur.

`tests/test_bootstrap_arguments.py` altı regression testi içerir: None akışlar,
GUI açılamaması, doğru offline dispatch/sonuç kodu, stderr, konsolsuz yardım ve
frozen dummy stream durumu. Normal Player açılışı ve self-test birbirine karışmaz.

## Son paket ve doğrulama

```text
dist/player/experimental-legacy-pyinstaller-x64/0.13.0/win7-selftest-gui-fix-20261023/XRASPlayer-EXPERIMENTAL-Win7-TEST-x64.exe
```

Bu yeni paket imzasız ve deneysel TEST kimliklidir; eski paketlerin üzerine
derlenmedi. Aynı TEST kimliği kullanıldığı için önce çalışan TEST Player'ı tray
Exit ile kapatın. Mevcut TEST kurulumuna kurulabilir; canlı Player'a veya cihaz
ayarlarına müdahale edilmedi.

- Python 3.8.10 x64 tam suite: **164/164 OK**, exit 0.
- Python 3.8.10 x86 tam suite (Windows 11 WOW64): **164/164 OK**, exit 0.
- Modern Python 3.12.10 x64 tam suite: **164/164 OK**, exit 0.
- Son x64 TEST installer: kurulum, frozen Tk/SSL/DPAPI/MCI, doğru self-test
  çağrısı, process restart, repair, uninstall ve reinstall kabulü geçti.
- Son derlenmiş GUI EXE: argümansız `--self-test` mesaj penceresi + exit 2;
  `--help` mesaj penceresi + exit 0 olarak ayrıca doğrulandı.

Kanıtlar `.cache/win7-selftest-final-{x64,x86,modern}/` ve build dizinindeki
`installer-test-results.json`, `cli-test-results.json`, `smoke-*.json` içindedir.
Yerel test hostu Windows 11 build 26200; yeni EXE gerçek Win7'de henüz denenmedi.

Yerel CLI probunda eski Tcl 8.6.9'un Türkçe build yolundan doğrudan açılışta
init.tcl bulamaması da görüldü. Aynı payload owned geçici kurulum dizinine
kopyalanınca CLI pencereleri doğrulandı; installer kabulü de bu ortamda geçti.
Dolayısıyla tüm Unicode kullanıcı/kurulum yolları için başarı iddia edilmiyor.
Fiziksel makinede GUI zaten açıldığı bildirildi; orada doğru komutun sonucu
ayrıca alınmalıdır. Tcl'nin GUI açamadığı durumda da parser artık ikincil
NoneType.write istisnası üretmez ve exit 2 döndürür.

Eski Python/OpenSSL güvenlik sınırlamaları devam ediyor; production onayı yok.
Canlı bağlantı, eşleme, commit, push veya deployment yapılmadı.
