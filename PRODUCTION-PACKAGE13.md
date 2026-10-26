# Paket 13 — operasyon ve yayın güvenilirliği

## Mimari ve veri geçişi

- Mevcut JWT, Xras/Manager, Device Key ve aktif müşteri/şube kontrolleri korunur.
- Yeni `/api/operations/status` readiness kontrolleri, tenant kapsamındaki cihaz
  kesintileri, oynatma hataları ve anons başarısızlıklarını döndürür. Sağlık bilgisi
  booleandır; bağlantı, token veya provider ayrıntısı içermez.
- Bildirimler panel içindedir. Arka planda servis, e-posta/SMS veya kapalı panel
  için push bildirimi eklenmedi. Gözlem uçları kayıtları değiştirip replay yapmaz.
- Dashboard 15, cihaz/anons görünümü 10 saniyede güncellenir. Gizli sekmeler
  duraklatılır, istekler çakışmaz, oturum değişikliği/unmount isteği iptal eder.
  Hatalarda eski değerler korunur ama güncel gibi gösterilmez.
- `audit_events` ve `publication_targets` ek koleksiyonlardır; indeks kurulumu sırasında
  oluşur. Startup yalnız ek non-unique sorgu indekslerini sağlar; migration/TTL/worker yoktur; geçmiş kayıtlar dönüştürülmez.
  Manuel hedefler mevcut müşteri transaction'ında idempotent olarak snapshot alınır.
  Müşteri silme bu snapshot'ları da mevcut transaction'ında temizler; denetim geçmişi korunur.
- Geçmiş manuel yayınların hedef snapshot'ı yoktur. Legacy claim'de tamamlanma
  ACK'i olmadığı için sonuç **belirsiz** gösterilir; başarı uydurulmaz. Zamanlanmış
  yayınlarda mevcut cihaz prepare/ACK kayıtları gösterilir; hiç bağlanmayan cihazların
  geçmiş zamanlanmış yayınları için geriye dönük teslimat kanıtı oluşturulmaz.

## Yayın ve retry

- Yeni Player prepare isteğini indirmeden önce yapar. İndirme hatası artık
  başlamadan başarısız ACK olarak kaydedilir. Ses start izninden sonra başlar.
- Her device/event için en fazla üç prepare denemesi; ilk/ikinci başarısızlıkta
  5/15 saniye bekleme. Aynı attempt tekrarları sayacı veya hold süresini yenilemez.
  Üçüncü hata terminal failed olur. Mevcut 5 dakikalık olay penceresi korunur.
- Başlamış/failed/uncertain/completed olaylar yeniden hazırlanmaz. Başlamış
  olayda 12 dakika ACK yoksa görünüm belirsizdir; kayıt değiştirilmez. Geç ACK
  mevcut kurallarla kabul edilir. Fiziksel sesin exactly-once garantisi yoktur.
- Eski Player protokolü korunur ancak indirme prepare'den önceyse indirme
  başarısızlıkları teslimat kaydı oluşturmaz. Eksiksiz izleme için yeni Player gerekir.
- Acil anons quota, rezervasyon ve ses davranışı değiştirilmedi.

### Yayın talebinin kalıcı kimliği

- Panel ilk göndermeden önce request ID'yi backend/kullanıcı/tenant/anons kapsamında localStorage'a yazar.
  Pending kimlik sayfa yenileme ve timeout sonrası korunur; kendiliğinden gönderim yapılmaz. Depolama hatasında gönderim yapılmaz.
  Başarı onayı sonrası kullanıcının sonraki Yayınla tıklaması bilinçli yeni request ID oluşturur. Kimlik kayıtlarında token/içerik yoktur.
- Backend mevcut müşteri transaction kilidi altında `publication_targets._id` = tenant/request hash ile tek yayın kaydını tutar.
  Aynı request farklı anonsa bağlanamaz (409); farklı tenant aynı request ID'yi bağımsız kullanabilir.
  Eski bir request araya yeni yayın girdikten sonra tekrar gelirse eski sonucu döndürür, aktif yayını veya 5 dakikalık pencereyi değiştirmez.
  Eski Paket 13 snapshot kimlikleri migration olmadan indeksli _id okumasıyla tanınır. İlave indeks gerekmez.
  Yeni manuel yayın transaction dışında oluşturulmaz (503); production readiness zaten transaction desteği gerektirir.
  Dağıtımda mevcut 13 indeks korunur: audit tenant/global geçmiş + pending + arşiv inceleme; hedef tenant/anons/global zaman + arşiv inceleme;
  teslimat tenant/event/device + tenant/anons geçmiş + tenant/global zaman. Bunlar ilgili filtre/sort yollarını destekler; gerçek kullanım explain ile doğrulanmalıdır.
  _id eşsizliği için ikinci unique indeks gerekmez. İndeks build süresi, boş alan ve Atlas Free toplam veri/indeks kapasitesi canlıda ölçülmedi.
- 30 günlük hedef arşivleme incelemesi cihaz hedef ayrıntılarına ilişkindir. Request kimliği, tenant, anons, event ve ilk yayın zamanı
  idempotency kaydı olarak korunmalıdır; snapshot belgesini silmek veya ona TTL eklemek eski isteğin tekrar yayınlanmasına yol açabilir.
  Başka istemcinin farklı request ID ile gönderdiği talep ayrı yayın sayılır. Tarayıcı depolamasının kullanıcı tarafından silinmesi veya
  farklı istemciler arasında aynı niyetin farklı ID'lerle gönderilmesi exactly-once garantisi kapsamında değildir.
