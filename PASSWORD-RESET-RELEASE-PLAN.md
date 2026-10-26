# Yönetici parola sıfırlama — güvenli yayın adayı

23 Ekim 2026. **Yerel aday hazır; canlı yayın ve parola değişikliği onaylanmadı.**
Hedef: Bereketli Home Başakşehir'in mevcut yönetici hesabını merkez panelden
sıfırlamak. Müşteri/kullanıcı ID'si, e-postası ve canlıdaki hesap sayısı henüz
doğrulanmadı; isimden ID türetilmedi, hiçbir üretim hesabı değiştirilmedi.

## Git ve izolasyon

HEAD ve kullanıcı tarafından belirtilen canlı taban aynı:
`e8497b232cbf36413e51e8b0f12aceaffda0a3a9`.
Commit başlığı: Complete XRAS packages 10–12: performance, CORS security and JWT test clock fix.
Bu eşleşme yerel Git'te doğrulandı; Render'ın gerçekten bu SHA'yı çalıştırdığı
bağlı hesap erişimi olmadan bağımsız doğrulanmadı.

Çalışma ağacında Paket 13, Player, güvenlik hazırlıkları ve diğer değişiklikler
vardı. Stash/reset/checkout/stage yapılmadı. İzole aday `git archive` ile tabandan
çıkarıldı; yalnız aşağıdaki özellik dosyaları aktarıldı/uyarlandı:

- backend/server.py: müşteri kapsamlı manager listesi, güvenli 422 yanıtı,
  yalnız parola değişikliğinde bağımsız denetim yardımcısına çağrı.
- backend/password_audit.py: Paket 13 gerektirmeyen parola denetim kaydı.
- frontend/src/pages/Customers.jsx
- frontend/src/components/FormDialog.jsx
- frontend/src/components/ManagerPasswordDialog.jsx
- backend/tests/test_manager_password.py
- backend/tests/test_password_release_audit.py
- backend/tests/test_package1_regressions.py: doğrudan fonksiyon çağıran iki
  fixture'a gerçek yetkili HTTP oturumundaki gibi actor ID eklendi; assertion'lar korunur.
- frontend/scripts/check-manager-password.py

Kaynak ağacı: `.cache/password-release-e8497b2-v2/source/`.
İncelenecek paket: `.cache/password-release-e8497b2-v2/artifacts/`.
Özelliği taşıyan patch, manifest ve test kanıtları ZIP'e alınır; bütün kirli
çalışma ağacı veya bütün baseline kaynak arşivi yayın paketine alınmaz.
Git bilgisi içeren worktree oluşturulmadı; ana repo/index değişmedi.

## Bağımlılıklar ve sözleşme

Python/FastAPI/Pydantic/bcrypt/PyJWT/Motor ve React/Radix/axios/sonner/lucide
bağımlılıkları tabanda zaten vardır. requirements.txt, package.json ve lockfile
içerikleri tabanla aynıdır; yeni runtime paketi veya lock değişikliği yoktur.
Yerel frontend build'inde aynı lock'a ait mevcut node_modules junction ile
kullanıldı; bu link ve node_modules yayın arşivine dahil edilmez.

Taban zaten `PATCH /api/users/{uid}` için require_xras, bcrypt hash, parola
politikasını ve aynı Mongo güncellemesinde token_version artışını içerir.
Mevcut kullanıcılar için ADMIN_PASSWORD ortam değişkenini değiştirmek reset
değildir. Bu özellik secret/env değişikliği veya global JWT rotasyonu gerektirmez.

Yeni `GET /api/customers/{cid}/managers`, yalnız merkez yöneticisine o müşterinin
aktif/pasif manager hesaplarını id/ad/e-posta/aktiflik alanlarıyla verir.
Şifre/hash ve diğer tenant hesapları verilmez. Birden fazla hesapta kullanıcı
seçimi gerekir; ilk/aktif hesaba sessizce reset yapılmaz.

Form yalnız seçilen ID'ye `{password: yeni_değer}` gönderir; müşteri/aktiflik
alanlarını birlikte güncellemez. Şifre tekrarı kontrol edilir, iki alan
maskelidir; iptal, başarı, hata veya hesap seçimi değişiminde temizlenir.
Parolalar localStorage'a, denetim kaydına ve 422 input/ctx alanlarına yazılmaz.

