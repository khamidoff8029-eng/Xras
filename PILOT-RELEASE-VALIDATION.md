# XRAS — pilot öncesi son doğrulama

24 Ekim 2026. Yeni özellik geliştirilmedi; mevcut üç özelliğin kalan testleri ve izole yayın paketi tamamlandı. Ana çalışma ağacı sıfırlanmadı, stash yapılmadı; mevcut Paket 13 ve Player çalışmaları korundu.

## Sonuçlar

| Kapsam | Son doğrulanmış sonuç |
| --- | --- |
| Ana çalışma ağacı backend, MP3 sonrası tam pytest | **403 test + 355 alt test başarılı; 0 hata, 0 atlama**. 85 mevcut deprecation uyarısı var. |
| İzole aday backend | **314/314 başarılı; 0 hata, 0 atlama**. Replica set ve ayrı standalone test sunucuları kullanıldı. |
| Ana çalışma ağacı frontend | **26 senaryo grubu başarılı:** göz simgesi 12, müzik kontrolü 10, MP3 yükleme/düzenleme 4. |
| İzole aday frontend | Aynı **26 senaryo grubu başarılı**, adayın kendi derlemesiyle. |
| Production build | Mevcut iki başarılı production derlemesi yeniden kullanılabildi; her ikisinin kaynak hash'i tekrar doğrulandı. Aday, doğru `6b2d9de` taban bilgisini üretmek için bağımsız olarak yeniden derlendi. |
| Ana Player | Kullanıcının bildirdiği **171/171 başarılı** sonuç ayrı kabul edildi; bu görevde yeniden çalıştırıldığı iddia edilmez. |
| İzole aday Player | **140/140 başarılı**, Windows 11/Python 3.12.10 üzerinde normal kullanıcı erişimiyle. İlgisiz geliştirme/test dosyaları taşınmadığı için ana ağaçla test sayısı farklıdır. |

MP3 testleri ID3 başlık/sanatçı/albüm, bozuk ve büyük etiketler, dosya adı fallback'i, tür/boyut kontrolleri, elle düzenleme, değişmeyen dosya/ID/playlist/schedule ilişkileri, güncellenen cihaz isimleri ve müşteri izolasyonunu içerir. Müzik kontrolü ve göz simgesi mevcut davranışları korunmuştur. Tarayıcı testleri sentetik API kullanır; ayrıca backend paketinin gerçek loopback HTTP/built-UI kabul testi geçmiştir. Gerçek kısa MP3/WAV parser kontrolleri vardır; üç saatlik alan biçimi ve tek kayıt testi kontrollü parser girdisiyle yapılmıştır. Gerçek üç saatlik medya/codec kabul testi yapılmadı. Mevcut 25 MiB sınırı korunur; daha büyük uzun kayıtlar yüklenemez.

## Bu devam çalışmasında yapılan düzeltmeler

- Ana ve aday performans testinde ses parser'ı artık süre bilgisi döndürdüğü için eski `None` mock'u gerçek parser sonucunu döndürecek şekilde düzeltildi. Heartbeat/timer ve worker engellenme assertion'ları korunur; ürün kodu gevşetilmedi.
- Adayın mevcut parola audit helper'ını çağıran eski fixture'a sentetik actor ID eklendi.
- Adayın eski built-UI testindeki sabit test origin'i, yalnızca `.invalid` HTTPS origin'lerini kabul eden build metadata okuyucusuyla değiştirildi. Testler hâlâ tamamen loopback'e yönlendirilir; dış istekler engellenir.
- Aday test runner'ına mevcut güvenli replica set/standalone altyapısı taşındı; eksik standalone testi atlanmadı.
- Aday build'inin üst dizindeki ana repo SHA'sını yanlışlıkla kullanması, derleme ortamında Git üst dizin aramasını sınırlandırıp doğrulanmış taban SHA'sını bildirmekle giderildi. Ürün build script'i değiştirilmedi.

Önceki başarısız koşular son başarılı sonuçlar olarak gösterilmedi. Ham başarısız kayıtlar `evidence/workspace-backend-before-parser-fixture-fix.log` ve `candidate-backend-before-origin-fix.*` altında korunur. Önceki kullanım limiti nedeniyle çalıştırılmadan reddedilen testler bu sayılara eklenmedi.

## Paket

Konum: `.cache/pilot-20261024/artifacts/`

