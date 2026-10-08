# XRAS — Paket 5: Gerçek MongoDB kabul testleri

Tarih: 8 Ekim 2026. Paket 1–4 mevcut çalışma ağacı korunmuştur.

## Sonuç

İzole gerçek MongoDB replica setinde backend kabul ve regresyon koşusu: **205 TOTAL, 204 PASS, 0 FAIL, 1 SKIP**. Yeni Paket 5 testleri dahil koşu 25,653 saniyede tamamlandı. Test edilen senaryolarda uygulama hatası bulunmadı; backend üretim kodunda değişiklik gerekmedi.

Bu sonuç tek düğümlü yerel replica set kabulüdür; production ortamı sertifikasyonu değildir.

## İzolasyon ve bağlantı

- Kurulu MongoDB 8.3.9 binary kullanıldı. Mevcut MongoDB Windows servisi yeniden yapılandırılmadı veya durdurulmadı.
- Ayrı süreç, geçici `xras-package5-*` veri dizini, yalnız `127.0.0.1:27185`, replica set `xrasPackage5` kullanıldı. Kimlik bilgisi kullanılmadı.
- `hello`: writable primary=true, maxWireVersion=28, logicalSessionTimeoutMinutes=30. Gerçek transaction desteği yalnız metadata ile değil aşağıdaki mutation/rollback testleriyle de sınandı.
- Her test kendi UUID isimli veritabanını oluşturdu ve yalnız kendi veritabanını sildi. Uygulamanın `db` nesnesi test süresince bu veritabanına yönlendirildi.
- Son koşudan sonra izole instance üzerinde `xras_*` veritabanı listesi boş olarak doğrulandı; test süreci MongoDB shutdown komutuyla kapatıldı. Geçici runtime dizini/logları production verisi içermez ve silinmedi.
- Runner dotenv yüklemeyi kapatır ve inherited environment yerine sentetik test ayarları kullanır. `.env`, şifreler ve korunan dosyalar okunmadı/değiştirilmedi. Gerçek müşteri ve production veritabanlarına bağlanılmadı.

## Çalıştırılan kontroller

| Alan | Kanıt / sonuç |
|---|---|
| Müşteri cascade transaction | Başarılı silme, diğer tenant kayıtlarının aynı kalması, cihaz mevcutken 409 ve kayıtların korunması: PASS |
| Cascade rollback | Files, branches, playlists, tracks, announcements, schedules, login_attempts, users ve customer aşamalarında enjekte edilen hata sonrası tüm snapshot'ın korunması: PASS |
| Track rollback | Track silme/file retirement sonrasında playlist güncelleme hatası; track, dosya ve playlist ilişkisinin geri alınması: PASS |
| İlişki yarışları | 10 yarış türü × delete-first/write-first = 20 gerçek Mongo test metodu: PASS |
| Müşteri silme/çocuk oluşturma yarışı | Branch, device, track, playlist, announcement, schedule, file, user için iki sıra = 16 alt senaryo: PASS |
| Eşzamanlı cihaz oluşturma | Aynı şubeye 8 işlemden 1 başarı, 7 adet 409, DB'de tek cihaz: PASS |
| Eşzamanlı login sayaçları | Tek identifier kaydı ve atomik sayaç kontrolü: PASS |
| Tenant ve rol | XRAS/Manager sınırları, foreign tenant reddi, tenant filtreli liste, Device Key üretme/döndürme/geçersizleştirme: PASS |
| Veri bütünlüğü | Eksik track ve yabancı şube referanslarının reddi, reddedilen mutation sonrası customer/branch/device/playlist/announcement/track/schedule snapshot'larının aynı kalması: PASS |
| Paket 4 gerçek DB sözleşmeleri | Pasif şube delete/recreate politikası, pasif müşteri reddi, aktif cihaz oluşturma/silme, eski key reddi, geçersiz heartbeat'te DB değişmemesi, legacy/telemetry heartbeat ve ortak dashboard/list status: PASS |
| Paket 1–4 backend regresyonları | Mevcut audit/security/relationship/storage/readiness/seed kontrolleri tam runner içinde: PASS |

20 ilişki yarışı: şube silme ile cihaz oluşturma/atama; track silme ile playlist güncelleme; playlist silme ile cihaz atama; playlist/anons silme ile schedule oluşturma/güncelleme; şube/cihaz silme ile anons target güncelleme. Gerçek Mongo transaction mekanizması kullanıldı; eşzamanlı başlangıç sırası test event'leriyle kontrol edildi. Bu sınırlı senaryolar bütün olası interleaving'leri veya yüksek yük davranışını kanıtlamaz.

## Koşular ve yeniden çalıştırma

1. Mongo yapılandırılmadan mevcut baseline: **197 TOTAL / 154 PASS / 0 FAIL / 43 SKIP**.
2. İzole replica set ile mevcut suite: **197 TOTAL / 196 PASS / 0 FAIL / 1 SKIP** (22,960 saniye).
3. Sekiz yeni gerçek Mongo kabul metodu dahil son suite: **205 TOTAL / 204 PASS / 0 FAIL / 1 SKIP** (25,653 saniye).

Sekiz yeni test: Paket 4 Contracts sınıfının yedi davranış testi gerçek Motor veritabanı fixture'ıyla tekrar çalıştırılır; ek bir test foreign/missing referans reddi ve snapshot bütünlüğünü sınar. Test metodu sayısı ile parametreli alt senaryo sayıları ayrı tutulmuştur.

İzole writable replica set yeniden başlatıldıktan sonra:

```powershell
backend/.venv/Scripts/python.exe -B -u backend/scripts/check_package3.py --local-mongo 'mongodb://127.0.0.1:27185/?replicaSet=xrasPackage5'
```

Mevcut `check_package3.py` adı korunmuştur; discovery Paket 5 testlerini de bulur. URI yalnız kimlik bilgisiz loopback bağlantısı olmalıdır; mevcut müşteri/production instance'ı kullanılmamalıdır. Test replica seti görev sonunda kapatılmıştır.

## SKIP ve sınırlar

- Tek runner SKIP: `test_real_standalone_refuses_delete_without_modifications`; ayrı gerçek standalone instance yapılandırılmadı. Standalone davranışının mevcut sentetik regresyonları geçti; bunlar gerçek standalone kabulü sayılmaz.
- Çok düğümlü replica-set failover, primary kaybı, network partition, majority dayanıklılığı ve sharded cluster: SKIP; tek düğümlü yerel test topolojisi kullanıldı.
- Production Mongo sürümü/FCV/ACL/TLS ve gerçek deployment bağlantısı: SKIP; production erişimi yapılmadı.
- Gerçek storage sağlayıcısı, HTTPS audio ve provider DELETE: SKIP; bu çalışmada dış storage kullanılmadı.
- Gerçek Windows 7/10/11 saha kabulü: SKIP; Player/launcher/dependency kodu değiştirilmedi. Önceki destek kapsamı ve saha kabul sınırlamaları aynen korunur.
- Frontend tarayıcı/build testleri bu backend görevinde tekrar çalıştırılmadı; yeni frontend kabul sonucu iddia edilmez.

## Değişiklikler ve koruma

- Yeni `backend/tests/test_package5_mongo.py`: izole gerçek Mongo üzerinde sekiz kabul testi.
- Yeni `PRODUCTION-PACKAGE5.md`: bu rapor.
- Paket 1–4 kaynakları, dependency/lockfile, Windows Player ve korunan dosyalar değiştirilmedi. Commit, push veya deploy yapılmadı.
- `git diff --check`: PASS; mevcut dosyalarda yalnız Git LF/CRLF bilgilendirmeleri görüldü.