Bağımsız audit yardımcısı, parola yazımından önce kimlikler ve pending intent
oluşturur. Intent yazılamazsa parola değişmez (503). Parola hash'i ve oturum
sürümü tek atomik update içindedir. Final audit yazılamazsa pending kayıt kalır;
başarılı parola yazımına sahte rollback bildirimi verilmez. Bu yeni yardımcı
yalnız adayda bulunur; ana çalışma ağacındaki Paket 13 audit kodu değiştirilmedi.
`audit_events` koleksiyonuna yazma yetkisi yayın öncesi doğrulanmalıdır. Şema
backfill/migrasyonu yok; yeni koleksiyonun oluşturulması ilk parola işlemindedir.

| Frontend | Backend | Sonuç |
|---|---|---|
| e8497b2 | Aday | Eski CRUD ve giriş sözleşmeleri korunur |
| Aday | Aday | Gerçek built UI + gerçek ASGI + sentetik DB ile uçtan uca PASS |
| Aday | e8497b2 | Yeni liste ucu yok (404); UI hata gösterir ve parola yazımı yapmaz |

Bu nedenle **önce backend, sonra frontend** yayınlanmalıdır. İki servis aynı
incelenmiş patch'in aynı gelecekteki commit SHA'sından üretilmelidir.

## Test kanıtları

- İzole e8497b2 + özellik adayı: **44/44 backend test PASS, 0 fail/error/skip**.
  Yetki/tenant, aktif-pasif hesap, hash/parola sınırları, API/audio oturum iptali,
  eski parola reddi/yeni giriş, eşzamanlı token_version artışı, audit arızaları,
  mevcut PATCH/rol/giriş regresyonları dahil.
- İzole frontend production build: PASS, Node 24.20.0; test origin'i
  `https://example.invalid`. Bu build canlıya yüklenecek artifact değildir.
- Yerel Edge UI: hesap seçimi, maskeleme, uyuşmayan tekrar, iptal/temizleme,
  başarı, kayıt hatası, hesapsız müşteri ve listeleme 404 durumları PASS.
- Built frontend ile aynı aday backend arasında gerçek ASGI uçtan uca test:
  parola yazımı 200, eski oturum 401, yeni giriş 200, audit success. Test DB'si
  sentetiktir; gerçek Mongo/Render/üretim yük testi değildir.
- İlk iki baseline unit fixture'ı actor ID içermediğinden audit gereksinimiyle
  hata verdi; yalnız bu fixture girdileri düzeltildi. Önceki başarısız denemeler
  son PASS sonuçları gibi raporlanmadı; testler atlanmadı veya silinmedi.

Kanıtlar artifact dizinindeki backend-tests.txt, frontend-build.txt,
frontend-backend-contract.json ve release-manifest.json dosyalarındadır.

## Render servisleri: bilinen ve bilinmeyen

Repo render.yaml ve frontend/RENDER.md, mevcut frontend'i **xras-1 Static Site**
olarak tanımlar: rootDir=frontend, build=`npx --yes npm@11.19.0 ci && npx --yes npm@11.19.0 run build`,
publish=build, NODE_VERSION=24.20.0; REACT_APP_BACKEND_URL Render'da dışarıdan verilir.
Bu kayıt canlı dashboard doğrulaması değildir; servis ID/domain tahmin edilmedi.

Backend ayrı mevcut servistir; blueprint'te tanımlı değildir. Backend service
ID/ad/domain/branch/start command, aktif deploy ID, environment group ve DB
bağlantı topolojisi bu oturumda doğrulanamadı. Kod tabanından beklenen çalışma
rootDir=backend ve `uvicorn server:app --host 0.0.0.0 --port $PORT` biçimindedir;
mevcut Render komutu görülmeden değiştirilmemelidir.

Yerel dotenv'ten yalnız kamuya açık origin alanları filtrelenerek incelendi:
frontend adresi loopback geliştirme adresidir; canlı backend adresi çıkmadı.
Secret değerleri okunup çıktıya basılmadı, değiştirilmedi veya pakete alınmadı.
Render bağlantısı mevcut değil; servis listesini/deploy durumunu okuyabilmek için
Render hesabına erişim sağlanmalıdır. Hiçbir Render ayarı değiştirilmedi ve
bilinmeyen alan adlarına sağlık isteği gönderilmedi.

## Yayın kapıları — uygulanmadı

1. Salt okunur servis doğrulaması: gerçek backend ve frontend service ID,
   aktif SHA/deploy ID, repo/branch/rootDir/build/start komutları ve auto-deploy
   durumu tespit edilir. Beklenen backend origin'iyle frontend derleme değeri,
   backend CORS allowlist'i karşılaştırılır. Secret değerleri raporlanmaz.
