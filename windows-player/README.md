# XRAS Windows Player — Paket 8

EXE/kurulum, ilk eşleştirme ve güncelleme doğrulama talimatları:
[packaging/README.md](packaging/README.md). Yerel test installer'ı proje kökünde
`dist/package8/modern-x64/0.8.0/test-release` altındadır. İmzasız test paketi,
Windows 7 saha kabulü veya production yayını değildir.

Panelde aktif ve ses dosyalı anonsun **Yayınla** düğmesi seçilen şube/cihazlara
normal anons gönderir. Cihaz 5 saniyede bir bekleyen olayları kontrol eder;
zamanlanmış anonslar da aynı oynatma yolunu kullanır. Her anons için ikinci MCI
motoru açılır; müzik mevcut seviyesinin %20'sine iner ve anons sonunda geri döner.
Anons sırasında sürgü/backend sesi değişirse bitişte yeni tercih uygulanır.
Anonslar yüksek öncelik, başlangıç zamanı ve sabit olay kimliği sırasıyla oynar;
başlamış anons kesilerek başka anons başlatılmaz. Güvenli süre üst sınırı 10 dakikadır.

Gün/saat ve IANA saat dilimi backend saatiyle çözülür; eski kayıtlar Europe/Istanbul
kullanır. Playlist zamanlamasında öncelik, en geç başlangıç ve sabit ID sırası
kullanılır. Bitiş belirtilmezse playlist yerel gece yarısına kadar sürer; ardından
cihazın normal atamasına veya hâlâ geçerli başka zamanlamaya dönülür. Anonslar
başlangıçtan itibaren en fazla 5 dakikada alınır; eski kaçırılmış anonslar topluca
oynatılmaz. Tekrar eden DST saatinde ilk occurrence alınır, olmayan saat atlanır.

Yeni Player prepare/start/completed ACK kullanır ve cihaz/olay durumunu DPAPI ile
atomik olarak diske kaydeder. Başlamadan önce başarısız teslimat yeniden denenebilir;
başlamış ancak tamamlanması belirsiz yayın otomatik tekrarlanmaz. Tamamlanmış yayının
ACK'i bağlantı gelince yeniden gönderilir. Başlatma izni ile fiziksel ses arasında
çökme olursa anons kaçabilir; fiziksel exactly-once garantisi verilmez.
Eski claim endpoint'i korunur. Yeni normal yayın aynı anonsun henüz alınmamış önceki normal
yayınının yerini alır. Panel retry aynı yayın kimliğini kullanır.

İndirilen müzik oturum içindeki geçici, en fazla 100 MiB önbellekte tutulur.
Ağ kopunca mevcut ve önceden indirilen parçalar son yetki kontrolünden itibaren
en fazla 5 dakika devam edebilir; zamanlamanın daha erken bitişi bu süreyi kısaltır.
Yetki yenilenmezse ses durur ve bağlantı tekrar denenir. HTTP 401/403 ortak oturumu
durdurur. Stop/Exit iki motoru kapatır ve geçici sesleri temizler. Canlı backend
ile bu Player sürümü birlikte güncellenmelidir; eski backend anons olay/claim
sözleşmesini sunmaz.

Minimum tasarım hedefi artık **Windows 7 SP1**, ardından Windows 10/11'dir.
Windows 7 üzerinde gerçek test henüz yapılmamıştır. Kapsamlı denetim, güvenlik
kararı, kaynaklar ve kontrol listesi: [WINDOWS-COMPATIBILITY.md](WINDOWS-COMPATIBILITY.md).

