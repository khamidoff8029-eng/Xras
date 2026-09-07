import { useRef, useState } from "react";
import { api } from "../lib/api";
import { Button } from "./ui/button";
import { Play, Square, Loader2 } from "lucide-react";
import { toast } from "sonner";

export function AudioPreviewButton({ url, testid, size = "sm" }) {
  const [state, setState] = useState("idle");
  const audioRef = useRef(null);
  const urlRef = useRef(null);

  const toggle = async () => {
    if (state === "playing") {
      audioRef.current?.pause();
      setState("idle");
      return;
    }
    setState("loading");
    try {
      const res = await api.get(url, { responseType: "blob" });
      const blobUrl = URL.createObjectURL(res.data);
      urlRef.current = blobUrl;
      const a = new Audio(blobUrl);
      audioRef.current = a;
      a.onended = () => {
        setState("idle");
        URL.revokeObjectURL(blobUrl);
      };
      await a.play();
      setState("playing");
    } catch {
      setState("idle");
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
        <Square className="w-3.5 h-3.5 mr-1" fill="currentColor" />
      ) : (
        <Play className="w-3.5 h-3.5 mr-1" fill="currentColor" />
      )}
      {state === "playing" ? "Durdur" : "Önizle"}
    </Button>
  );
}
