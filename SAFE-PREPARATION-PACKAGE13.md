# XRAS Paket 13 — canlı değişiklik öncesi güvenli hazırlık

22 Ekim 2026. **Canlı parola/JWT yenilemesi onaylanmadı ve uygulanmadı.**
Anahtar, cihaz ayarı, çalışan uygulama ve `.env` değiştirilmedi. Servise/DB'ye
bağlanılmadı; commit, staging, push ve deployment yapılmadı. Önceki testler
yeniden çalıştırılmadı. Bu belge production ortamının kabul edildiği anlamına gelmez.

## 1. Ortamların ayrımı ve doğrulama sınırı

| Katman | Yerel kanıt | Sonuç / yönetim yeri |
|---|---|---|
| Geliştirme backend | `backend/.env` Mongo hedefi loopback | Yerel bağlantı yapılandırması; o DB'nin içeriği veya gerçek müşteri verisi barındırmadığı doğrulanmadı |
| Geliştirme frontend | `frontend/.env` API hedefi HTTP loopback | Yerel frontend yapılandırması |
| İzole test | `check_package6.py` yeni port/veri dizini açar; `check_package3.py` ortamı temizler, dotenv'i kapatır | Yerel geliştirme DB'sinden de ayrı, atılabilir sentetik DB/API/storage |
| Render frontend | `render.yaml`: `xras-1`, static, root `frontend`; API adresi `sync:false` | Repo yalnızca frontend tanımı içeriyor; servisin gerçekten varlığı/canlılığı doğrulanmadı |
| Render backend | Repo blueprint'inde tanımlı değil | Varsa dashboard'da ayrı servis; URL, service ID, deploy commit ve env burada doğrulanmalı |
| MongoDB Atlas | Yerel backend URI'si Atlas hedeflemiyor | Atlas hesap/proje/cluster/DB eşleşmesine erişim yok; production Atlas kullanıyor varsayılmadı |

Mevcut shell uygulama bağlantı/JWT değerlerini taşımıyor. Dotenv'de JWT ve
Emergent anahtarı varlığı değer gösterilmeden doğrulandı. Dosyanın yerel bir DB'ye
bağlanması içindeki sırların yalnızca geliştirmeye ait olduğunu **kanıtlamaz**.
Yerel `.env` dosyası Render'a kopyalanmamalı ve production referansı sayılmamalı.

Aktif konfigürasyon dosyaları değiştirilmeden ayrım şu şekilde korunacak:

- Geliştirme: yalnızca yerel URI ve ayrı geliştirme DB/kullanıcısı; açık
  `XRAS_ENV=development` tanımı sonraki yerel düzenlemede değerlendirilir.
- Test: mevcut temiz ortam runner'ı; geliştirme veya Atlas DB adını kullanmaz.
- Render frontend: yalnızca doğrulanmış public HTTPS `REACT_APP_BACKEND_URL`;
  tarayıcıya DB URI/JWT/Emergent/ADMIN girdisi aktarılmaz. API adresi build-time
  olduğundan değişmesi yeni build/deployment gerektirir; bu görevde yapılmadı.
- Backend production: doğrulanmış backend servisinin Environment/secret store'u;
  `XRAS_ENV=production`, `MONGO_URL`, `DB_NAME`, `JWT_SECRET`, `ADMIN_EMAIL`,
  gerekli ilk kurulum yönetici girdisi, storage anahtarı ve kesin frontend CORS
  origin'i burada ayrı tutulur. `RENDER=true` tek başına doğru servis/DB kanıtı değildir.
- Atlas: servis başına ayrı DB kullanıcısı ve en dar gerekli DB yetkisi; test
  hesabı production DB'ye yetkili olmamalı. Yetki/ağ allowlist değişikliği yapılmadı.

**Gerçek production kimliği henüz doğrulanamadı.** Domain tahmini, yerel `.env`,
eski rapor veya servis adının benzemesi bunun yerine geçmez.