Ana ekran koyu XRAS renkleriyle yatay düzenlenmiştir: solda varsayılan XRAS
kapak görseli, sağda parça/sanatçı, otomatik yayın bilgisi; altta ses ve cihaz bilgisi.
Varsayılan boyut 700×510, minimum 640×510'dir; uzun metinler kısaltılır ve
başlık iki satırla sınırlıdır. Playlist seçme/değiştirme kontrolü yoktur.
Ana ekranda Play/Pause, sonraki parça veya şarkı seçimi yoktur; playback otomatik
devam eder. Kapak alanı tıklama/klavye ile playback kontrolü yapmaz.
**ACİL ANONS** gerçek backend haklarını gösterir. Aynı müşteriye yetkili Manager
veya XRAS hesabıyla giriş yapılarak 1–100 karakter yalnız bu cihazda seslendirilir.
Parola maskelidir ve yayın girişiminde alan temizlenir; diske metin/parola/token yazılmaz.
Yerel Windows PowerShell/System.Speech ve politika dilinde kurulu SAPI sesi gerekir.
Varsayılan tr-TR sesi yoksa işlem hata verir, hak kullanılmaz; otomatik yabancı dil
fallback'i veya sahte başarı yoktur. XRAS panelden en-US politikasını seçebilir.
Acil anons normal anonsu duraklatır; müzik %20 seviyeye iner ve sonunda geri döner.
Varsayılan cihaz başına takvim ayında 50 hak, Europe/Istanbul saat dilimidir.
Hak yalnız tamamlanma ACK'inde kullanılır; bekleyen rezervasyon 120 saniye hakkı tutar.
Belirsiz/başarısız yayın kalıcı hak düşürmez. Limit/saat dilimi/dil XRAS panelinden
değiştirilir; ay değişiminde yeni kullanım kovası açılır, geçmiş kullanım silinmez.

Backend URL ve maskeli cihaz anahtarı **Ayarlar** penceresindedir. Doğrula ve
Bağlan, Bağlantıyı Durdur, Windows başlangıç seçeneği ve gerçek Çıkış burada
korunur. Ayarlar'ın X düğmesi yalnızca Ayarlar'ı kapatır; ana pencerenin X'i
ana ekranı, Ayarlar'ı ve açık Acil Anons penceresini tray'e gizler.
Anahtarın açık metnini gösteren kontrol yoktur.

Personel ana ekran veya tray üzerinden playback duraklatamaz/başlatamaz.
Manual bağlantı yönetimi Ayarlar'da korunur. MCI motorunun mevcut iç işleyişi,
heartbeat, yetki/config kontrolleri, sıralı playback ve loop korunur.

Ses sürgüsü yalnızca mevcut Player oturumunun sesini değiştirir; backend'e
yazmaz. Aynı backend volume değeri tekrar gelirse yerel seçim korunur.
Backend'den farklı volume geldiğinde (mevcut yaklaşık 30 saniyelik config
kontrolünde) backend değeri önceliklidir. Yeni bağlantıda backend sesi esas alınır.
Mevcut player config şube adını sağlamadığı için **Şube bilgisi paylaşılmadı**
gösterilir; ileride config `branch_name` verirse o ad kullanılır.

Windows 7 uyumluluk/test referansı **Python 3.8.10**'dur; 3.8 hattı EOL olduğu
için canlı dağıtımda güvenlik bakımı yapılmış bir runtime ayrıca seçilmelidir.
Windows 10/11'de mevcut bakımı süren Python hattını koruyun, 3.8'e düşürmeyin.
Tkinter/Tcl-Tk 8.6 ve klasik Windows Python Launcher dahil olmalıdır.
Normal kullanıcı başlatması için **launch.vbs** dosyasına çift tıklayın:
Windows 7'de `pyw -3.8`, Windows 10/11'de `pyw -3` ile konsolsuz açılır.
Harici pip bağımlılığı yoktur; requirements.txt bu stdlib politikasını belirtir.
Geliştirme için **start.cmd** veya `py -3 player.py --debug` kullanılabilir.
Debug modunda beklenmedik hatanın stack konumları konsolda görünür; exception
değerleri, cihaz anahtarları ve secret'lar yazdırılmaz.

**X** pencereyi sistem tepsisine gizler; müzik ve heartbeat devam eder.
Simgeye çift tıklayın veya sağ tıklayıp **Player'ı Göster** seçin.
Tray menüsü: XRAS - PLAYER başlığı, Player'ı Göster, Acil Anons ve Çıkış.
Acil Anons seçeneği aynı çalışan yayın penceresini açar.
**Çıkış** (tray menüsünde veya pencerede) gerçek kapanıştır.
Tray oluşturulamazsa başlangıç açık hata verir; çalışan uygulamada tray erişilemezse
X pencereyi gizlemez. Explorer yeniden başlatıldığında simge yeniden eklenir.
Simge şimdilik Windows'un standart uygulama simgesidir.

