// Only request identity and acknowledgement state; never tokens or announcement content.
export function broadcastScope(server, user, announcement) {
  if (!user?.id || !user?.role || !announcement.customer_id || !announcement.id) {
    throw new Error("Yayın talebi için kullanıcı ve müşteri kapsamı doğrulanamadı.");
  }
  return "xras_broadcast_request:" + JSON.stringify([server, user.id, user.role, announcement.customer_id, announcement.id]);
}

function read(scope) {
  const raw = localStorage.getItem(scope);
  if (!raw) return null;
  const value = JSON.parse(raw);
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(value?.id || "") || !["pending", "confirmed"].includes(value?.state)) {
    throw new Error("Yayın talebi doğrulanamadı; yeni yayın oluşturulmadı.");
  }
  return value;
}

export function pendingBroadcast(scope) {
  const saved = read(scope);
  if (saved?.state === "pending") return saved.id;
  const id = crypto.randomUUID();
  localStorage.setItem(scope, JSON.stringify({ id, state: "pending" }));
  if (read(scope)?.id !== id) throw new Error("Yayın talebi güvenli şekilde kaydedilemedi.");
  return id;
}

export function confirmBroadcast(scope, id) {
  if (read(scope)?.id === id) localStorage.setItem(scope, JSON.stringify({ id, state: "confirmed" }));
}
