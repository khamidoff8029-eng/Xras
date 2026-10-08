# XRAS — Paket 9: Entegrasyon ve kabul testi raporu

Tarih: 8 Ekim 2026. Proje: `C:\faz\yinede yenı\app`.

**Karar: Yerel entegrasyon ve regresyon testleri başarılı; ticari üretim kabulü tamamlanmadı.**
Gerçek HTTPS/bulut storage, fiziksel Windows kabulü, Türkçe TTS ve imzalı
güncelleme doğrulanmadan genel production PASS verilemez.

## Ortam ve izolasyon

- Host: Windows 11 Pro x64, `10.0.26200`; test Python'u 3.12.10.
- MongoDB 8.3.9, `xrasPackage6` adlı gerçek, tek üyeli replica set; writable primary,
  wire version 28, session desteği 30 dakika. Runner rastgele loopback portunda
  kendi `mongod` sürecini ve geçici veri dizinini oluşturdu.
- Her gerçek Mongo testi ayrı `xras_*_test_<uuid>` veritabanında çalıştı.
  Sonuç: kalan test veritabanı **0**; runner'ın Mongo süreci kapandı ve veri dizini temizlendi.
  Mevcut Mongo servisine veya production müşteri verisine bağlanılmadı.
- Gerçek Uvicorn HTTP sunucusu ve gerçek Player `urllib` istemcisi kullanıldı.
  Startup/lifespan kapalıdır; fixture yalnız sentetik kullanıcı/veri oluşturur.
- Object Storage için ayrı, yalnız loopback'te çalışan HTTP protokol fixture'ı
  kullanıldı. Backend'in gerçek `requests` init/PUT/GET ve stream kodu çalışır;
  sağlayıcı yanıtları fixture'dır. **Gerçek bulut sağlayıcısı değildir.**
- Temiz production frontend, kaynak allowlist'iyle geçici dizinde `npm ci`,
  bağımlılık grafiği kontrolü ve build ile üretildi. `.env` kopyalanmadı.
  Tarayıcı: headless Microsoft Edge. Gerçek API kabulünde build'in
  `https://backend.example.invalid/api/…` adresleri sahip olunan loopback backend'e
  yönlendirildi; JSON iş yanıtları taklit edilmedi. Test proxy'si CORS başlığını
  verir. Bu düzen **gerçek HTTPS, sertifika veya production CORS kabulü sağlamaz**.
- `dotenv.load_dotenv` runner'da devre dışıdır. Uygulama ortamı sentetiktir;
  Playwright için yalnız Windows sistem dizini değişkenleri korunur.

## Bu turda çalıştırılan sonuçlar

| Test grubu | Sonuç | Sınır |
|---|---|---|
| Backend + gerçek Mongo + yeni network/panel kabulü | **254 PASS, 0 FAIL, 1 SKIP; toplam 255** | Son tur 53.508 saniye |
| Windows Player tam unittest suite | **133 PASS, 0 FAIL, 0 SKIP** | 12.124 saniye, bu Windows 11 hostu |
| Temiz frontend bağımlılık grafiği ve production build | **PASS** | npm deprecation uyarıları mevcut |
| Paket 1 frontend browser regresyonu | **24 senaryo PASS**, ek CSP kontrolü PASS | Bu regresyonların API yanıtları sentetik |
| Paket 4 frontend browser regresyonu | **21 senaryo PASS** | Sentetik API, retry/iptal/form ilişkileri |
| Paket 6 frontend browser regresyonu | **6 senaryo PASS** | Sentetik API, yayın/hedef/zamanlama |
| Paket 7 frontend browser regresyonu | **6 senaryo PASS** | Sentetik API, telemetry/offline/kota |
| Mevcut TEST EXE installer regresyonu | **PASS** | Native Windows 11; production kimliği kullanılmadı |

Backend SKIP: ayrı standalone Mongo reddi testi; bu runner yalnız replica set kurar.
Bu atlama gerçek replica-set testlerinin atlandığı anlamına gelmez.
PowerShell'in stderr yönlendirmesi `NativeCommandError` etiketleri üretmiştir;
unittest'in nihai `OK`, sıfır FAIL ve runner sayıları test sonucunu belirler.

## İsteklere göre kabul durumu

