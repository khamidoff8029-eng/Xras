# XRAS — güvenlik yenilemesi ve pilot kabul planı

Güncel karar: canlı parola/JWT yenilemesi **onaylanmadı**. Ortam doğrulaması,
yerel şifreli kaynak yedeği, elle uygulanacak adımlar ve cihaz kabul formu için
[güvenli hazırlık belgesine](SAFE-PREPARATION-PACKAGE13.md) bakın. Aşağıdaki
canlı uygulama sırası yalnız gelecekte ayrı onayla uygulanacak plandır.

22 Ekim 2026. Bu belge uygulama planıdır; canlı işlem yapılmadı. Eski
`GITHUB-PREPUSH.md` içindeki "gerçek sır bulunmadı" değerlendirmesi, sonradan
tespit edilen tarihsel parola kopyaları açısından geçerli değildir.

## Etki alanı

| Kaynak | Kod/geçmişteki hesap eşleşmesi | Yetki/etki |
|---|---|---|
| `ADMIN_PASSWORD` | `ADMIN_EMAIL` ile bulunan başlangıç yöneticisi; güncel gerçek ID canlıda doğrulanmalı | `xras`: tüm tenant yönetimi, kullanıcı/parola ve cihaz anahtarı işlemleri |
| `SEED_KAHVE_PASSWORD` | Tarihsel `u_ahmet`, `c_kahve` | `manager`: kendi tenant'ının şube, cihaz, müzik ve anons yönetimi |
| `SEED_MAVI_PASSWORD` | Tarihsel `u_ceren`, `c_mavi` | `manager`: kendi tenant'ının şube, cihaz, müzik ve anons yönetimi |

Bunlar kaynak/geçmiş eşleşmeleridir; canlıda hesapların halen varlığı, güncel
hash'leri, aktifliği veya sonradan değişen yetkileri doğrulanmadı. Aynı parolayı
kullanan başka hesaplar olup olmadığı bilinmiyor. Yönetici erişimi sızdıysa
cihaz anahtarlarının görülmüş/yenilenmiş olması da olay incelemesine dahil edilmeli.

## Onay gerektiren canlı uygulama sırası

1. Operatör hedef ortamı, etkilenen güncel kullanıcı ID/rol/tenant bilgisini,
   yetkili kurtarma erişimini ve bakım penceresini doğrular. Hesap/hash/token
   değerleri rapora veya komut satırına kopyalanmaz. İşlem öncesi şifreli yedek
   ve güvenli geri dönüş artifact'leri erişim kontrollü tutulur.
2. Yeni benzersiz yönetici parolası güvenli parola yöneticisinde hazırlanır.
   Mevcut yetkili oturumla `PATCH /api/users/{gerçek-id}` parola alanı kullanılır.
   Bu uç hash değişikliğini ve `token_version` artışını aynı Mongo güncellemesinde
   yapar. Eski yönetici oturumunun reddi ve yeni parolayla giriş doğrulanır.
   `ADMIN_PASSWORD` ortam değişkenini değiştirmek mevcut hash'i yenilemez.
3. Gerçekten mevcut olan iki tarihsel manager ve parola tekrarından etkilenen
   diğer hesaplar aynı yöntemle yenilenir. Eski API ve ses erişim token'ları
   `token_version` kontrolüyle reddedilir. Parolalar e-posta/log/issue'ya yazılmaz.
   Aktif seed demo hesap açmıyor; kullanılmayan SEED ortam girdileri temizlenir.
4. Parola işlemlerinin ardından JWT anahtarı secret store içinde en az 32 byte
   kriptografik rastgele malzemeden oluşturulur. Hiçbir örnek/yerel test anahtarı
   kullanılmaz. Tüm backend instance'ları aynı yeni değere kontrollü geçirilir;
   eski instance'ların token üretmeye/devam etmeyeceği doğrulanır. Bu global
   oturum iptalidir; kullanıcılar yeniden giriş yapar. Eski anahtarı yeniden kabul
   eden geçiş kodu eklenmedi. Rollback için uygulama artifact'i kullanılabilir;
   sızmış eski anahtarı geri yüklemek güvenli geri dönüş sayılmaz.
5. JWT yenilemesinden sonra eski API/audio token'larının 401, yeni girişin 200
   verdiği ve manager tenant sınırlarının korunduğu ölçülür. Device Key ayrı
   kimlik doğrulamasıdır; JWT değişiminde key'ler kendiliğinden yenilenmez.
   Şüpheli cihaz anahtarları ancak ayrıca onaylanmış cihaz yeniden eşleme
   planıyla yenilenir; toplu key değişimi müzik/anons erişimini kesebilir.
6. Emergent mevcut anahtarının birebir Git sızıntısı bulunmadı. Olay kapsamı
   ortam/yedek erişimini içeriyorsa sağlayıcıda yeni anahtar, kontrollü storage
   testi, tüm instance geçişi ve eski anahtarı iptal etme uygulanır. Bu işlem
   storage kesintisi doğurabileceği için ayrı onay gerektirir.
7. Geçmiş repo/fork/clone ve CI artifact'leri envanterlenir. History rewrite,
   force push ve erişim değiştirme bu çalışma kapsamında yapılmaz; koordineli
   ayrı onay gerektirir. Maskeleme geçmişteki kopyaları geçersiz kılmaz.

## Git'e girmeden önce

```powershell
backend/.venv/Scripts/python.exe backend/scripts/check_repository_safety.py
backend/.venv/Scripts/python.exe backend/scripts/check_repository_safety.py --staged
git diff --check
```

