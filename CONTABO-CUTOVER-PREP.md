# Contabo geçiş hazırlığı

Henüz canlıya alınmadı. Alan adı, üretim ayarları, gerçek dosyalar ve geçiş onayı olmadan bu belge dağıtım talimatı değildir.

## MongoDB ve yedek

Mevcut Contabo MongoDB konteynerinde auth ve replica set parametreleri etkin; anonim `hello` yanıtı birincil ve oturum desteğini gösterdi. Anonim kullanıcı listeleme ve replica durumu sorguları yetki hatasıyla reddedildi. Bu, uygulama kullanıcısının rol ve yetkilerinin veya tüm güvenlik yapılandırmasının denetlendiği anlamına gelmez. Dışa yayımlanmış bir MongoDB portu görülmedi. Üretim hesabının gerekli veritabanıyla sınırlı yetkileri, indeks oluşturma ve transaction işlemleri yetkili bir denetimle ayrıca doğrulanmalı; üretim ayarları izinsiz değiştirilmemelidir.

Mevcut Atlas arşivi, kaynak dosya salt okunur bağlanarak, ağı ve host portları olmayan geçici MongoDB 8 konteynerine geri yüklendi. Yönetim/sistem veritabanları kapsam dışı tutuldu; 1 veritabanı, 18 koleksiyon, 165 belge görüldü. Kaynak arşivin SHA-256'sı değişmedi ve geçici konteyner kaldırıldı. Bu prova arşivin güncelliğini, canlı veriyle eşitliğini, kullanıcı/rol kurtarmasını, yedek planlamasını veya sunucu dışı yedek bulunduğunu doğrulamaz. Kesimden önce güncel ve tutarlı yedek, bütünlük ve uygulamayla geri yükleme testi gereklidir.

## Ağ ve Player

Panel ve Caddy imajları sentetik test ağında, backend imajı yerel depolama ile izole ortamda sınandı. Compose gerçek bir HTTPS origin ve DNS adı bekler. Alan adı, DNS kayıtları, 80/443 erişimi, sertifika alımı, otomatik yenileme ve doğrulanmış geri dönüş adresleri canlıya geçmeden ayrıca sınanmalıdır. Gerçek alan adı henüz sağlanmadı; örnek `.invalid` adresi hiçbir zaman dağıtım adresi değildir.

Yeni Player ilk eşleştirmede boş adres gösterir; yetkili kullanıcı HTTPS backend adresini girer. Mevcut eşleştirilmiş cihazların kayıtlı adresi korunur; yeni sunucuya geçişleri otomatik değildir. HTTPS, sertifika doğrulama ve uzak HTTP yasağı korunur. Windows 11 test sonuçları Windows 7 SP1 veya Windows 10'da gerçek cihaz ve sertifika zinciri testi yerine geçmez. Kurulu Player'ı veya otomatik güncelleme ayarlarını değiştirmeyin.

## Sınırlar ve geri dönüş

Contabo Compose, kullanıcı tarafından sağlanan MongoDB bağlantısını gerektirir; gerçek kullanıcı, gizli değerler ve üretim ağ erişimi henüz doğrulanmadı. Yerel ses modu Emergent'e ihtiyaç duymaz; eski sağlayıcıya ait geriye dönük kod hâlâ depoda bulunur. Eski müzikler kullanıcı tarafından ayrıca temin edilip insan incelemeli eşleştirme ile hazırlanmalıdır. AI TTS, anons ve Player sürüm uyumu üretim adayında ayrıca doğrulanmalıdır.

Geçişten önce güncel yedeği ve geri yükleme sonucunu doğrulayın, kayıt ve dosya envanterini uzlaştırın, veri yazma kesiti ve geri dönüş noktasını belirleyin. Kesim sırasında yeni yazmaların eski sisteme taşınmadan geri dönüşte kaybolmasını önleyen bir plan gerekir. Render, Atlas ve diğer mevcut servisleri başarılı kabul ve açık onay olmadan kapatmayın. Veritabanı veya canlı sistem değişiklikleri ayrı kullanıcı onayına tabidir.
