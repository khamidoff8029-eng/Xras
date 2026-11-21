# Contabo: yerel müzik ve Docker hazırlığı

Bu çalışma pilot 0.14.2 `277429d` tabanlıdır. Namaz özelliği dalını içermez ve onun yerine geçmez. Canlıya uygulanmış veya üretim kullanımı için doğrulanmış değildir. Güncel Emergent kullanmayan Contabo yerel kip ve orijinal dosya planı için `CONTABO-ORIGINAL-MUSIC-PLAN.md` geçerlidir; aşağıdaki eski sağlayıcı geçiş açıklamaları önceki yaklaşımın tarihçesidir.

## Depolama ve aktarım

`XRAS_LOCAL_MUSIC_DIR` tanımlandığında yalnızca yeni müzik yüklemeleri özel `xras/audio/__local_music_v1__/` anahtarıyla yerel diske yazılır. Eski anahtarlar ve anons dosyaları mevcut nesne deposunda kalır. Var olan dosyalar taşınmaz veya silinmez. Sadece mevcut kimlik ve müşteri yetkisi kontrolünden geçen API uçları dosyaları sunar; müzik klasörü web sunucusuna bağlanmaz. Dosyalar geçici dosyaya yazılır, boyutu doğrulanır ve atomik olarak yayımlanır. Depo dizini yalnızca backend kullanıcı kimliğine açık olmalı, güvenilmeyen kullanıcılar bu dizine yazamamalıdır. Dosya sistemi hard link desteklemelidir.

HTTPS, Caddy tarafından sağlanır. Gerçek bir DNS adı, ulaşılabilir 80/443 portları ve sertifika doğrulaması gerekir. Backend portu dışarı yayımlanmaz. SFTP/SSH gerekirse yalnızca yönetim için anahtar tabanlı ve en az yetkili ayrı hesap kullanılmalı; API dışından doğrudan dosya kopyalamak MongoDB kayıtlarını oluşturmaz. Eski uzak kayıtlar için mevcut sağlayıcının erişimi ve anahtarı gerekli olmaya devam eder. Yerel müzikleri yedeklemeden veya taşıma doğrulanmadan uzak sağlayıcıyı kapatmayın.

## Ön koşullar ve önemli engeller

* Backend ve web imajları Contabo'da ayrı test klasöründe derlendi, Compose yapılandırması ve Caddy yönlendirmesi sentetik ağda doğrulandı. Gerçek alan adı, HTTPS sertifikası ve Player bağlantısı henüz doğrulanmadı.
* MongoDB Compose içinde kurulmaz: işlemler için kimlik doğrulamalı, erişimi kısıtlı ve transaction destekleyen bir replica set gerekir. Canlı veritabanına bağlamayın. Uygulama açılışta indeks ve ilk yönetici kayıtlarını değiştirebilir; yalnızca ayrı sentetik TEST veritabanı kullanın.
* Backend halen eski nesne deposuna ve anons/AI işlevleri için mevcut entegrasyona ihtiyaç duyar. `backend/production.py` gereksinimlerine uygun gizli ayarlar özel bir env dosyasında tutulmalı; depoya veya Docker build argümanına konmamalıdır.
* Player'ın yapılandırılmış API adresi ve Windows 7 TLS/sertifika zinciri ayrıca doğrulanmalı. Bu çalışma Player'ı değiştirmez.
* Yerel müzik dizini ile MongoDB'nin birbiriyle tutarlı, şifreli ve sunucu dışı yedeklerini ve izole geri yükleme provasını hazırlayın. Kesinti, disk dolması, dosya izinleri ve çoklu backend senaryoları test edilmelidir. Bu örnek tek backend varsayar.

## Yalnızca izole TEST için operatör hazırlığı

