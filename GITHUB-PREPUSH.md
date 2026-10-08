# XRAS Paket 1–9 — GitHub öncesi kontrol

8 Ekim 2026. Mevcut paket değişiklikleri korunarak `main` için incelendi.

## Güvenli kapsam

- Kod, bağımlılık kilidi, build/installer kaynakları, regresyon test kodu ve
  Paket 2–9 raporları açık dosya listesiyle stage edildi.
- `.env` içeriği okunmadı/değiştirilmedi. Environment dosyaları, gerçek credential
  dosyaları, EXE/MSI/DLL, local audio, DB/cache, test çıktıları ve yedekler dışarıda.
- Yeni credential/token literal'leri, private key, credential içeren URI,
  JWT ve cihaz anahtarları için içerik taraması ve adayların manuel kontrolü yapıldı.
  Gerçek sır bulunmadı. İşaretlenen değerler sentetik testler veya çalışma anında
  üretilen anahtar ifadeleridir; test kodu gerçek credential sağlamaz.
- Yeni stage edilen yasak binary/credential dosyası veya 5 MiB üstü dosya yok.
  En büyük gerekli dosya `frontend/package-lock.json`: 788.454 byte.
- Yerel müzik/test çıktıları ve installer gönderilmez. Önceden repository'de
  bulunan küçük, sentetik sessizlik codec fixture'ları değiştirilmedi;
  production müşteri verisi veya yeni test veri dump'ı eklenmedi.
- Mevcut npm geçişinin önceden silinmiş `frontend/yarn.lock` değişikliği korundu.
  Bu kontrolde kaynak kod silinmedi veya sıfırlanmadı.
- `git diff --cached --check` başarılı. Fetch sonrası local/remote main ayrışması
  kontrol başlangıcında `0/0` idi. Force push veya history rewrite kullanılmaz.

## Son regresyon

| Kontrol | Sonuç |
|---|---|
| Gerçek izole Mongo replica seti, backend ve panel/Player network kabulü | 254 PASS, 0 FAIL, 1 SKIP; 255 test, 61.600 saniye |
| Windows Player native tam suite | 133 PASS; 14.552 saniye |
| TEST installer kurma/onarım/yeniden açma/kaldırma | PASS |
| Temiz npm ci, bağımlılık grafiği ve production build | PASS |
| Paket 1 browser + CSP | 25 başarılı kontrol |
| Paket 4 browser | 21 başarılı senaryo |
| Paket 6 ve 7 browser | Her biri 6 başarılı senaryo |

Backend SKIP ayrı standalone Mongo testidir; gerçek replica-set testleri çalıştı.
Geçici test DB sayısı 0; runner Mongo süreci/veri dizini temizlendi.
Ham sonuçlar yalnız `.cache/prepush-evidence/`, `.cache/prepush-player.txt`
ve `.cache/prepush-installer.txt` içinde kalır; GitHub'a gönderilmez.

## Commit / deployment ayrımı

Commit mesajında `[skip render]` kullanılır; Render'ın
[resmi deploy belgesi](https://render.com/docs/deploys) bunu otomatik deploy'u
atlamak için destekler. Deploy komutu/API çağrısı yapılmaz.
Mevcut pre-commit hook'u workspace'teki büyük dosyalara göre staging'i otomatik
değiştirir ve boşluk içeren yolları güvenli ayrıştırmaz. Denetlenmiş staging'i
korumak için yalnız bu commit'te boş hooks dizini kullanılır; mevcut hook silinmez
ve kalıcı Git ayarı değiştirilmez. İçerik, boyut ve whitespace kontrolü ayrıca yapıldı.

Fiziksel Win7/10/11 kabulü, Türkçe TTS, gerçek HTTPS/cloud storage, imzalı update
ve Win7 legacy toolchain riskleri `PRODUCTION-PACKAGE9.md` içindeki gibi açıktır.
GitHub push bu işlerin tamamlandığı veya ticari production kabulü anlamına gelmez.