| Akış | Doğrulanan davranış | Kabul durumu |
|---|---|---|
| Müşteri → şube → cihaz → eşleştirme | Gerçek panel girişi ve formlar gerçek backend/Mongo'ya yazdı. Bir defalık key dialog'u doğrulandı; gerçek Player config müşteri/şube kimliklerini doğruladı. | Yerel entegrasyon PASS; kurulu Player'ın gerçek backend'e ilk UI eşleştirmesi saha kabulünü bekler |
| Müzik yükleme → playlist → Player | Panelden multipart WAV upload, storage HTTP PUT, Mongo file ilişkisi, playlist track seçimi ve cihaz playlist ataması; Player GET stream'i byte-for-byte doğrulandı. İndirilen WAV native Windows MCI'de ses 0 ile açılıp kapandı. | Yerel entegrasyon PASS; gerçek MP3/M4A/codec/hoparlör ve cloud kabulü bekler |
| Normal ve zamanlı anons | Gerçek HTTP upload/broadcast veya schedule oluşturma → Player olay listesi → dosya indirme → prepare/start/completed ACK → tekrar listede görünmeme. Zamanlı test saati deterministik fixture'dır. Önceki yayın/race/dedup testleri de tekrar geçti. | Network/teslim protokolü PASS; bu yeni testte ACK ses çalınmış olduğunu ölçmez |
| Acil anons | Player gerçek HTTP staff login → reserve → start → completed → tekrar completed; kota yalnız bir defa arttı. Regresyonda eşzamanlı rezervasyon, limit, personel iptali ve tenant sınırları geçti. | Protokol/kota PASS; Türkçe ses üretimi ve sahada duyulması bekler |
| Kısma/geri yükleme/uzak ses | Regresyonda normal anons 60→12→60, acil öncelik/pause/resume ve ses revision davranışları geçti. Yeni gerçek HTTP cihaz volume PATCH=73, Player config=73 doğrulandı. | Mantık/protokol PASS; gerçek hoparlör ses seviyesi kabulü bekler |
| Kesinti ve yeniden bağlanma | Sahip olunan HTTP dinleyicisi durduruldu; Player config başarısız oldu; aynı portta yeniden açılınca playlist/config geri geldi, Mongo ve object verisi korundu. Player regresyonunda cache/reconnect ve lease expiry fail-closed geçti. | Yerel dinleyici restart PASS; tam backend süreç crash/restart, gerçek internet/Wi-Fi ve uzun kesinti saha kabulü bekler |
| Pasif scope ve yetki | Pasif müşteri/şube 403; geçersiz/yenilenen eski Device Key 401; auth olmadan panel API 401. Tam regresyonda manager/xras tenant, token/role ve yetkisiz erişim kontrolleri geçti. | Test kapsamı PASS |
| Mongo bütünlüğü/eşzamanlılık | Yeni network testinde aynı şubeye eşzamanlı iki cihaz isteği 201/409 ve tek kayıt; gerçek transaction/ref integrity/rollback, delete-vs-create ve acil kota/ACK race regresyonları geçti. | Gerçek tek üyeli replica-set PASS; çok üyeli failover/yük/backup restore kabulü bekler |
| Gerçek HTTPS ve Object Storage | Ayrı, erişimi onaylı test ortamı verilmedi. Gerçek Device Key veya sağlayıcı credential kullanılmadı. TLS/certificate/redirect fail-closed regresyonları geçti. | **TEST EDİLMEDİ**, sağlayıcı erişimi PASS sayılmadı |

## Windows ve installer

| Hedef | Gerçek durum |
|---|---|
| Windows 7 SP1 x86/x64 | **Fiziksel test yapılmadı; legacy EXE üretilmedi. Uyumluluk PASS yok.** Python 3.8.10/Win7 build ortamı yok. Kaynak Python 3.8 hedefi ve legacy dosyaları korundu. |
| Windows 10 x86/x64 | **Fiziksel kabul testi yapılmadı. PASS yok.** Modern installer minimum OS politikası vardır; x86 build bu turda üretilmedi. |
| Windows 11 x64 | Bu hostta native Tk/DPAPI/mutex/MCI ve installer testleri PASS. **Ayrı fiziksel saha kabulü yapılmadı; Windows 11 genel uyumluluk PASS yok.** |
| Python kurulu olmayan temiz cihaz | Bundled runtime ve Python'suz PATH testi mevcut installer testinde geçti; hostta Python vardır. **Temiz cihaz testi yapılmadı.** |
| Türkçe TTS | **Gerçek cihaz doğrulaması BEKLİYOR.** İngilizce native TTS regresyonu Türkçe kabulün yerine geçmez. |