Kontrol salt okunurdur; staging/commit/hook ayarını değiştirmez. Yerel dotenv
dosyalarındaki bilinen sırları, private-key işaretlerini ve yasak dosya yollarını
değer yazdırmadan denetler. CI'da yerel dotenv bulunmazsa bilinen sır karşılaştırması
yapılamaz; bu kontrol kapsamlı bir secret scanning servisi değildir. Hook otomatik
kurulmadı. Yardımcı geçici betikler `.cache/` içinde, ortak kontroller
`backend/scripts/` içinde tutulmalı. `.env`, yedekleri, loglar ve scratch/cache
varsayılan Git ignore kapsamındadır; `git add -f` ignore kurallarını aşabilir.

## Yeniden üretilebilir yerel kabul

```powershell
backend/.venv/Scripts/python.exe -B backend/scripts/check_package6.py --mongod "C:/Program Files/MongoDB/Server/8.3/bin/mongod.exe" --frontend-build frontend/build --pytest --with-standalone
```

Runner yeni geçici veri dizinleri/rasgele portlarda iki kendi Mongo sürecini açar;
kurulu servise bağlanmaz. Üretim ortam değişkenleri aktarılmaz, dotenv kapatılır.
Pytest'in mevcut iki worker/loadscope ayarı korunur. HTTP testleri sınıf başına
yeni DB, sentetik parola ve yerel storage fixture'ı alır. Uzun offline testi
gerçek 130 saniye bekler. `--test-path tests/test_package13_mongo.py` hedefli
yeniden koşu içindir. Geçici test DB'leri ve sahip olunan süreçler sonunda temizlenir.
Frontend artifact'i sentetik HTTPS `.invalid` origin ile derlenmeli; gerçek
API/cloud/TLS kabulü bu loopback testinin parçası değildir.

## Windows 7 SP1 kabul kapısı

Her x86/x64 profil için ayrı kaynak hash'i ve artifact envanteri tutulur.
Hazır özel girdiler `.cache/player-legacy-input/0.13.0/` altında
`x86-pilot-20261022-x86` ve `x64-pilot-20261022-x64` dizinlerindedir.
Lisanslı Nuitka Commercial legacy ortamı/çıktısı sağlanmadı. Container ve
Python/OpenSSL/CA bileşenlerinin güvenlik bakım taahhüdü ayrıca doğrulanmalı.
Ücretsiz EOL runtime helper'ı production kabulünün yerine geçmez.

Legacy importer EXE, DLL ve PYD dosyalarının PE mimari/subsystem hedefini denetler;
bu denetim import edilen tüm API'lerin Win7'de bulunduğunu kanıtlamaz. Vendor ile
DLL/CRT/API import envanteri ayrıca incelenmeli. Gerçek Win7/10 cihazı olmadan
support/PASS işaretlenmez. Modern Windows 10/11 Python'u 3.8'e düşürülmez.

- [ ] Temiz Windows 7 **SP1** x86 ve x64; kullanılan OS/SHA-2, CA, VC/CRT, Tk,
      PowerShell/Authenticode, medya codec ve ses sürücüsü sürümlerini kaydet.
- [ ] Güvenlik bakımı doğrulanmış legacy runtime/container, imzalı kaynak ve
      tekrar üretilebilir artifact hash'leri; imzalı installer/uninstaller.
- [ ] Gerçek API hostname'inde TLS 1.2+, sertifika zinciri/hostname, saat ve proxy
      kontrolü; sertifika hatasını doğrulamayı kapatarak çözme.
- [ ] DPAPI ile cihaz eşleme, yanlış/iptal anahtar reddi, tenant/şube pasifliği.
- [ ] Müzik, playlist geçişi, ses/pause/resume; hedefli anons, hata/retry/ACK;
      Türkçe TTS gerekiyorsa gerçek ses paketiyle doğrulama.
- [ ] Ağ kesintisi, yeniden bağlanma, saat farkı, reboot/HKCU başlangıcı,
      tek instance/tray/Exit, Türkçe kullanıcı/dizin adları ve DPI.
- [ ] Kurma, onarma, yeniden açma, güncelleme ve kaldırma; mevcut DPAPI/ACK
      verilerinin korunması; gerçek hoparlör ve 24–48 saat mağaza testi.
- [ ] Aynı kabul senaryolarını Windows 10 ve 11'de tekrarla; her hedef mimariyi
      ayrı değerlendir. Yerel Windows 11 testleri Win10/7 kabulü yerine geçmez.

Kaynaklar: [Python 3.8 EOL](https://peps.python.org/pep-0569/),
[Nuitka legacy koşulları](https://nuitka.net/doc/commercial/legacy-windows-support.html),
[PE biçimi](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format).

## Müşteri pilotu çıkış kontrolü

- [ ] Yukarıdaki canlı hesap/oturum yenilemeleri için onay ve başarılı uygulama.
- [ ] Yeni durumun yedeği, yetkili erişim kurtarma ve rollback tatbikatı.
- [ ] Gerçek hedef Mongo sürüm/topolojisi, transaction/readiness, indeks explain,
      boş disk/kota ve Paket 13 sorgu yükü ölçümü; yerel Mongo 8.3 testi tek başına
      Atlas/production sürümünü onaylamaz.
- [ ] Windows 7/10/11 cihaz kabul raporları ve runtime güvenlik onayı.
- [ ] Gerçek HTTPS/storage ve imzalı release katalogu/güncelleme kabulü.
- [ ] Sınırlı müşteri/cihaz listesi, destek sorumlusu, pilot penceresi,
      audit/ACK/heartbeat gözlemi ve durdurma ölçütleri.
- [ ] Kullanıcıdan ayrı commit/push/deployment ve pilot başlatma onayı.
