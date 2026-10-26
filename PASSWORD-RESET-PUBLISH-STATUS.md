# Yönetici şifre değiştirme — yürütme sonucu

23 Ekim 2026. Kullanıcı commit/push ve sıralı backend/frontend yayınını bu görevde
yetkilendirdi. Önceki yayın planındaki tekrar onay maddeleri bu kapsam için
yeniden izin gerektirmez. **Canlı müşteri parolası değiştirmek ve üretimde test
kaydı oluşturmak ise açıkça kapsam dışıdır.**

## Tamamlananlar

- Yayın ZIP'inin SHA-256'sı doğrulandı:
  `31771f371aa568f39f28c0126e30364826f2294d3f83bb065f94d535396d26a1`.
- Kaydedilmemiş/izlenmeyen, ignore edilmemiş kaynaklar kullanıcıya bağlı DPAPI
  ile şifreli yedeklendi; bellekte decrypt/byte karşılaştırması geçti.
  Yedek: `.cache/password-publish/evidence/workspace-backup.dpapi`.
  Bu **kaynak yedeğidir; üretim veritabanı yedeği değildir**. Dotenv dahil edilmedi.
- Ana çalışma ağacı değiştirilmeden ayrı Git klonu ve yayın dalı hazırlandı.
  Dokuz dosyalık delta incelenen adayla eşleşti; dependency/lockfile değişikliği
  yok. Değişen dosyalarda bilinen yerel secret/private-key kontrolü geçti.
- Yeni commit: `896966c40ce14b6c5564f06380c61a8bcb7f7ec8`.
- Uzak dal: `release/manager-password-e8497b2-20261023`.
  GitHub push ve SHA read-back doğrulaması başarılı. main'e push/merge veya
  force-push yapılmadı; root HEAD `e8497b2` kaldı.
- İzole klonda stat/satır sonu kaynaklı Git status kayıtları ayrıca incelendi:
  bütün tracked dosyalar HEAD blob'larıyla byte düzeyinde aynı, content diff boş.
  Paket 13 veya Player değişikliği commit'e dahil edilmedi.
- Son commit üzerinde backend güvenlik/regresyon: **44 PASS, 0 fail/error/skip**.
- Frontend build: PASS; metadata aynı commit'i ve gerçek
  `https://xras.onrender.com` backend origin'ini içeriyor.
- Yerel tarayıcı senaryoları PASS. Gerçek built UI + aynı commit'in ASGI
  backend'i + sentetik DB ile uçtan uca parola değiştirme, eski oturum 401,
  yeni giriş 200 ve audit success doğrulandı. Canlı backend'e bu test yazımları
  gönderilmedi. Gerçek üretim Mongo yük/restore testi iddia edilmiyor.

## Canlıda salt okunur doğrulananlar

- GitHub main: `e8497b232cbf36413e51e8b0f12aceaffda0a3a9`.
- Backend `/api/health/live`: 200.
- Frontend `/giris`: 200; boş tarayıcı profilinde e-posta/parola alanları görünür.
  Giriş yapılmadı veya giriş düğmesine basılmadı.
- Frontend `/build-meta.json`: e8497b2, backendOrigin=https://xras.onrender.com.
- Anonim `GET /api/users`: 401.
- Yeni customer-manager listeleme yolu henüz canlıda mevcut değil (404).
- Yetkili yönetim paneli, müşteri/şube sayıları ve canlı manager rolünün 403
  kontrolü geçerli üretim oturumu olmadan doğrulanmadı. Veri korunumu, üretime
  yazım yapılmadığına dayanır; öncesi/sonrası üretim veri sayımı yapılmış gibi
  raporlanmıyor.

## Gerçek engel

Render bağlantısı kurulu/yetkili değil; Render CLI veya mevcut process/proje
konfigürasyonunda kullanılabilir Render API yetkisi bulunmadı. Servis ID ve URL
bilmek yayın yetkisi sağlamaz. GitHub yazma yetkisi ise doğrulandı ve kullanıldı.

Şu iki servis için Render hesap yetkisi gerekir:

- Backend: `srv-das29mbbc2fs7391kapg`, https://xras.onrender.com
- Frontend: `srv-das2r3t9fdbs73bkaqr0`, https://xras-1.onrender.com

Bu erişim olmadan service/repo/branch eşlemesi, önceki başarılı deploy ID'leri,
rollback artifact saklama durumu, auto-deploy düzeni ve üretim snapshot/restore
güvenliği doğrulanamadı. Bu nedenle main ileri alınmadı ve Render deployment
çağrısı yapılmadı. Yeni özellik **henüz canlıda değil**.

## Devam işlemi

Kullanıcı Render hesabını bu sohbet için yetkilendirmeli; API anahtarı veya parola
sohbete yazılmamalı. Bağlantı sağlandığında mevcut yayın izni kapsamında servis ve
rollback/yedek kontrolleri tamamlanacak; main'de eşzamanlı yeni commit varsa
korunarak güvenli birleştirme ve tekrar test yapılacak. Ardından backend, sağlık
kontrolü ve frontend sırası uygulanacak. Yeni özellik veri yazmadan kontrol
edilecek; canlı müşteri parolası sıfırlanmayacak.

Kanıtlar: `.cache/password-publish/evidence/`.