## 2. Kullanıcının şimdi elle yapacağı işlemler — kaydetmeden inceleme

1. Render hesabında doğru workspace/projeyi açın. Frontend ile backend'i ayrı
   bulun. Service ID, tür, repo/branch, son deploy commit'i ve custom domain'i
   kendi erişim kontrollü notunuzda eşleştirin. Yeni deploy veya Environment Save
   düğmesine basmayın; anahtarları açmayın, ekran görüntüsü/sohbet ile paylaşmayın.
2. Frontend'in API origin'i ile backend servisinin gerçek public HTTPS adresini
   karşılaştırın. Backend'de `XRAS_ENV`/`RENDER` durumunu ve kullanılan DB adını
   not edin. DB URI'yi veya parolasını kopyalayıp rapora yazmayın.
3. Atlas kullanılıyorsa ilgili organization/project/cluster'ı bulun. Backend'in
   DB hedefi, DB adı ve DB kullanıcısının hangi DB'ye yetkili olduğunu dashboard
   üzerinden karşılaştırın. Yeni kullanıcı/cluster açmayın; izin/IP ayarı değiştirmeyin.
4. Hosting Render değilse aynı eşleştirmeyi gerçek hosting panelinde yapın.
   Kaynak belirlenemiyorsa "bilinmiyor" olarak bırakın. Sır içermeyen servis
   kimliklerini ve ortam adını onay sürecinde bildirebilirsiniz.
5. Bu hazırlıkta uygulamayı production ayarlarıyla başlatmayın: startup seed ve
   indeks yazımları yapabilir. `/api/ready` de storage init çağrısı yapabildiği
   için salt okunur ortam tanımlama yöntemi olarak kullanılmadı.

## 3. Etkilenen hesapları doğrulama yöntemi

Kod/geçmiş: başlangıç yöneticisi `ADMIN_EMAIL` ile eşleşen `xras`; tarihsel
`u_ahmet` / `c_kahve` ve `u_ceren` / `c_mavi` hesapları `manager`. Yönetici tüm
tenant'ları, manager kendi tenant'ının işlemlerini etkiler. Bunların canlıda halen
varlığı/aktifliği/rolü ve parolaların daha önce yenilenip yenilenmediği bilinmiyor.

Production kimliği kesinleştikten ve mevcut yetkili salt okunur erişim sağlandıktan
sonra operatör Atlas Data Explorer/kurumun onaylı DB aracıyla **yalnızca `users`
okuması** yapar. Bu sorgu bu görevde çalıştırılmadı:

```javascript
db.users.find(
  {$or: [
    {email: "<doğrulanmış yönetici e-postası>"},
    {id: {$in: ["u_ahmet", "u_ceren"]}}
  ]},
  {_id: 0, id: 1, email: 1, role: 1, customer_id: 1, active: 1, token_version: 1}
)
```

Yer tutucuyu gerçek e-postayla yalnızca güvenli yönetim aracında doldurun;
tam çıktıyı sohbete göndermeyin. Hash, parola ve cihaz anahtarı alanlarını
istemeyin. `customers` üzerinde ilgili tenant'ların varlığını/aktifliğini yine
yalnızca `id, active` projeksiyonuyla kontrol edin. ID değişmişse tarihsel
eşleşmeyi güncel yetkili hesap envanteriyle doğrulayın; benzer isimle hesap seçmeyin.
Eksik `token_version` kodda 0 kabul edilir. Eski açığa çıkmış parolayla giriş
denemesi yapmayın; bu hem oturum açabilir hem hesap kilidi oluşturabilir.
Bu okuma mevcut parolanın eski parolayla aynı olduğunu kanıtlamaz.

## 4. Yenileme sırası ve etkiler — henüz uygulanmayacak

1. Hedef, yetkili kurtarma erişimi, onaylı bakım penceresi ve şifreli DB yedeğini
   doğrulayın. Mevcut kaynak yedeği DB yedeğinin yerine geçmez.