2. Yetkili operatör gerçek müşteri ID'sini, manager ID/e-postasını/rolünü ve
   aktiflik durumunu merkez panelden okur. İsim benzerliğinde veya çoklu hesapta
   işlem durur; tek hedef açıkça seçilir. Müşteri hesabı yoksa yeni hesap açılmaz.
3. **Ayrı onay: yedek erişimi/oluşturma.** Üretim DB sağlayıcısında şifreli
   snapshot ve geri yükleme noktası alınır; izole ortamda restore kanıtı sağlanır.
   En az users ve audit_events tutarlı korunmalı; hash'ler hassastır, bu repoya
   veya release ZIP'ine konmaz. Medya/saklama sistemi değişmiyor; yanlışlıkla
   müşteri/cihaz kayıtlarının restore ile geri alınmayacağı planlanır.
4. **Ayrı onay: incelenmiş patch'in yalnız e8497b2 tabanlı izole branch'e
   uygulanması, commit ve push.** Ana kirli çalışma ağacı topluca stage edilmez.
   Push öncesi Render auto-deploy durumu onaylanır; push kendiliğinden deploy
   başlatabilir. Bu oturumda branch/commit/push yapılmadı.
5. **Ayrı onay: backend deployment.** Mevcut env/JWT/DB/storage değerleri korunur;
   require_xras ve audit_events yazma koşulları doğrulanır. /api/health/live ve
   /api/health/ready 200 beklenir; hazır olmama/5xx/401 artışında ilerlenmez.
   Yetkili read-only manager listesi ve yetkisiz 401/manager 403 doğrulanır.
   Gerçek production login denemeleri son-giriş/lock sayaçlarını etkileyebilir;
   parola reseti öncesi yazan smoke testleri ayrıca onaylanmalıdır.
6. **Ayrı onay: frontend deployment.** Aynı onaylı revision ve gerçek mevcut
   HTTPS backend origin'iyle yeniden build edilir; example.invalid test build'i
   kullanılmaz. /musteriler doğrudan açılış/refresh, CORS, doğru manager listesi,
   iptal akışı ve hata ekranı kontrol edilir; parola alanı henüz kaydedilmez.
7. **Ayrı onay: yalnız Bereketli Home Başakşehir'in seçilen mevcut manager
   parolasının sıfırlanması.** Yeni benzersiz parola güvenli parola yöneticisinde
   hazırlanır; komut satırına/loga/repo/rapora yazılmaz. Hesap sahibiyle güvenli
   teslim şekli kararlaştırılır. Mevcut merkez oturumu ile panelde bir kez işlem
   yapılır; ağ yanıtı belirsizse kör tekrar yerine durum doğrulanır.
8. Onaylı işlev kabulünde eski manager API/audio token'ları 401, yeni giriş ve
   aynı tenant yetkileri doğrulanır. Başka müşteri, aktiflik ve Device Key
   değişmemeli. JWT veya cihaz anahtarlarını döndürmek bu görevin parçası değildir.

## Geri dönüş planı

Yayın öncesi her iki servisin geri dönülebilir önceki başarılı deploy ID'si ve
artifact saklama durumu doğrulanır. Önce frontend eski sürüme, gerekirse backend
e8497b2 artifact'ine döndürülür; frontend yeni kalırken backend'i önce geri almak
yeni manager-listesi ucunu kaldırır. Production env değerleri değişmediği halde
rollback'in hangi env/group/start/health ayarlarını yeniden kullandığı kontrol edilir.

Kod rollback'i DB'yi geri almaz. Parola sıfırlanmışsa eski hash veya düşük
token_version geri yüklenmez; bu eski oturumları yeniden geçerli kılabilir.
Gerekirse mevcut token_version'dan ilerleyen yeni yetkili reset yapılır ve ayrı
onay alınır. Tüm DB snapshot'ı rutin kod rollback'i olarak restore edilmez.

Render Dashboard rollback'i auto-deploy'u kapatabilir; API rollback'i kapatmaz.
Auto-deploy durumu operatörce kontrol edilir; bu hazırlıkta ayar değiştirilmedi.
Artifact retention/plan koşulları ve static-site rewrite/header ayarlarının
rollback kapsamı dashboard'da doğrulanmalıdır.

Kaynaklar: [Render deployment](https://render.com/docs/deploys),
[health checks](https://render.com/docs/health-checks),
[rollback kapsamı ve auto-deploy](https://render.com/docs/rollbacks).

**Karar:** Yerel kod/sözleşme doğrulaması tamamlandı. Canlı servis/hesap/yedek
doğrulamaları ve açık commit/push/deploy/reset onayları olmadan yayın yapılmaz.