1. Test DNS adını ve bu adın HTTPS origin değerini seçin; gerçek müşterilerden ayrı bir ortam kullanın.
2. Sunucuda backend UID/GID 10001 tarafından yazılabilen, başka hesaplara kapalı boş bir müzik dizini oluşturun. Mevcut dizini üzerine bağlamayın.
3. Git dışında, erişimi kısıtlı bir backend env dosyasında uygulamanın gerekli `MONGO_URL`, `DB_NAME`, `JWT_SECRET`, `CORS_ORIGINS`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` ve mevcut entegrasyon ayarlarını yalnızca sentetik TEST için tanımlayın. Değerleri paylaşmayın.
4. `XRAS_HOST`, `XRAS_PUBLIC_ORIGIN`, `XRAS_BACKEND_ENV_FILE`, `XRAS_MUSIC_DIR` değişkenlerini sağlayın. Origin, DNS adı ve CORS aynı test alanını göstermelidir. `docker compose -f compose.contabo.yml config --quiet` ile yapılandırmayı doğrulayın; gerçek sırları terminale dökmeyin.
5. Önce imaj derleme, testler, yükleme/indirme, yetkisiz müşteri erişimi, Player bağlantısı ve geri yükleme provasını izole ortamda tamamlayın. Bu belge sunucuya dağıtım onayı değildir.

## Tarihçe: eski sağlayıcıdan kopyalama yaklaşımı

Bu bölüm geçmiş tasarımı anlatır. `music_migration.py` uzak indirme komutu artık mevcut değildir; kullanılacak yöntem `CONTABO-ORIGINAL-MUSIC-PLAN.md` ve `reviewed_audio_import.py` dosyalarında tanımlıdır.

`backend/music_migration.py` yalnızca açıkça verilen envanterdeki eski müzikleri bir hazırlık dizinine kopyalar; MongoDB'ye bağlanmaz veya kayıt değiştirmez. Girdi, güvenilir ve yalnız okunur bir veritabanı **anlık görüntüsünden** hazırlanmış JSON dizisidir. Her satır `customer_id`, `storage_path`, `size` içermelidir; yalnızca etkin müzik nesneleri seçilmeli, `tracks` ve silinmemiş `files` kayıtlarının müşteri, nesne yolu ve boyutu eşleştirilmelidir. Aşağıdaki yalnızca sentetik biçim örneğidir:

```json
[{"customer_id":"test_customer","storage_path":"xras/audio/test_customer/0123456789abcdef.wav","size":12345}]
```

Araç, yalnızca HTTPS üzerinden uzak nesneyi okur; geçici dosyaya akışla yazıp kaynak akışının SHA-256'sını diskteki kopyayla karşılaştırır ve sonuçları `manifest.json` içinde tutar. Yeniden çalıştırıldığında dosyanın boyutunu ve özetini yeniden kontrol eder, eşleşirse indirmez; çelişki bulursa durur. Aynı hedefe aynı anda yalnızca tek süreç yazmalıdır. Manifest ve envanter müşteri kimlikleri içerdiğinden erişimi kısıtlanmalı ve yedeklenmelidir. Özet kaynağın aktarılan içeriğiyle karşılaştırılır; sağlayıcıdan ayrıca imzalı/bağımsız bir özet alınmadığından kaynak verinin önceden bozulmadığı kanıtlanmaz.

İzole ortamda `INTEGRATION_PROXY_URL` ve `EMERGENT_LLM_KEY` süreç ortamından sağlanarak şu biçim kullanılabilir; gerçek kaynak için çalıştırma bu belgenin yetkisi kapsamında değildir:

```text
python backend/music_migration.py --inventory TEST-inventory.json --destination /absolute/private/TEST-music-staging
```

İsteğe bağlı `XRAS_LEGACY_MUSIC_MANIFEST` backend değişkeni hazırlanan manifestin konteyner içindeki mutlak yolunu gösterdiğinde, backend eski MongoDB anahtarını değiştirmeden kayıtlı yerel kopyayı kullanabilir. Kopyanın boyutu ve SHA-256 değeri her okumada doğrulanır; kayıt veya doğrulama eksikse uzak depoya geri düşülür. Bu doğrulama büyük dosyalarda gecikme ve disk yükü oluşturur; yük testi gereklidir. Manifest ve kopyalar backend dışındaki kullanıcılara yazılabilir olmamalıdır. Değişken varsayılan olarak kapalıdır ve bu yönlendirme gerçek Compose ortamında henüz test edilmemiştir.

Üretim geçişinden önce tam envanter/sayı karşılaştırması, tutarlı anlık görüntü ve değişikliklerin son eşlemesi, şifreli yedek ve geri yükleme provası, gerçek ortamda yönlendirme testi ve açık onay gereklidir. Ayrıntılar `CONTABO-MUSIC-INVENTORY-PLAN.md` içindedir. Uzak sağlayıcıyı kapatmayın; manifestte bulunmayan dosyalar ve anonslar halen ona bağlıdır. Eski ve yeni nesneler aynı anda erişilebilir kalmadıkça veritabanının taşınması müziğin kaybolmuş görünmesine yol açabilir.