2. Açığa çıktığı bilinen yönetici ve halen mevcut etkilenen manager parolalarını
   yenileyin. Mevcut API hash + `token_version` artışını tek güncellemede yapar;
   eski API/audio oturumları reddedilir. Sadece `.env` değişimi mevcut hash'i yenilemez.
3. Ardından bütün backend instance'larında JWT'yi kontrollü yenileyin; eski
   instance'ları devreden çıkarın. Parola yenileme ile JWT geçişi arasında uzun
   boşluk bırakmayın. Eski JWT ile tüm oturumlar kapanır, kullanıcı yeniden girer.
   Açığa çıkmış eski JWT/parolaya dönmek rollback değildir. JWT'nin kendisinin
   Git'e sızdığı doğrulanmadı; global iptal, açığa çıkan hesap oturumlarının
   kapsamını kapatmak için planlanıyor.
4. Emergent mevcut değerinin Git'te birebir sızıntısı bulunmadı. Ortam/yedek
   erişimi şüphesi varsa yeni provider anahtarı → storage doğrulama → tüm instance
   geçişi → eski anahtarı iptal etme. Bu ayrı onaydır. Aktif provider kötüye
   kullanımı kanıtlanırsa olay müdahalesi önceliği yeniden belirlenir.
5. Yönetici erişiminden dolayı cihaz anahtarı sızıntısı olasılığını inceleyin.
   Yalnızca gerekli cihazlar için ayrı, yeniden eşleme planlı key yenilemesi yapın.

| İşlem | Panel / API kullanıcıları | PC Player |
|---|---|---|
| Bir kullanıcının parolası + token_version | O kullanıcının eski API/audio oturumları geçersiz; yeni giriş gerekli | Device Key ayrı olduğu için doğrudan değişmez |
| Global JWT | Tüm eski kullanıcı JWT'leri geçersiz | Cihaz anahtarı korunur; global JWT cihazları tek başına yeniden eşleştirmez |
| Backend restart/geçiş | Kısa kesinti olabilir | Heartbeat/indirme/anons etkilenebilir; yeniden bağlanma cihazda ölçülmeli |
| Emergent/storage anahtarı | Yükleme/stream erişimi etkilenebilir | Yeni müzik/anons indirmesi kesilebilir; kesintisiz ses garantisi yok |
| Device Key | İlgili cihaz yönetim/enrolment işlemi | Eski key reddedilir; ilgili PC'de yeni key güvenli eşlenmeli |

Mevcut izole testler bu temel oturum davranışlarını doğrulamıştı; bu hazırlıkta
testler veya canlı girişler tekrar yapılmadı. Gerçek kesinti süresi tahmin edilmedi.

## 5. Kaynak yedeği ve Git güvenliği

İlk şifreli snapshot `.cache/pilot-preparation/20261022T094624Z/` altında:
252 mevcut kaynak dosyası, HEAD kimliği, indeks envanteri, staged/unstaged binary
farkları. Windows current-user DPAPI ile şifrelendi; açılarak her dosyanın SHA-256
eşleşmesi ve kaynakların snapshot sırasında değişmediği kontrol edildi.

`.env`, ignore edilmiş kullanıcı/cache dosyaları, build binary'leri, müşteri
verisi, `.git` object geçmişi ve DB dahil değil. Git patch'leri tarihsel sır
içerebileceği için açık patch/ZIP diske yazılmadı. Bu tam repo/afet kurtarma veya
production yedeği değildir. DPAPI yedeği aynı Windows kullanıcı profiline bağlı;
profil kaybına/aynı disk arızasına dayanıklı harici kurtarma yedeği değildir.
Son belgeleri de kapsayan ek snapshot aynı üst dizinde zaman damgasıyla tutulur.

