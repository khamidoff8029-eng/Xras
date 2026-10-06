import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { Button } from "./ui/button";
import { Play, Pause, Loader2 } from "lucide-react";
import { toast } from "sonner";

// A pending download also owns the preview slot, so late responses cannot overlap.
let activePreview = null;

export function AudioPreviewButton({ url, testid, size = "sm" }) {
  const [state, setState] = useState("idle");
  const previewRef = useRef(null);

  useEffect(() => {
    setState("idle");
    return () => previewRef.current?.stop(false);
  }, [url]);

  const playPreview = async (preview) => {
    try {
      // On retry this executes directly in the click handler, before any await.
      await preview.audio.play();
      if (!preview.disposed) setState("playing");
    } catch (error) {
      if (preview.disposed) return;
      if (error?.name === "NotAllowedError") {
        setState("ready");
        toast.info("Ses hazır. Oynatmak için Önizle'ye tekrar dokunun.");
      } else {
        preview.stop();
        toast.error("Ses oynatılamadı.");
      }
    }
  };

  const toggle = async () => {
    if (previewRef.current) {
      if (state === "ready") {
        await playPreview(previewRef.current);
        return;
      }
      previewRef.current.stop();
      return;
    }
    activePreview?.stop();
    const controller = new AbortController();
    const preview = {
      audio: null,
      blobUrl: null,
      disposed: false,
      stop(resetState = true) {
        if (preview.disposed) return;
        preview.disposed = true;
        controller.abort();
        if (preview.audio) {
          preview.audio.onended = null;
          preview.audio.onerror = null;
          preview.audio.pause();
          preview.audio.removeAttribute("src");
          preview.audio.load();
        }
        if (preview.blobUrl) URL.revokeObjectURL(preview.blobUrl);
        if (activePreview === preview) activePreview = null;
        if (previewRef.current === preview) {
          previewRef.current = null;
          if (resetState) setState("idle");
        }
      },
    };
    previewRef.current = preview;
    activePreview = preview;
    setState("loading");
    try {
      const res = await api.get(url, { responseType: "blob", signal: controller.signal });
      if (preview.disposed) return;
      preview.blobUrl = URL.createObjectURL(res.data);
      const a = new Audio(preview.blobUrl);
      preview.audio = a;
      a.onended = () => preview.stop();
      a.onerror = () => {
        if (preview.disposed) return;
        preview.stop();
        toast.error("Ses oynatılamadı.");
      };
      await playPreview(preview);
    } catch {
      if (preview.disposed) return;
      preview.stop();
      toast.error("Ses dosyası yüklenemedi");
    }
  };

  return (
    <Button
      size={size}
      variant="ghost"
      className="text-[#8b6f2f] hover:text-[#C5A059]"
      onClick={toggle}
      data-testid={testid}
    >
      {state === "loading" ? (
        <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" />
      ) : state === "playing" ? (
        <Pause className="w-3.5 h-3.5 mr-1" />
      ) : (
        <Play className="w-3.5 h-3.5 mr-1" fill="currentColor" />
      )}
      {state === "playing" ? "Durdur" : "Önizle"}
    </Button>
  );
}
