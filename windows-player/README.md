# XRAS Windows Player — Aşama 1

Python 3.10+ (Tkinter dahil) ile `start.cmd` çalıştırın veya bu klasörde
`py -3 player.py` komutunu kullanın. Harici Python bağımlılığı yoktur.

Backend adresini (örn. `http://localhost:8000`) ve panelde üretilen cihaz
anahtarını girip **Doğrula ve Bağlan** düğmesine basın. Cihaz panelde aktif,
müşteri ve atanmış şube aktif olmalıdır. `/api` son eki de kabul edilir.
Uzak bağlantılar için HTTPS adresi kullanın.

Config doğrulanınca kurulum `%LOCALAPPDATA%\XRASPlayer\settings.json` dosyasına
kaydedilir. Anahtar Windows DPAPI ile mevcut Windows kullanıcısına bağlı olarak
şifrelenir. Anahtar loglanmaz. Sonraki açılışta otomatik bağlantı denenir.
İlk heartbeat hemen, sonrakiler 30 saniyede bir gönderilir; IP ve uygulama
sürümü bildirilir. Ağ hataları tekrar denenir; 401/403 bağlantıyı durdurur.
Anahtar yenilendiyse yeni anahtarı girip tekrar bağlanın.

Bu aşama config/bağlantı/heartbeat içindir; ses oynatma, playlist/anons indirme,
Windows servis kurulumu ve paketlenmiş exe/msi henüz yoktur. Config başlangıçta
doğrulanır; periyodik içerik/config senkronizasyonu sonraki aşamadadır.
Bağlantıyı durdurmak heartbeat'i keser; panelde offline durumunun görünmesi
backend'in mevcut 120 saniyelik eşiğine ve panel yenilemesine bağlıdır.

Testler (bu klasörde): `py -3 -m unittest discover -s tests -v`
Syntax: `py -3 -m py_compile player.py tests/test_player.py`
Testler yerel sahte HTTP sunucusu kullanır; gerçek XRAS kayıtlarını değiştirmez.
