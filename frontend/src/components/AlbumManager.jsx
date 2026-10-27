import { useEffect, useRef, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { FormDialog, ConfirmDelete, errMsg } from "./FormDialog";
import { Button } from "./ui/button";
import { toast } from "sonner";

export default function AlbumManager({ tracks, playlists, customers, albums, reload }) {
  const { isAdmin, customerId, token } = useAuth();
  const [customer, setCustomer] = useState("");
  const cid = isAdmin ? customer : customerId;
  const [selectedId, setSelectedId] = useState("");
  const [edit, setEdit] = useState(null);
  const [selected, setSelected] = useState([]);
  const [existing, setExisting] = useState([]);
  const [whole, setWhole] = useState(false);
  const [branch, setBranch] = useState("");
  const [targets, setTargets] = useState(null);
  const [queue, setQueue] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const alive = useRef(true);
  const uploadController = useRef(null);
  useEffect(() => { alive.current = true; return () => { alive.current = false; uploadController.current?.abort(); }; }, [token]);
  const album = albums.find(a => a.id === selectedId && a.customer_id === cid);
  const songs = tracks.filter(t => t.customer_id === cid && t.album_id === album?.id && album);
  const available = tracks.filter(t => t.customer_id === cid && t.album_id !== album?.id);
  const refresh = reload;
  const changeAlbum = id => { setSelectedId(id); setSelected([]); setExisting([]); setTargets(null); setQueue([]); setError(""); };
  const changeCustomer = value => { setCustomer(value); changeAlbum(""); };
  const action = async operation => {
    if (busy) return;
    setBusy(true); setError("");
    try { await operation(); await refresh(); }
    catch (e) { if (alive.current) setError(e.response ? errMsg(e) : e.message || errMsg(e)); }
    finally { setBusy(false); }
  };
  const loadTargets = async () => {
    await action(async () => {
      const [branches, devices] = await Promise.all([getList("/branches"), getList("/devices")]);
      setTargets({ branches: branches.data.filter(b => b.customer_id === cid && b.active !== false), devices: devices.data.filter(d => d.customer_id === cid) });
      setBranch("");
    });
  };
  const device = targets?.devices.find(d => d.branch_id === branch);
  const targetPlaylist = playlists.find(p => p.id === device?.current_playlist_id && p.customer_id === cid);
  const upload = () => action(async () => {
    if (!album) throw new Error("Önce bir albüm seçin.");
    uploadController.current = new AbortController();
    // Completed and uncertain files are never automatically sent again.
    for (let i = 0; i < queue.length; i++) {
      if (!alive.current) return;
      if (queue[i].status !== "pending") continue;
      const file = queue[i].file;
      const body = new FormData(); body.append("file", file); body.append("album_id", album.id);
      if (isAdmin) body.append("customer_id", cid);
      const update = changes => setQueue(rows => rows.map((r, index) => index === i ? { ...r, ...changes } : r));
      update({ status: "uploading", percent: 0 });
      try {
        await api.post("/tracks/upload", body, { timeout: 900000, signal: uploadController.current.signal,
          onUploadProgress: e => update({ percent: e.total ? Math.min(100, Math.round(e.loaded / e.total * 100)) : 0 }) });
        update({ status: "uploaded", percent: 100 });
      } catch (e) {
        update({ status: "uncertain" });
        await refresh();
        throw new Error(`${file.name}: ${errMsg(e)}. Otomatik tekrar yok; yeniden seçmeden önce kütüphaneyi kontrol edin.`);
      }
    }
  });
  const toggle = (ids, id) => ids.includes(id) ? ids.filter(v => v !== id) : [...ids, id];
  return <section className="rounded-xl border bg-white text-slate-900 p-4 space-y-4" data-testid="album-manager">
    <div className="flex flex-wrap items-center gap-3"><h2 className="font-display text-lg font-semibold">Albümler</h2>
      {isAdmin && <select aria-label="Albüm müşterisi" disabled={busy} value={customer} onChange={e => changeCustomer(e.target.value)} className="border rounded p-2 text-sm"><option value="">Müşteri seçin</option>{customers.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}
      <Button disabled={!cid || busy} onClick={() => setEdit({})} data-testid="album-create">Yeni Albüm</Button>
      <select aria-label="Albüm seçimi" disabled={busy} value={album?.id || ""} onChange={e => changeAlbum(e.target.value)} className="border rounded p-2 text-sm"><option value="">Albüm seçin</option>{albums.filter(a => a.customer_id === cid).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
      {album && <><Button variant="outline" disabled={busy} onClick={() => setEdit(album)}>Albümü Düzenle</Button><ConfirmDelete testid="album-delete" title="Albümü sil?" desc="Müzikler ve ses dosyaları korunur. Albüme bağlı listeler mevcut parçalarla sabitlenir." trigger={<Button variant="outline" disabled={busy}>Albümü Sil</Button>} onConfirm={() => action(async () => { await api.delete(`/albums/${album.id}`); changeAlbum(""); })} /></>}
    </div>
    {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
    {album && <>
      <p className="text-xs text-slate-500">Ses dosyaları kütüphanede bir kez saklanır; farklı şubeler aynı parçaları kullanır.</p>
      <label className="block text-sm">Bu albüme müzik yükle (her dosya en fazla 500 MiB)<input aria-label="Albüme müzik yükle" type="file" multiple accept=".mp3,.wav,.m4a,.ogg,.aac" disabled={busy} className="block mt-2 max-w-full" onChange={e => {
        const files = Array.from(e.target.files || []);
        if (files.some(f => f.size > 500 * 1024 * 1024 || !f.size)) { setError("Her müzik dosyası 1 bayt–500 MiB aralığında olmalı."); e.target.value = ""; return; }
        setError(""); setQueue(files.map(file => ({ file, status: "pending", percent: 0 })));
      }} /></label>
      <div role="status" className="text-xs space-y-1">{queue.map((r,i) => <p key={i}>{r.file.name}: {({ pending: "Bekliyor", uploading: `Gönderiliyor %${r.percent}`, uploaded: "Kaydedildi", uncertain: "Sonuç doğrulanamadı; otomatik tekrar yok" })[r.status]}</p>)}</div>
      <Button disabled={busy || !queue.some(r => r.status === "pending")} onClick={upload}>Dosyaları Sırayla Yükle</Button>
      <fieldset disabled={busy} className="space-y-2"><legend className="text-sm font-semibold">{album.name} — {songs.length} parça</legend>
        <Button variant="outline" onClick={() => { setWhole(false); setSelected(songs.map(t => t.id)); }}>Tüm parçaları sabit seç</Button>
        <label className="block text-sm"><input type="checkbox" checked={whole} onChange={e => setWhole(e.target.checked)} /> Albümün tamamı (yeni parçalar otomatik eklensin)</label>
        {songs.map(t => <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 text-sm"><label><input type="checkbox" disabled={whole} checked={selected.includes(t.id)} onChange={() => setSelected(ids => toggle(ids,t.id))} /> {t.title} · {t.artist} · {t.duration}</label><Button size="sm" variant="ghost" onClick={() => action(() => api.patch(`/tracks/${t.id}`, { album_id: null }))}>Albümden çıkar</Button></div>)}
      </fieldset>
      <Button disabled={busy || (!whole && !selected.length)} onClick={loadTargets}>Şube Listesine Ekle</Button>
      {targets && <div className="space-y-2 border rounded p-3">
        <label className="block text-sm">Şube <select aria-label="Hedef şube" disabled={busy} value={branch} onChange={e => setBranch(e.target.value)} className="border rounded p-2"><option value="">Şube seçin</option>{targets.branches.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
        <p className="text-sm">{targetPlaylist ? `Çalma listesi: ${targetPlaylist.name}` : "Önce Cihazlar ekranından şubenin cihazına bir çalma listesi atayın."}</p>
        <p className="text-xs">{whole ? "Albüme eklenen yeni parçalar bu listeye otomatik yansır." : "Yalnızca seçili parçalar eklenir; sonraki albüm değişiklikleri bu seçimi değiştirmez."}</p>
        <Button disabled={busy || !targetPlaylist} onClick={() => action(async () => { await api.post(`/playlists/${targetPlaylist.id}/album-selection`, { album_id: album.id, whole_album: whole, track_ids: whole ? [] : selected, branch_id: branch }); setTargets(null); toast.success("Seçim çalma listesine eklendi"); })}>Seçimi Listeye Ekle</Button>
      </div>}
      {!!available.length && <details><summary className="cursor-pointer text-sm font-medium">Mevcut kütüphaneden albüme parça ekle</summary>
        <p className="text-xs my-2">Seçilen parçalar bu albüme taşınır; dosyalar yeniden yüklenmez.</p>
        <fieldset disabled={busy} className="max-h-48 overflow-y-auto">{available.map(t => <label key={t.id} className="block text-sm"><input type="checkbox" checked={existing.includes(t.id)} onChange={() => setExisting(ids => toggle(ids,t.id))} /> {t.title}</label>)}</fieldset>
        <Button disabled={busy || !existing.length} onClick={() => action(async () => { await api.post(`/albums/${album.id}/tracks`, { track_ids: existing }); setExisting([]); })}>Seçilenleri Albüme Taşı</Button>
      </details>}
    </>}
    <FormDialog open={edit !== null} onOpenChange={open => { if (!open) setEdit(null); }} title={edit?.id ? "Albümü Düzenle" : "Yeni Albüm"} initial={edit || {}} fields={[{ key: "name", label: "Albüm Adı" }]} testid="album-form-dialog" onSubmit={async form => {
      if (!cid) throw new Error("Müşteri seçin");
      const response = edit.id ? await api.patch(`/albums/${edit.id}`, { name: form.name }) : await api.post("/albums", { name: form.name, ...(isAdmin ? { customer_id: cid } : {}) });
      setSelectedId(response.data.id); await refresh();
    }} />
  </section>;
}