**Windows oturum açılışında başlat** kutusu mevcut kullanıcının
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run\XRASWindowsPlayer`
kaydını açar/kapatır. Yönetici izni gerekmez. Kayıt, kullanılan Python'un
`pythonw.exe` yolu ve Player'ın tam yolunu içerir; cihaz anahtarı içermez.
Bu seçenek varsayılan olarak kapalıdır; kurulum klasörünü/Python'u taşırsanız
kutuyu yeniden işaretleyerek kaydı güncelleyin. Windows Startup Apps ayarı da
başlangıcı devre dışı bırakabilir. Sistem servisi değildir; kullanıcı oturumuyla çalışır.

Aynı Windows oturumunda ikinci Player başlatması mevcut pencereyi açar ve
kendisini kapatır. Mutex çıkışta serbest bırakılır; bekleyen worker'lar varken
ikinci oynatıcı açılamaz. Farklı Windows oturumları birbirinden bağımsızdır.

**Ayarlar** bölümünde backend adresini (örn. `http://localhost:8000`) ve panelde üretilen cihaz
anahtarını girip **Doğrula ve Bağlan** düğmesine basın. Cihaz panelde aktif,
müşteri ve atanmış şube aktif olmalıdır. `/api` son eki de kabul edilir.
Uzak bağlantılar için HTTPS adresi kullanın.
HTTPS minimum TLS 1.2, sertifika ve hostname doğrulaması kullanır; redirect veya
HTTP fallback yapmaz. Sertifika/TLS hataları açık bir mesajla gösterilir. Kök
sertifikaları ve runtime/OpenSSL güncelliği ayrıca sağlanmalıdır. SSLKEYLOGFILE
ortam değişkeni Player TLS oturum sırlarının loglanmasını açamaz.

Config doğrulanınca kurulum `%LOCALAPPDATA%\XRASPlayer\settings.json` dosyasına
kaydedilir. Anahtar Windows DPAPI ile mevcut Windows kullanıcısına bağlı olarak
şifrelenir. Anahtar loglanmaz. Sonraki açılışta otomatik bağlantı denenir.
İlk heartbeat hemen, sonrakiler 30 saniyede bir gönderilir; IP ve uygulama
sürümü bildirilir. Ağ hataları tekrar denenir; 401/403 bağlantıyı durdurur.
Anahtar yenilendiyse yeni anahtarı girip tekrar bağlanın.

Bağlantı doğrulandıktan sonra Player `/api/player/playlist` ile atanmış aktif
playlist'i alır. Dosyalı parçaları sırayla `X-Device-Key` başlığıyla mevcut
`/api/audio/track/{id}` endpoint'inden geçici klasöre indirir. İlk uygun parça
otomatik çalar; bitince sıradakine geçer ve liste sonunda başa döner.
Her parça sonrası yerel geçici dosya temizlenir; kalıcı/offline cache yoktur.
Metadata'daki harici URL'lere anahtar gönderilmez.

Windows MCI ses motoru kullanılır; MP3 ve WAV bu makinede gerçek motorla
doğrulanmıştır. M4A/OGG/AAC desteği Windows codec kurulumuna bağlıdır;
oynatılamayan parçalar atlanır. Config'deki 0–100 ses seviyesi uygulanır.
Çalma sırasında config yaklaşık 30 saniyede bir kontrol edilir; playlist
değişince yeni atama alınır. Playlist içeriği her liste döngüsünde yenilenir.
Pasif/atanmamış playlist'te çalma başlamaz. 401/403 müziği ve oturumu durdurur.
Geçici ağ hatasında indirilen parça tamamlanabilir; yeni indirmeler tekrar
denenir. Hiç uygun parça yoksa 30 saniye beklenir. Heartbeat ayrı worker'dadır.
Download timeout 30 saniyedir; bekleyen ağ isteğinin sonlanması zaman alabilir.

