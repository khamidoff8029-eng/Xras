# XRAS müzik kontrolü

**Güncel sonuç:** Devam çalışmasında Windows Player 170/170, backend 389 test ve 355 alt test, frontend 28 senaryo/kontrol grubu başarılı oldu. Önceki 16 Player hata kaydının sandbox erişiminden kaynaklandığı aynı kaynaklarla karşılaştırılarak doğrulandı. Beş ayrı müzik kontrol hatası regresyon testleriyle düzeltilmiştir. Ayrıntılar ve yeniden çalıştırma komutları: [MUSIC-CONTROL-VALIDATION.md](MUSIC-CONTROL-VALIDATION.md). Aşağıdaki ilk koşu sonuçları tarihçe olarak korunmuştur.

Yerel geliştirme ve doğrulama raporu — 23 Ekim 2026.

XRAS ve manager rollerinin kullandığı Cihazlar ekranına ortak `MusicControl` bileşeni eklendi. Liste adı, şarkı/sanatçı, sıradaki parça, gerçek Player sesi, çevrimiçi durumu ve komut sonucu gösterilir. Çal, duraklat, önceki, sonraki ve ses komutları desteklenir. Manager erişimi mevcut backend müşteri kapsamından geçer. Player uçları mevcut Device Key doğrulamasını kullanır.

Komut protokolü:

- `POST /api/devices/{id}/music`: yetkili panel komutu. Cihaz başına atomik olarak tek bekleyen komut; eşzamanlı ikinci komut 409 alır. Pasif, çevrimdışı veya yeni kontrol protokolünü bildirmeyen Player reddedilir. İşlem mevcut audit mekanizmasına yazılır.
- `GET /api/player/music-command`: Player komutu uygulamadan önce MongoDB üzerinde teslim alır. Aynı komut tekrar teslim edilmez.
- `POST /api/player/music-command/{id}/ack`: uygulandı/başarısız sonucu. ACK tekrarı ses revizyonunu ikinci kez artırmaz. Önceki/sonraki ACK'i yeni parça başladıktan sonra gönderilir.
- Komutun ömrü 60 saniyedir. Yanıt kaybı veya Player kapanması sonucu kesinleştirilemiyorsa panel bunu açıkça gösterir; parça atlama komutu yeniden oynatılmaz. Bu protokol en fazla bir kez teslim sağlar; ağ veya süreç kaybında mutlaka uygulama garantisi vermez.
- Player döngüsü 5 saniye, panel telemetri yenilemesi mevcut 10 saniyedir. Ağ gecikmesi ayrıca eklenir. Offline eşiği mevcut backend ayarına bağlıdır.
- Player listeyi aldığı sırayla kullanır; önceki ilk parçadan son parçaya döner. Yeni bir shuffle sırası üretilmez. Mevcut backend sırası ve anons ses kısma/çalma mekanizmaları korunur.
- Uygulandığı onaylanan ses komutu cihazın kalıcı ses değerine ve ses revizyonuna yazılır.
- Gecikmiş ses ACK'i daha yeni bir panel ses revizyonunu ezemez. Komutun online kontrolü mevcut `DEVICE_OFFLINE_SECONDS` ayarıyla aynı eşiği kullanır.

Doğrulama:

- Backend müzik kontrolü, ses korumaları, roller ve Paket 13 operasyonları: birlikte 60 test geçti. Sonradan eklenen HTTP kimlik/yabancı müşteri/Device Key testi dahil müzik kontrol dosyasının 4 testi ayrıca geçti.
- Seçili Player komut, sıra, indirme ve kontrol testleri: 24 test geçti.
- Son tam Windows Player koşusu: 168 test; 1 failure ve 15 error. Hatalar bu oturumda Tcl/Tk init.tcl, MCI kod 277, DPAPI kod 2 ve Windows seslendirme erişimiyle ilgili. Ayrıntılar `.cache/music-player-tests.log` dosyasında. Bu koşu tamamen başarılı değildir.
- Host: Windows 11, build 26200; Python 3.12.10. Değişen Player kaynakları Python 3.8 sözdizimi kontrolünden geçti. Yeni Windows API'si eklenmedi. Gerçek Windows 7 SP1/Python 3.8 ve Windows 10 cihaz kabul testi yapılmadı.
- Frontend üretim derlemesi başarılı. Derleme doğrulaması gerçek servis yerine `https://xras-build-validation.invalid` adresiyle yapıldı; bu çıktı canlıya dağıtılmamalıdır.
- `git diff --check` geçti.

Mevcut çalışma dosyaları korundu; reset/stash veya müşteri verisi işlemi yapılmadı. Canlı Render dağıtımı, GitHub yayını ve imzalı Player kurulum paketi hazırlanmadı. Yayında backend ve panel önce, güncel Player sonra kurulmalıdır; eski Player için panel güncelleme gerektiğini gösterir. Win7/10/11 üzerinde gerçek medya, iki panelden eşzamanlı kontrol, internet kesintisi ve anonsla birlikte kullanım kabul testi yayın öncesinde tamamlanmalıdır.

İstek metni “Aynı cihaz iki” ifadesinde kesildiğinden devamındaki kullanıcı deneyimi maddeleri bu raporun kapsamında doğrulanamamıştır.