Legacy için ek kritik bulgu: mevcut aday pin `PyInstaller==5.13.2`'nin
[resmi gereksinimleri](https://pyinstaller.org/en/v5.13.2/requirements.html)
Windows 8 ve üzerini belirtir. Win7 hedefli profil tek başına desteklenmiş bir
build zinciri değildir. Uygun bootloader/toolchain, UCRT, Tk, TLS ve ses bağımlılıkları
Win7 SP1 ortamında doğrulanmalı; doğrulanmamış sürüm değişikliği yapılmadı.
[Python 3.8.10](https://www.python.org/downloads/release/python-3810/) artık
desteklenmez ve güvenlik güncellemesi almaz. Modern Python eski sürüme düşürülmedi.
Hosttaki kurulu yorumlayıcılar `py -0p`: 3.12 x64 ve 3.14 x64.
Legacy build probe tamamlanmış bir build sonucu vermedi; başarı sayılmadı.

Korunan test kurulumu:
`dist/package8/modern-x64/0.8.0/test-release/XRASPlayer-Setup-0.8.0-modern-x64.exe`.
SHA256: `e1f51973831bb491354bb1d670111eece5cd4e718e4471f8861fe582fbc9fc1b`.
Bu **imzasız TEST** dosyasıdır; production dağıtımı değildir. Player runtime bu
pakette değişmediği için mevcut kabul edilmiş artefakt yeniden kullanıldı.

Installer kontrolü: çalışan TEST mutex'i kurulum engeli, per-user kurulum,
autostart registry, frozen EXE iki ayrı süreçte açma/DPAPI koruma, repair,
kaldırma + cihaz ayarlarını koruma, kaldırma sonrası yeniden kurma geçti.
Teste ait registry ve kurulum dosyaları temizlendi. **Gerçek Windows reboot/logon
yapılmadı**; süreç yeniden açma reboot PASS değildir.

## Kritik kalan riskler ve ticari hazırlık

1. Ayrı staging ortamında gerçek HTTPS certificate/hostname, CORS, proxy,
   object storage init/upload/stream, tenant izolasyonu ve provider hata davranışı
   kabul edilmeli. Yerel protokol fixture'ı provider entegrasyonunu sertifikalamaz.
2. Win7 için uygun ve doğrulanmış build zinciri henüz yoktur; EOL OS/runtime
   güvenlik riski ticari kabul engelidir. Win7/10/11 fiziksel matris, gerçek reboot,
   restricted user, tray, DPI, codec/driver, uzun kesinti ve Türkçe TTS bekler.
3. İmzalı production installer/güncelleme, signer thumbprint doğrulaması ve
   signing operasyonu uçtan uca kabul edilmedi. İmzasız güncelleme otomatik
   çalıştırılmamalıdır; mevcut doğrulama/fail-closed regresyonları geçti.
4. Tam backend süreç restart/başlangıç, çok üyeli Mongo failover,
   backup/restore, hedef yük ve uzun süreli izleme kabulü tamamlanmadı.
5. EXE paketleme tam tersine mühendislik koruması sağlamaz; bytecode ve runtime
   incelenebilir. Sunucu tarafı yetki ve gizli bilgileri pakete koymama gereklidir.

**Ticari karar:** İzole pilot hazırlığı için güçlü yerel test kanıtı vardır;
genel ticari dağıtım ve özellikle Win7 uyumluluk taahhüdü için yeterli kabul
kanıtı yoktur. Yukarıdaki işler kapanmadan üretime hazır olarak etiketlenmemelidir.

## Değişiklikler, kanıt ve tekrar çalıştırma

- Yeni: `backend/tests/test_package9_network.py` — gerçek HTTP + gerçek Mongo
  + yerel storage contract, panel/Player kabul testleri.
- Güncellenen: `backend/scripts/check_package3.py`, `check_package6.py` —
  isteğe bağlı açık frontend artifact parametresi ve Playwright sistem dizinleri.
- Güncellenen: `windows-player/packaging/README.md` — resmi legacy minimum OS bulgusu.
- Ürün backend/frontend/Player runtime kodu bu pakette değiştirilmedi;
  regresyonda doğrulanmış ürün hatası bulunmadı.
- Ham günlükler: `.cache/package9-evidence/` altında `backend.txt`, `player.txt`,
  `frontend-build.txt`, `frontend-browser1/4/6/7.txt`, `installer.txt`.
  Installer ayrıntıları: artefakt dizinindeki `installer-test-results.json`
  ve `smoke-*.json`. Günlükler yerel test kanıtıdır; bulut/saha PASS değildir.

```powershell
# Önce .env kopyalamayan temiz build; çıktıda belirtilen build yolunu kullanın.
backend/.venv/Scripts/python.exe -B -u frontend/scripts/check-package2-clean.py
backend/.venv/Scripts/python.exe -B -u backend/scripts/check_package6.py --mongod 'C:\Program Files\MongoDB\Server\8.3\bin\mongod.exe' --frontend-build '<temiz-build-dizini>'
# Windows Player çalışma dizininden, native Windows erişimiyle:
../backend/.venv/Scripts/python.exe -B -m unittest discover -s tests
# Proje kökünden:
backend/.venv/Scripts/python.exe -B windows-player/packaging/check_installer.py dist/package8/modern-x64/0.8.0/test-release
backend/.venv/Scripts/python.exe -B frontend/scripts/check-package1-browser.py --production-dir '<temiz-build-dizini>'
backend/.venv/Scripts/python.exe -B frontend/scripts/check-package4-browser.py '<temiz-build-dizini>'
backend/.venv/Scripts/python.exe -B frontend/scripts/check-package6-browser.py '<temiz-build-dizini>'
backend/.venv/Scripts/python.exe -B frontend/scripts/check-package7-browser.py '<temiz-build-dizini>'
```

Frontend build parametresi verilmezse yalnız yeni panel kabul testi açıkça SKIP
olur. Native Edge/MCI/DPAPI testleri normal Windows erişimi gerektirir.

Paket 1–8 kaynakları ve mevcut değişiklikler korundu. Önceden silinmiş
`frontend/yarn.lock` geri getirilmedi. Git reset/clean/restore, commit, push veya
deploy yapılmadı. `.env`, gizli bilgiler, korunan dosyalar ve production verisi
okunmadı/değiştirilmedi. Başarılar yalnız yukarıdaki doğrulanmış kapsam için verildi.