Gerçek deneme: Web panelinde cihazın kendi müşterisine ait, dosyalı parçalar
içeren aktif playlist'i cihaz düzenleme ekranından atayın; müşteri, şube ve
cihaz aktif olsun. `launch.vbs` ile Player'ı açıp **Doğrula ve Bağlan** seçin.
"Çalıyor" satırını, duyulan sesi, parça geçişini ve liste döngüsünü kontrol edin.
Windows ses çıkışının açık olduğundan emin olun. X ile gizlediğinizde müzik ve
heartbeat devam etmelidir. Gerçek Çıkış veya Bağlantıyı Durdur müziği keser.
Eski sürüm Player pencerelerini Stage 3'ü başlatmadan önce kapatın.

**Bağlantıyı Durdur** çalan sesi ağ isteğinin bitmesini beklemeden kapatır ve
çalınan geçici dosyayı temizler. Backend adresi/anahtar alanları hemen açılır;
yeni bilgileri girip **Doğrula ve Bağlan** ile başka cihaza bağlanabilirsiniz.
Eski bağlantının bekleyen HTTP isteği timeout'a kadar arka planda kalabilir;
gecikmiş yanıtları yeni oturumu veya kayıtlı anahtarı değiştiremez. Açılışta
kayıtlı kurulumla otomatik bağlantı davranışı korunur.

Gerçek Çıkış önce sesi kapatır, heartbeat bekleyişini uyandırır ve tüm eski/yeni
oturumlara durdurma sinyali gönderir. Mevcut HTTP isteği varsa sonlanmasını bekler;
bu sırada yeni heartbeat/playlist isteği başlatılmaz. Worker'lar geçici klasörlerini
temizleyip bitince join edilir, tray ve tek örnek kilidi kaldırılır. Çıkış tamamlanana
kadar süreç görünebilir (config/heartbeat 10 saniye, audio okuması 30 saniye timeout).
Timeout her ağ işlemi/okuması içindir; yavaş sunucu veya Windows ses motoru
cevabı kapanışı uzatabilir. Thread'ler zorla öldürülmez.

Normal/zamanlanmış anons, yerel acil TTS anonsu ve EXE/Inno Setup kurulum altyapısı
vardır. Shuffle, restart sonrası müzik resume, Windows servisi ve MSI henüz yoktur.
Bağlantıyı durdurmak heartbeat'i keser; panelde offline durumunun görünmesi
backend'in mevcut 120 saniyelik eşiğine ve panel yenilemesine bağlıdır.

Testler (bu klasörde): `py -3 -m unittest discover -s tests -v`
Windows 7 ortamında aynı komutu `py -3.8` ile çalıştırın.
Syntax: `py -3 -m py_compile player.py playback.py desktop.py ui.py errors.py compatibility.py check_https.py`
Testler yerel sahte HTTP sunucusu kullanır; gerçek XRAS kayıtlarını değiştirmez.
Başlangıç kaydı testleri sahte registry kullanır; testler otomatik başlangıcı açmaz.
Stage 3 native mutex testi geçici, rastgele adlı gerçek Windows kernel nesneleri
kullanır. Tray callback/lifecycle testleri Tk ve Windows API nesnelerini taklit eder;
gerçek Explorer/Tk/tray ve oturum açılışı aşağıdaki manuel kontrolleri gerektirir.

Stage 3 gerçek Windows kontrolü:
1. `launch.vbs` açın; terminal görünmemeli, kayıtlı kurulum auto-connect yapmalı.
2. MP3 çalarken X'e basın; ses ve panel heartbeat'i en az 60 saniye devam etmeli.
3. Tray çift tık ve sağ tık Aç ile pencereyi geri getirin.
4. Player görünürken ve tray'deyken tekrar `launch.vbs` açın; tek süreç/pencere olmalı.
5. Başlangıç kutusunu açın, oturumu kapatıp açın; tek Player ve auto-connect beklenir.
   Kutuyu kapatıp tekrar oturum açın; Player başlamamalı.