- `xras-pilot-6b2d9de-source.zip`: dağıtım için incelenmiş kaynak adayı, **244 dosya**.
- `release-manifest.json`: tam taban SHA'sı, 29 değişen dosya, her kaynak dosyanın SHA-256 değeri, test kayıtları ve sınırlamalar.
- `review.diff`: incelenebilir, normalize edilmiş özellik farkları.
- `test-evidence.zip`: test logları ve hash kayıtları; dağıtım kodu değildir.
- `READ-ME-BEFORE-PILOT.md`: yayın, yedek, geri dönüş ve gerçek cihaz kabul planı.

Taban SHA: `6b2d9dea7c9324484a61fdbe2a2f0810278627ad`.

Kaynak ZIP SHA-256: `f0b36ff7a98f2b7c6cc9709dec750d202ee224c84a1031edd2c2adf30502ed7e`.

Arşiv tekrar açılarak tüm dosyaların hash'leri test edilen aday kaynaklarıyla eşleştirildi. Runtime dependency/lock dosyaları tabanla aynıdır. Paket 13 endpointleri, operasyon paneli ve ilgisiz Player/installer değişiklikleri alınmadı. Adaydaki müzik audit'i `music_audit.py` ile bağımsızdır; ortak cihaz bileşeni tabanın `/devices` sorgusunu kullanır.

29 fark; backend metadata/komut ve ortak güvenlik dosyaları, kapsamlı testler/test runner'ları, frontend ortak şifre/form/müzik bileşenleri ve ilgili sayfalar, Player'ın `player.py`/`playback.py` dosyaları ve ilgili testleriyle sınırlıdır. Kesin liste manifestte bulunur. Bu son turda ana ürün kodu değiştirilmedi; ana ağaçtaki tek kod farkı performans test fixture'ının düzeltilmesidir.

## Güvenlik

Arşive alınan 244 dosyada bilinen yerel kimlik bilgisi, private-key işareti veya yasak özel yol eşleşmesi bulunmadı. Bu tarama tüm olası sırları bulduğuna dair garanti değildir. Tabandan gelen `auth_testing.md` ve `test_reports/iteration_3.json`, `iteration_4.json`, `iteration_5.json` dosyaları kimlik bilgisi eşleşmesi nedeniyle **yalnızca dağıtım arşivinden** çıkarıldı; kaynak dosyalar silinmedi/değiştirilmedi, değerler raporlanmadı. Bu değerlerin canlıda geçerli olup olmadığı incelenmedi. `source/` hazırlık ağacını olduğu gibi yayınlamak yerine incelenmiş ZIP kullanılmalıdır.

Tüm DB testleri runner'ın oluşturduğu yeni, boş, rastgele portlu loopback MongoDB süreçlerinde yapıldı. Dotenv ve miras alınan uygulama sırları test ortamına taşınmadı. Her son koşuda `remaining_test_databases=0` ve süreç/geçici klasör temizliği doğrulandı. Canlı DB, müşteri hesabı, şifre ve Device Key değiştirilmedi.

## Yayın durumu ve kalan kapılar

Paket **test edilmiş kaynak adayıdır; henüz canlıya hazır veya Win7 sertifikalı dağıtım değildir**. Production build'ler `https://xras-build-validation.invalid` kullanır; canlıya yüklenemez. Gerçek public HTTPS origin ile yeniden derleme, doğrulanmış production yedeği/restore denemesi ve imzalı Player x86/x64 installer gerekir. Gerçek Windows 7 SP1 x86/x64 ve Windows 10 testleri yapılmadı. Win7'de TLS, Tk, codec/ses, DPAPI/SAPI, anons/ducking, zamanlama, iki panel komutları, offline/reconnect ve Exit kabul testleri kalır.

Yayın sırası: **backend → doğru origin ile frontend → gerçek cihaz/imza kabulünden sonra sınırlı pilot Player**. Yeni Player dağıtıldıysa geri dönüş sırası: **Player → frontend → backend `6b2d9de`**. Additive alanları topluca silmeyin; normal kod geri dönüşü için tüm DB'yi eski yedeğe döndürmeyin. Yedekten sonraki müşteri işlemlerinin kaybını önleyecek ayrı veri kurtarma planı gerekir. Ayrıntılar paket README'sindedir.

Commit, push, Render deploy veya servis/auto-deploy ayarı değişikliği yapılmadı. Kalan başarısız test yok; kalan sınırlamalar gerçek cihaz, doğru production yapılandırması, yedek doğrulaması ve imzalı dağıtım kapılarıdır.
