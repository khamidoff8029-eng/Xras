# XRAS Contabo canlıya geçiş kontrol listesi

Bu liste 21 Kasım 2026 tarihinde yapılan salt okunur incelemeleri ve izole testleri kaydeder. Hiçbir madde tek başına canlıya geçiş onayı değildir. Gerçek dosya aktarımı, veritabanı değişiklikleri ve canlı yayın için ayrıca açık kullanıcı onayı gerekir.

## Veritabanı ve yedek

- [x] Contabo MongoDB 8 konteynerinde yetkilendirme ve `rs0` replica set etkin; `hello` birincil ve session desteği gösteriyor. MongoDB için dışa yayımlanmış port görülmedi.
- [x] Mevcut yönetici olmayan tek MongoDB hesabı, sunucudaki uygulama parolası ile doğrulandı; kendi veritabanındaki `readWrite` rolünün okuma, yazma, silme ve indeks oluşturma yetkileri görüldü. Bu yalnızca rol metaverisi incelemesidir; gerçek backend yapılandırmasının bu hesap ve doğru veritabanını kullandığı henüz kanıtlanmadı.
- [x] Önceki provada eski Atlas arşivi ağsız, geçici MongoDB'ye salt okunur kaynaktan yüklendi; 18 koleksiyonda 165 belge görüldü ve arşiv değişmedi. Canlı verilerle karşılaştırma, kullanıcı/rol kurtarma veya en yeni günlük arşivin geri yüklenmesi yapılmadı.
- [x] Cron servisi etkin; günlük yedekleme için cron kaydı var. Son günlük arşivin gzip bütünlüğü doğrulandı. Günlük arşiv, mevcut betiğin son değişikliğinden önceye ait ve cron günlüğü bulunmadı: zamanlanmış görevin başarıyla çalıştığı henüz kanıtlanmadı.
- [ ] Yeni zamanlanmış görevin gerçekten çalışmasını ve geri yüklenebilir güncel yedek üretmesini izleyin. Betikte gzip kontrolü ve yedi günlük saklama ifadesi var; statik incelemede SHA-256 üretimi, sunucu dışı kopyalama, restore testi veya süreç kilidi görülmedi. Bunları tasarlayıp denetleyin; mevcut yedeklere dokunmayın.
- [ ] Güncel tutarlı veritabanı ve yerel ses yedeklerini ayrı sunucuda şifreli saklayın, izole geri yükleme ve kayıt/ses uzlaştırması yapın. 165 sayısının güncel canlı envanteri temsil ettiği varsayılmamalı.

## Player cihazlarının geçişi

- [ ] Yeni alan adı, gerçek HTTPS sertifikası ve Windows 7 SP1 / 10 / 11 istemci sertifika zinciri doğrulansın. Yeni Player ilk eşleştirmede boş adres gösterir; kayıtlı cihazların adresi kendiliğinden değişmez.
- [ ] Kullanılacak Player sürümlerini ve şube/cihaz API sözleşmesini doğrulayın. Render'daki cihazların kimlikleri, yetkileri ve anahtarlarının Contabo'daki tutarlı veriyle eşleştiğini gerçek veri aktarımı için açık onaydan sonra sınayın. Anahtarları rapora veya düz metin dosyalarına koymayın.
- [ ] İzole cihazda önce yeni HTTPS adresi ve cihaz anahtarıyla `config`, müzik ve anonsları doğrulayın. Mevcut Player ayarlarındaki bağlantı, bağlantı durdurularak değiştirilebilir; yeni ayarlar başarılı bağlantı doğrulamasından sonra kaydedilir. 401/403 çevrimdışı yetkiyi de iptal edebileceğinden üretim cihazlarında yanlış anahtarla deneme yapmayın.
- [ ] Onaylı pilot grupta kontrollü taşıma, kullanıcı müdahalesi ve bağlantı testi planlayın. Mevcut Player eski adreste çalışırken otomatik veya toplu adres değişikliği yapılmaz; güncelleme kurulumları da otomatik başlatılmaz.
- [ ] Geri dönüşte eski adresin kullanılabilirliği, cihaz yetkileri ve eski sisteme aktarılmamış yeni yazmaların nasıl korunacağı önceden kanıtlanmalı. İki ortamın aynı anda bağımsız yazması tutarsızlığa yol açabilir; kesim noktası ve uzlaştırma planı onaylanmalı.

## Backend, panel, Caddy ve yayın

- [x] Sentetik ortamda backend/web imajları derlendi, Compose yapılandırması doğrulandı ve Caddy'nin API ile SPA yönlendirmesi dışa port açmayan ağda sınandı. Yerel ses kipi sağlayıcı anahtarı olmadan ve ağsız test edildi.
- [ ] Gerçek alan adını, DNS ve sertifika yenilemeyi; HTTPS origin ve CORS eşleşmesini; 80/443 güvenlik duvarı erişimini ve sertifikaları doğrulayın. `.invalid` test adreslerini üretimde kullanmayın.
- [ ] Üretim Mongo URI'sinin Contabo'daki doğru kullanıcı ve replica set'e bağlandığını güvenli ve yetkili bir ortamda doğrulayın; Compose mevcut URI'yi dışarıdan alır ve veritabanı kurmaz. Uygulama başlangıcının indeks veya ilk yönetici oluşturabileceğini dikkate alın; gerçek backend'i onaysız başlatmayın.
- [ ] Eski sağlayıcı kodu geriye dönük çalışma kipi olarak depoda durur; Contabo Compose yerel kipi kullanır. AI TTS/anons, müşteri izolasyonu, büyük dosya performansı ve Windows cihaz kabulünü tamamlayın. Orijinal müzikleri sadece ayrı onay ve insan denetimli eşleştirmeyle aktarın.
- [ ] Docker imaj sürümlerini sabitleme ve güncelleme, disk kapasitesi/izleme, güvenli sır yönetimi, sistem güncellemeleri ve sunucu dışı yedekleri gözden geçirin.
- [ ] Kullanıcı geçişi ve gerçek dosya/veritabanı işlemleri onaylanana ve geri dönüş provası tamamlanana kadar Render, Atlas ve diğer eski servisleri kapatmayın.