6. Tray Çıkış ile ses hemen kesilmeli, tray kaybolmalı; ağ timeout'u sonrası süreç
   kapanmalı ve `%TEMP%\xras-audio-*` içindeki bu oturumun klasörü temizlenmeli.
   Player'ı yeniden açın; kilit kalmamalı. Backend yokken de Çıkış'ı deneyin.
7. Manual stop, başka cihaz anahtarıyla bağlanma, yanlış anahtar 401 mesajı,
   playlist sırası/döngüsü ve volume davranışlarını tekrar kontrol edin.
8. Ana ekran/kapak tıklaması, Space veya Enter playback'i durdurmamalı.
   Yerel ses sürgüsünü ve panelden değişen volume'un yeniden uygulanmasını
   kontrol edin. Tray'e gizleme, Ayarlar Manual Stop ve gerçek Çıkış'ı deneyin.
9. Minimum boyutta ve Windows ekran ölçeğinde kontroller kırpılmamalı. Ana ekranda
   URL/anahtar bulunmamalı; Ayarlar'da anahtar daima maskeli olmalı. Acil Anons
   ana ekran ve tray'den açılmalı, sayaç 100'ü aşmamalı; yetki/hak/ses gereksinimleri
   sağlanınca yalnız bu cihazda yayınlanmalı. Ayarlar ve Anons açıkken ana pencereyi X ile tray'e gizleyin.

## Paket 7: Acil anons, haklar ve tamamlanma onayı

Acil Anons ekranında 1–100 karakter metin, yetkili XRAS/aynı müşterinin yönetici
hesabı ve parola gerekir. Yayın yalnız bağlı cihazda oynar. Parola alanı gönderimde
temizlenir; metin, parola ve personel token'ı kalıcı durum kaydına yazılmaz.
Windows PowerShell/.NET System.Speech çevrimdışı WAV üretir. Politikanın diline
ait etkin masaüstü sesi kurulu olmalıdır (`tr-TR` veya `en-US`); dil eksikse başka
dile geçilmez ve hak kullanılmaz. Windows 7 SP1'de de bu gereksinim geçerlidir.

Varsayılan hak cihaz başına takvim ayında 50'dir; saat dilimi Europe/Istanbul'dur.
XRAS panelde Acil haklar ile limit/dil/saat dilimi/aktivasyonu değiştirir;
yönetici kendi cihazının haklarını görür. Rezervasyon 120 saniye hakkı tutar;
yalnız tamamlanma ACK'i kullanımı artırır. Başlatılmış fakat crash/Stop nedeniyle
belirsiz kalan ses otomatik tekrar oynatılmaz ve tamamlanmış sayılmaz. Geç gelen
ACK ilk rezervasyon ayına yazılır; limit dolmuşsa `completed_unbilled` olur.

Acil anons normal anonsu geçici duraklatır, müziği %20 seviyesine indirir;
sonunda normal anons ve güncel müzik seviyesi geri gelir. WAV en fazla 60 saniye,
oynatma en fazla 65 saniyedir. Cihaz yetkisi yaklaşık 5 saniyede kontrol edilir;
ağ kesintisinde anlık iptal öğrenilemez. Stop/Exit bütün motorları kapatır.

Normal anonslar yeni Player'da prepare/start/completed protokolü kullanır.
DPAPI ile korunan yerel kayıt yalnız olay kimlikleri ve aşamalar içerir.
Tamamlanma ACK'i kaybolursa heartbeat/restart yalnız onayı tekrar gönderir;
ses tekrar çalınmaz. Eski Player claim protokolü korunur. Fiziksel hoparlör
çıkışının exactly-once garantisi yoktur. İki Player aynı cihazı eşzamanlı
kullanırsa yerel durum dosyası süreçler arası ortak bir kilit değildir;
cihaz başına tek Player çalıştırılmalıdır.

Panelde heartbeat bağlantıyı, playback/audio_source motor durumunu gösterir;
hoparlör sesinin duyulduğunu kanıtlamaz. Aynı panel ses değerinin tekrar
gönderilmesi yeni volume_revision üretir ve yerel slider tercihini yeniler.
Paket 7 kabul sonuçları ve saha sınırları: `../PRODUCTION-PACKAGE7.md`.