Yedek açılırken: current-user DPAPI ile bellekte çöz → arşiv içi hash manifest'ini
doğrula → **yeni boş bir inceleme dizinine** güvenli yollarla çıkar → mevcut
çalışmayla karşılaştır. Otomatik overwrite/checkout/stash yapılmaz. Harici,
erişim kontrollü taşınabilir yedek ayrıca kullanıcı tarafından planlanmalı.

Git güvenlik kontrolü sadece değer göstermeyen scanner ve `diff --check` ile
yapılır. `.env`, cache ve snapshot ignore durumları kontrol edilir. History rewrite,
force push ve hook/staging değişikliği yapılmaz. Yerel arşivi Git'e eklemeyin.

## 6. Gerçek cihaz kabul formu — her OS/mimari için ayrı

Hedefler: Win7 **SP1 x86**, Win7 **SP1 x64**, kullanılan Win10 mimarileri ve
kullanılan Win11 mimarileri. Donanım/OS sürümü, patch seviyesi, kullanıcı türü,
Player sürümü, artifact/source hash'i, imza/yayıncı, runtime/Tk/OpenSSL/CA,
codec/ses sürücüsü, test API ortamı, tarih ve operatör kaydedilir. Her satır için
**PASS / FAIL / ÇALIŞTIRILMADI**, kanıt ve hata notu tutulur. Gerekli satırda
ÇALIŞTIRILMADI varsa o cihaz/profil kabul edilmiş sayılmaz.

Önce ayrı test PC/VM snapshot'ı ve izole test tenant/şube/cihazları kullanın.
Üretim cihazına kurulum/eşleme ve canlı test verisi oluşturma bu onayın kapsamında
değildir. Gerçek ses için VM testi ayrıca fiziksel PC testiyle tamamlanır.

| Adım | Uygulama | Beklenen sonuç |
|---|---|---|
| Runtime ve OS | Win7'de SP1, SHA-2/CA/CRT, Tk/SSL, PowerShell/Authenticode ve codec bileşenlerini denetle | Eksikler listelenir; imza/TLS kontrolleri kapatılmaz |
| Legacy build | Onaylı vendor container, sürümler, lisans ve güvenlik bakım kanıtını al; x86/x64'ü ayrı derle | PE/DLL/PYD hedefi uygun; Python 3.8 EOL riski açıkça onaylanmış |
| Kurulum | Doğru mimarinin imzalı paketini standart kullanıcıyla kur | UAC/admin zorlaması olmadan doğru dizin; doğru yayıncı ve hash |
| İlk açılış | Temiz TEST profilinde aç | Key maskeli; doğrulama öncesi bağlı görünmez; gizli değer loglanmaz |
| TLS | `check_https.py` ile test API hostname'ini normal ve `--tls12` modunda kontrol et | Zincir/hostname doğrulanır, TLS >=1.2; script key okumaz |
| Olumsuz TLS | İzole lab'da yanlış hostname/sertifika veya hatalı saat senaryosu uygula; sonra geri al | Anlaşılır hata; HTTP/TLS düşürme veya key sızıntısı yok |
| Eşleme | Ayrılmış test cihazını güvenli Device Key ile bağla; yanlış/iptal key'i dene | Doğru key çalışır; yanlış key reddedilir; DPAPI kaydı açık metin içermez |
| Aktif kapsam | İzole tenant/şubeyi pasifleştir ve geri aç | Pasif kapsam erişimi reddeder; diğer tenant verisi görünmez |
| Müzik | MP3/WAV, sıralı playlist ve playlist değişimini çal | Doğru parça/sıra, ses akışı ve temiz durdurma; diğer formatlar ayrı codec koşuluyla |
| Ses | Panel ses değişimi, yerel ses, pause/resume ve heartbeat'i izle | Ses önceliği/ACK revizyonu doğru; pause sırasında auth/heartbeat sürer |
| Anons | Hedefli manuel, zamanlanmış ve hedef dışı cihaz senaryosu | Yalnız hedef çalar; müzik önceliği/dönüşü doğru; completed ACK alınır |
| Teslimat hatası | İndirme kesintisi, prepare/retry, ACK kaybı, yeniden açma uygula | Retry sınırı/backoff korunur; belirsiz sonuç başarılı gösterilmez; otomatik yeniden yayın yok |
| Acil anons/TTS | Test kotasıyla iptal/başarı/yeniden deneme; gereken Türkçe ses paketini kullan | Kota ve rezervasyon doğru; anlaşılır fiziksel ses; hak yanlış tüketilmez |
| Ağ | İnterneti kes/geri aç; DNS/proxy kısıtını test et | Offline görünümü, güvenli reconnect ve toparlanma; key başka adrese taşınmaz |
| Kullanıcı oturumu | Yalnız test ortamında parola/JWT yenile; eski panel API/audio token'ını dene | Eski kullanıcı token'ı 401, yeni giriş başarılı; Device Key bağlantısı korunur |
| Açılış ve masaüstü | İki reboot+login, HKCU autostart açık/kapalı, çift açma, tray/Explorer restart | Login sonrası doğru tek instance; kapalı autostart başlatmaz; tray geri gelir |
| UI/dizin | Türkçe kullanıcı/TEMP/kurulum yolları, DPI ve uzun adları dene | Okunaklı arayüz, doğru yollar, kırpılmış kritik kontrol yok |
| Exit/repair/update | Ses çalarken gerçek Exit; repair ve yetkili imzalı update senaryosu | Ses/worker kapanır; ayar/DPAPI/journal korunur; değiştirilmiş/yanlış imzalı paket reddedilir |
| Kaldırma/yeniden kurma | TEST kurulumu kaldır, yeniden kur | Yalnız kendi startup kaydı temizlenir; DPAPI/ACK koruma davranışı belgelenir |
| Süre | Gerçek PC'de 24–48 saat, müzik/anons ve en az bir ağ kesintisi | Çökme/takılma yok; kaynak kullanımı, heartbeat ve ACK kayıtları incelenmiş |