- Compact telemetry ses onayı/revizyonu, oynatma durumu/kaynağı ve parça bilgisini de taşır. Legacy Player'da eksik alanlar uydurulmaz.

## Denetim kayıtları

- Müşteri, yönetici, şube, cihaz/key/policy, müzik yükleme/silme, playlist,
  anons/yayın ve zamanlama yönetim işlemleri kayıt altına alınır.
- Yalnız actor ID/role, tenant, action, resource ID/type, sonuç ve zaman yazılır.
  İstek/yanıt gövdeleri, parola, token, Device Key, URI ve anons metni kaydedilmez.
- İlgili endpoint'in mevcut transaction'ına katılır; transaction dışı uçlarda
  önce pending intent yazılır. Intent başarısızsa işlem uygulanmaz. Finalizasyon
  başarısızsa uygulanmış işlemi geri alınmış gibi raporlamaz: pending kayıt kalır,
  bir dakika sonra panelde uyarı oluşur. İnceleme ve retention operatör kararıdır.
- `/api/operations/audit` tenant ile filtrelenir, max 100 satır; GET/Player polling
  audit üretmez. Müşteri silme başarı kaydı cascade ile aynı transaction içindedir.

## Yayın öncesi riskler ve kontrol

1. Yedek ve rollback artifact'lerini koruyun. Rollback yeni koleksiyonları ve
   indeksleri geri almaz. Paket 13 startup'ta 13 non-unique, non-TTL sorgu indeksi sağlar.
2. Büyük filoda gözlem 500 cihaz/100 teslimat/20 son manuel yayın ile sınırlı ve
   eksik kapsam açıkça bildirilir. Liste/teslimat sayfalaması korunur. Gerçek
   yük ölçümü olmadan hız/kapasite veya bildirim gecikmesi garantisi verilmez.
3. Deploy öncesi operatör değerlendirmesinde audit için tenant/created_at,
   hedefler için tenant/announcement/sent_at ve teslimat için tenant/ack_at sorgu
   indekslerini explain ile inceleyin. Canlı indeks/TTL bu geliştirmede oluşturulmadı.
4. Audit başarılı/başarısız kayıtları 180 gün, manuel hedef snapshot'ları 30 gün sonra arşivleme incelemesine adaydır.
   `retention_review_at` yalnız yeni kayıtlara yazılır. Pending/belirsiz audit sonuçları otomatik arşiv adayı değildir.
   XRAS-only `GET /api/operations/retention` salt okunur aday sayısı verir; eski kayıtlar da tarih üzerinden değerlendirilir.
   TTL veya otomatik silme yoktur. Arşivi doğrulamadan hiçbir kayıt silinmemelidir; tarih eksikse korunur.
   İndeksler veri silmez ve unique kurallarını değiştirmez; indeks oluşturma I/O, disk ve Free Atlas kapasitesi tüketir.
   Yedek, boş alan ve explain kontrolüyle düşük trafik saatinde dağıtılmalı; isim çatışması logları incelenmelidir.
5. Yeni backend ve Player'ı kontrollü kabulden geçirin: indirme kesintisi,
   ACK kaybı, reconnect, yetki iptali, anons zamanlaması, uyku/yeniden başlatma.
   Windows 7 SP1/10/11 gerçek cihaz testleri ve signed installer ayrıca gerekir.
   Player runtime değişikliği Python 3.8 sözdizimine uygundur; bu Win7 kabulü değildir.
6. Dağıtım sırası: yedek ve kapasite/indeks kontrolü, backend ve readiness kontrolü, frontend, ardından kontrollü Player kabulü.
   Backend geri dönüşünden önce eski frontend'i geri alın; yeni telemetry ucu eski backend'de yoktur.

## Güvenli yerel doğrulama

- Denetim, iş işlemini yeniden çalıştırmaz. PATCH'in gizli alan içermeyen istenen son değerleri veya anons yüklemesinin eşsiz dosya yolu fresh read ile doğrulanırsa timeout'a rağmen başarı kaydedilir;
  diğer belirsiz 5xx/transport sonuçları `uncertain` kalır. HTTP davranışı korunur; istemcilerin yeni bir isteği yeniden göndermesine genel exactly-once garantisi verilmez.
- Dashboard yalnız görünen altı cihazı indirir. Cihaz yönetimi ilk açılışta ve 60 saniyede tam listeyi korur;
  aralarda 500 ID'lik en fazla iki eşzamanlı, salt okunur telemetry batch'i kullanır. Manuel yenileme/yönetim işlemi tam listeyi hemen yeniler.
  Yeni cihaz ve isim/atama değişiklikleri en geç bir sonraki tam yenilemede görünür; heartbeat durumu 10 saniyelik polling'de güncellenir.
- Operasyon sorgusu son 20 yayının teslimat sayımını tek tenant/event/device kapsamlı aggregation ile yapar.
  Yerel 5.000 cihaz, 20 yayın, 10 eşzamanlı gözlem testi query sayısı sınırını doğrular; canlı kapasite ölçümü değildir.

- Backend unittest discovery: dotenv kapalı, sentetik değişkenler, real-Mongo
  opt-in'leri kaldırılmış. Gerçek startup/storage/Atlas kullanılmaz.
- Frontend build ve `check-package13-browser.py frontend/build`: bütün API'ler
  sentetiktir; sağlık düşüşü, kesinti/toparlanma, offline cihaz, audit ve ACK
  durumları Xras/Manager için kontrol edilir.
- Player tüm unittest'leri normal Windows erişiminde çalıştırılır. Native audio,
  Tk, DPAPI ve SAPI sandbox içinde başarısız olabilir; sandbox hatası saha kabulü
  veya ürün arızası gibi raporlanmamalıdır.
