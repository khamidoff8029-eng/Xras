import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import { Input } from "../components/ui/input";
import { Plus, Play, Search, Music4, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { FormDialog, ConfirmDelete, errMsg } from "../components/FormDialog";
import AlbumManager from "../components/AlbumManager";
import { AudioPreviewButton } from "../components/AudioPreview";

export default function Music() {
  const { isAdmin, customerId, token } = useAuth();
  const [customers, setCustomers] = useState([]);
  const [playlists, setPlaylists] = useState([]);
  const [tracks, setTracks] = useState([]);
  const [q, setQ] = useState("");
  const [dlg, setDlg] = useState({ open: false, mode: "create", data: {} });
  const [trackDlg, setTrackDlg] = useState(false);
  const [editTrack, setEditTrack] = useState(null);
  const [uploadProgress, setUploadProgress] = useState(null);
  const [albums, setAlbums] = useState([]);
  const newAlbum = useRef(null);
  const reloadLibrary = async () => {
    const [a,t,p] = await Promise.all([getList("/albums"),getList("/tracks"),getList("/playlists")]);
    setAlbums(a.data);setTracks(t.data);setPlaylists(p.data);
  };

  const detectFile = async (file) => {
  const fallback = {
    title: file.name.replace(/\.[^.]*$/, "").replace(/_+/g, " ").trim().slice(0, 120) || "İsimsiz parça",
    artist: "",
    album: "",
  };

  if (file.size > 500 * 1024 * 1024) {
    toast.error("Müzik dosyası 500 MiB sınırını aşıyor.");
    return fallback;
  }

  if (file.size > 25 * 1024 * 1024) {
    toast.message("Büyük dosya seçildi. Boş bıraktığınız bilgiler yükleme sırasında dosyadan okunacak.");
    return { ...fallback, title: "" };
  }

  const body = new FormData();
  body.append("file", file);

  try {
    return { ...fallback, ...(await api.post("/tracks/metadata", body)).data };
  } catch {
    toast.message("Otomatik bilgiler okunamadı. Başlığı elle düzenleyebilirsiniz.");
    return fallback;
  }
};

  const load = useCallback(() => getList("/playlists").then((r) => setPlaylists(r.data)).catch((e) => toast.error(errMsg(e))), []);
  useEffect(() => {
    load();
    getList("/albums").then(r => setAlbums(r.data)).catch(e => toast.error(errMsg(e)));
    getList("/tracks").then((r) => setTracks(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [load]);

  useEffect(() => {
    if (isAdmin) {
      getList("/customers").then((r) => setCustomers(r.data)).catch((e) => toast.error(errMsg(e)));
    }
  }, [isAdmin]);

  const search = useDeferredValue(q.toLowerCase());
  const filtered = useMemo(() => playlists.filter((p) => !search || p.name.toLowerCase().includes(search)), [playlists, search]);
  const customerOptions = useMemo(() => customers.map((c) => ({ value: c.id, label: c.name })), [customers]);

  const submit = async (form) => {
    const cid = isAdmin ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id) : customerId;
    if (isAdmin && dlg.mode === "create" && !customers.some((c) => c.id === cid)) {
      throw new Error("Lütfen bir müşteri seçin.");
    }
    if ((form.track_ids || []).some((id) => !tracks.some((t) => t.id === id && t.customer_id === cid))) {
      throw new Error("Yalnızca aynı müşteriye ait parçalar seçilebilir.");
    }
    const body = {
      name: form.name,
      genre: form.genre || "",
      cover_hue: form.cover_hue ?? 210,
      track_ids: form.track_ids || [],
      album_ids: form.album_ids || [],
      active: !!form.active,
      ...(isAdmin && dlg.mode === "create" ? { customer_id: cid } : {}),
    };
    try {
      if (dlg.mode === "create") {
        await api.post("/playlists", body);
        toast.success("Çalma listesi oluşturuldu");
      } else {
        await api.patch(`/playlists/${dlg.data.id}`, body);
        toast.success("Çalma listesi güncellendi");
      }
      load();
    } catch (e) {
      throw e;
    }
  };

  const submitTrack = async (form) => {
    try {
      if (isAdmin && !customers.some((c) => c.id === form.customer_id)) {
        throw new Error("Lütfen bir müşteri seçin.");
      }
      if (form.audio_file?.size > 500 * 1024 * 1024) throw new Error("Müzik dosyası 500 MiB sınırını aşıyor.");
      let albumId = form.album_id;
      if (form.new_album?.trim()) {
        if (albumId) throw new Error("Mevcut albüm veya yeni albümden birini seçin.");
        const cid = isAdmin ? form.customer_id : customerId;
        const key = JSON.stringify([cid, form.new_album.trim()]);
        if (newAlbum.current?.key !== key) {
          const { data } = await api.post("/albums", { name: form.new_album.trim(), ...(isAdmin ? {customer_id: cid} : {}) });
          newAlbum.current = { key, id: data.id };
        }
        albumId = newAlbum.current.id;
      }
      if (form.audio_file) {
        if (form.audio_file.size > 500 * 1024 * 1024) {
          throw new Error("Müzik dosyası 500 MiB sınırını aşıyor.");
        }
        setUploadProgress(0);
        const fd = new FormData();
        fd.append("file", form.audio_file);
        if (albumId) fd.append("album_id", albumId);
        fd.append("title", form.title || "");
        const large = form.audio_file.size > 25 * 1024 * 1024;
        if (!large || form.artist?.trim()) fd.append("artist", form.artist || "");
        if (!large || form.album?.trim()) fd.append("album", form.album || "");
        fd.append("duration", form.duration || "0:00");
        if (isAdmin) fd.append("customer_id", form.customer_id);
        await api.post("/tracks/upload", fd, { timeout: 900000,
          onUploadProgress: event => setUploadProgress(event.total
            ? Math.min(100, Math.round(event.loaded * 100 / event.total)) : 0),
        });
      } else {
        await api.post("/tracks", {
          title: form.title, artist: form.artist || "", album: form.album || "", duration: form.duration || "0:00",
          ...(albumId ? { album_id: albumId } : {}),
          ...(isAdmin ? { customer_id: form.customer_id } : {}),
        });
      }
      toast.success("Parça eklendi");
      await reloadLibrary();
      await getList("/tracks").then((r) => setTracks(r.data)).catch((e) => toast.error(errMsg(e)));
    } catch (e) {
      throw e;
    } finally {
      setUploadProgress(null);
    }
  };

  const removeTrack = async (t) => {
    try {
      await api.delete(`/tracks/${t.id}`);
      toast.success(`${t.title} silindi`);
      const r = await getList("/tracks");
      setTracks(r.data);
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const remove = useCallback(async (p) => {
    try {
      await api.delete(`/playlists/${p.id}`);
      toast.success(`${p.name} silindi`);
      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  }, [load]);

  const renderedList = useMemo(() => (filtered.map((p) => (
          <Card
            key={p.id}
            data-testid={`playlist-card-${p.id}`}
            className="p-5 bg-white border border-slate-200/80 shadow-sm hover:shadow-lg hover:-translate-y-0.5 transition-all duration-300 group"
          >
            <div
              className="relative w-full aspect-square rounded-xl mb-4 overflow-hidden flex items-center justify-center"
              style={{ background: `linear-gradient(135deg, hsl(${p.cover_hue}, 45%, 25%), hsl(${p.cover_hue}, 55%, 15%))` }}
            >
              <div className="grain-overlay" />
              <Music4 className="w-14 h-14 text-white/40" />
              <div className="absolute inset-0 flex items-end justify-end p-3">
                <button
                  data-testid={`play-playlist-${p.id}`}
                  disabled
                  title="Toplu yayın henüz desteklenmiyor. Cihaz ekranından playlist atayın."
                  className="w-11 h-11 rounded-full bg-[#C5A059] text-white flex items-center justify-center shadow-lg shadow-[#C5A059]/40 hover:bg-[#B38F46] transition-colors translate-y-2 opacity-0 group-hover:translate-y-0 group-hover:opacity-100"
                >
                  <Play className="w-4 h-4 ml-0.5" fill="currentColor" />
                </button>
              </div>
            </div>

            <div className="flex items-start justify-between gap-2 mb-2">
              <h3 className="font-display text-base font-semibold text-slate-900 leading-tight truncate">{p.name}</h3>
              <Badge
                className={`shrink-0 text-[10px] font-semibold border ${
                  p.active
                    ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
                    : "bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-100"
                }`}
              >
                {p.active ? "Aktif" : "Pasif"}
              </Badge>
            </div>
            <div className="text-xs text-slate-500 uppercase tracking-widest font-mono mb-3">{p.genre || "—"}</div>
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs text-slate-500">
                <Music4 className="w-3 h-3" /> {p.track_count} parça
              </div>
              <div className="flex items-center gap-0.5">
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8"
                  data-testid={`playlist-edit-${p.id}`}
                  onClick={() => setDlg({ open: true, mode: "edit", data: p })}
                >
                  <Pencil className="w-3.5 h-3.5 text-slate-500" />
                </Button>
                <ConfirmDelete
                  testid={`playlist-delete-${p.id}`}
                  title="Çalma listesini sil?"
                  desc={`${p.name} kalıcı olarak silinecek.`}
                  onConfirm={() => remove(p)}
                  trigger={
                    <Button variant="ghost" size="icon" className="h-8 w-8" data-testid={`playlist-delete-btn-${p.id}`}>
                      <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                    </Button>
                  }
                />
              </div>
            </div>
          </Card>
        ))), [filtered, remove]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Müzik & Çalma Listeleri</h1>
          <p className="text-sm text-slate-500 mt-1">Şubelerinize atanan küratörlü çalma listeleri · {tracks.length} parça</p>
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            className="border-[#C5A059]/50 text-[#8b6f2f] hover:bg-[#C5A059]/10"
            data-testid="add-track-button"
            onClick={() => { newAlbum.current = null; setTrackDlg(true); }}
          >
            <Music4 className="w-4 h-4 mr-1.5" /> Yeni Parça
          </Button>
          <Button
            className="bg-[#0F172A] hover:bg-[#1E293B] text-white"
            data-testid="add-playlist-button"
            onClick={() => setDlg({ open: true, mode: "create", data: { active: true, cover_hue: 210, track_ids: [] } })}
          >
            <Plus className="w-4 h-4 mr-1.5" /> Yeni Çalma Listesi
          </Button>
        </div>
      </div>

      <div className="relative w-full sm:max-w-md">
        <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Çalma listesi ara..."
          className="pl-9 bg-white"
          data-testid="playlists-search-input"
        />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-5">
        {renderedList}
      </div>

      <AlbumManager key={token} tracks={tracks} playlists={playlists} customers={customers} albums={albums} reload={reloadLibrary} />

      <FormDialog
        open={dlg.open}
        onOpenChange={(v) => setDlg((d) => ({ ...d, open: v }))}
        title={dlg.mode === "create" ? "Yeni Çalma Listesi" : "Çalma Listesini Düzenle"}
        fields={(form) => [
          ...(isAdmin && dlg.mode === "create" ? [{
            key: "customer_id", label: "Müşteri", type: "select", clearFields: ["track_ids", "album_ids"],
            options: customerOptions,
          }] : []),
          { key: "name", label: "Liste Adı" },
          { key: "genre", label: "Tür" },
          { key: "cover_hue", label: "Kapak Rengi (0-360)", type: "number" },
          {
            key: "track_ids",
            label: "Parçalar (sıralı seçim)",
            type: "multiselect",
            options: tracks.filter((t) => t.customer_id === (isAdmin
              ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id)
              : customerId)).map((t) => ({ value: t.id, label: `${t.title} — ${t.artist}` })),
          },
          { key: "album_ids", label: "Tam albümler (yeni parçalar otomatik eklenir)", type: "multiselect",
            options: albums.filter(a => a.customer_id === (isAdmin ? (dlg.mode === "create" ? form.customer_id : dlg.data.customer_id) : customerId)).map(a => ({value:a.id,label:a.name})) },
          { key: "active", label: "Aktif", type: "switch" },
        ]}
        initial={dlg.data}
        onSubmit={submit}
        testid="playlist-form-dialog"
      />

      {/* Tracks library */}
      <Card className="bg-white border-slate-200/80 shadow-sm overflow-hidden" data-testid="tracks-library">
        <div className="p-4 border-b border-slate-100 flex items-center justify-between">
          <h2 className="font-display text-lg font-semibold text-slate-900">Parça Kütüphanesi</h2>
          <div className="text-xs text-slate-500 font-mono uppercase tracking-widest">{tracks.length} parça</div>
        </div>
        <div className="divide-y divide-slate-100">
          {tracks.map((t) => (
            <div key={t.id} className="flex items-center justify-between px-4 py-3 hover:bg-[#FAF9F6]" data-testid={`track-row-${t.id}`}>
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-9 h-9 rounded-lg bg-[#0F172A] text-[#C5A059] flex items-center justify-center shrink-0">
                  <Music4 className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-slate-900 truncate">{t.title}</div>
                  <div className="text-xs text-slate-500 truncate">
                    {t.artist || "—"}{t.album ? ` · ${t.album}` : ""} · {t.duration || "0:00"}
                    {t.has_file ? ` · ${(t.original_filename || "").slice(0, 30)}` : " · dosya yok"}
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <Button variant="ghost" size="icon" title="Parça bilgilerini düzenle" aria-label={`${t.title} bilgilerini düzenle`}
                  data-testid={`track-edit-${t.id}`} onClick={() => setEditTrack(t)}>
                  <Pencil className="w-4 h-4 text-slate-500" />
                </Button>
                {t.has_file && <AudioPreviewButton url={`/audio/track/${t.id}`} testid={`track-preview-${t.id}`} />}
                <ConfirmDelete
                  testid={`track-delete-${t.id}`}
                  title="Parçayı sil?"
                  desc={`${t.title} ve ses dosyası silinecek, çalma listelerinden kaldırılacak.`}
                  onConfirm={() => removeTrack(t)}
                  trigger={
                    <Button variant="ghost" size="icon" className="h-8 w-8" data-testid={`track-delete-btn-${t.id}`}>
                      <Trash2 className="w-3.5 h-3.5 text-rose-500" />
                    </Button>
                  }
                />
              </div>
            </div>
          ))}
          {tracks.length === 0 && <div className="px-4 py-8 text-center text-sm text-slate-400">Henüz parça yok</div>}
        </div>
      </Card>

      <FormDialog
        open={trackDlg}
        onOpenChange={setTrackDlg}
        title="Yeni Parça"
        fields={(form) => [
          ...(isAdmin ? [{
            key: "customer_id", label: "Müşteri", type: "select", clearValues: { album_id: null, new_album: "" },
            options: customerOptions,
          }] : []),
          { key: "title", label: "Parça Adı" },
          { key: "artist", label: "Sanatçı" },
          { key: "album", label: "Albüm" },
          { key: "album_id", label: "Mevcut Albüm", type: "select", options: albums.filter(a => a.customer_id === (isAdmin ? form.customer_id : customerId)).map(a => ({value:a.id,label:a.name})) },
          { key: "new_album", label: "Yeni Albüm Adı (isteğe bağlı)" },
          { key: "duration", label: "Süre", placeholder: "3:45" },
          { key: "audio_file", label: "Ses Dosyası (MP3, WAV, M4A, OGG, AAC — maks 500 MiB)", type: "file", onFileSelect: detectFile },
        ]}
        initial={{}}
        onSubmit={submitTrack}
        testid="track-form-dialog"
      >
        {uploadProgress !== null && <p role="status" data-testid="track-upload-progress" className="text-sm">
          {uploadProgress < 100 ? `Dosya gönderiliyor: %${uploadProgress}` : "Dosya gönderildi; sunucu doğrulaması ve kayıt bekleniyor."}
        </p>}
      </FormDialog>
      <FormDialog open={!!editTrack} onOpenChange={(open) => { if (!open) setEditTrack(null); }}
        title="Parça Bilgilerini Düzenle" initial={editTrack || {}}
        fields={[{ key: "title", label: "Parça Adı" }, { key: "artist", label: "Sanatçı" }, { key: "album", label: "Albüm" }]}
        onSubmit={async (form) => {
          await api.patch(`/tracks/${editTrack.id}`, { title: form.title, artist: form.artist || "", album: form.album || "" });
          setTracks((await getList("/tracks")).data);
          toast.success("Parça bilgileri güncellendi");
        }} testid="track-edit-dialog" />
    </div>
  );
}
