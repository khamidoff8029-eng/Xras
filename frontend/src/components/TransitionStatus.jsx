export default function TransitionStatus({ device, stale = false }) {
  const sample = device.playback_progress;
  const value = sample?.transition;
  if (stale || device.status !== 'online' || sample?.transition_protocol !== 1 || !value) return null;
  const size = bytes => `${(bytes / 1048576).toFixed(1)} MiB`;
  const progress = Number.isInteger(value.bytes_total) && value.bytes_total > 0
    ? `${size(value.bytes_received)} / ${size(value.bytes_total)} (%${Math.floor(value.bytes_received / value.bytes_total * 100)})`
    : `${size(value.bytes_received || 0)}; toplam boyut bilinmiyor`;
  const messages = {
    received: 'Komut Player’a ulaştı; çalma başlangıcı bekleniyor.',
    preparing: `Yeni parça hazırlanıyor — ${progress}. Çalma başlangıcı henüz doğrulanmadı.`,
    opening: 'Dosya hazır; müzik motoru açılıyor. Çalma başlangıcı bekleniyor.',
    playing: 'Yeni parça çalıyor (Player motor durumu).',
    paused: 'Yeni parça hazır; manuel Pause veya program nedeniyle duraklatıldı.',
    failed: 'Parça geçişi tamamlanamadı; yeni komut gönderilebilir.',
  };
  return <p role="status" data-testid={`transition-${device.id}`} className="text-xs text-amber-700">{messages[value.phase] || 'Geçiş sonucu bilinmiyor.'}</p>;
}