Mevcut modern imzasız TEST installer yalnız yerel test kanıtıdır, production
dağıtım paketi değildir. Win7/Win10 testi yapılmış sayılmaz. Win11 önceki yerel
testleri de bu saha formunun tamamı yerine geçmez. Legacy vendor erişimi ve
güvenlik bakımlı runtime halen dış engeldir.

## 7. Gelecek canlı geçiş için ayrı onaylar

| Onay | Kapsam | Şimdiki durum |
|---|---|---|
| A — hesaplar | Doğrulanmış yönetici/manager parolaları ve ilgili oturum iptali | **Verilmedi; uygulanmayacak** |
| B — global JWT | Tüm backend instance'larında anahtar değişimi; bütün kullanıcı oturumlarının kapanması/restart penceresi | **Verilmedi; uygulanmayacak** |
| C — provider | Gerekirse Emergent/storage anahtarı geçişi ve eski anahtarı iptal etme | Ayrı gerekçe ve onay gerekir |
| D — cihazlar | Gerekirse seçili Device Key yenilemesi ve PC'de yeniden eşleme | Ayrı cihaz listesi ve onay gerekir |
| E — üretim erişimi/yedek | Gerekli salt okunur production erişimi ve ayrı production DB yedeği/geri yükleme tatbikatı | Hedef doğrulanmadı; erişim/işlem kapsamı ayrıca belirlenmeli |
| F — yayınlama | Commit, push, deployment, imzalı release ve müşteri pilotu | Ayrı ayrı onay gerekir; hiçbiri yapılmadı |
| G — geçmiş/izinler | History rewrite, force push, Atlas yetki/ağ değişikliği, harici yedek aktarımı | Bu hazırlığın dışında; ayrıca onay gerekir |

Kullanıcının sıradaki adımı, yalnızca bölüm 2'deki servis/ortam eşleştirmesini
kaydetmeden incelemek ve test cihazları/vendor erişimini sağlamaktır. A/B onayı
verilene kadar canlı yenileme başlatılmayacak.
