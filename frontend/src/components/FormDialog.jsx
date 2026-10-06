import { useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "./ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "./ui/alert-dialog";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Textarea } from "./ui/textarea";
import { Switch } from "./ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Checkbox } from "./ui/checkbox";
import { toast } from "sonner";

export function FormDialog({ open, onOpenChange, title, fields, initial = {}, onSubmit, submitLabel = "Kaydet", testid }) {
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) setForm(initial || {});
  }, [open]);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const submit = async () => {
    setBusy(true);
    try {
      await onSubmit(form);
      onOpenChange(false);
    } catch (e) {
      toast.error(e?.response ? errMsg(e) : (e?.message || "İşlem başarısız"));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg max-h-[85vh] overflow-y-auto" data-testid={testid}>
        <DialogHeader>
          <DialogTitle className="font-display">{title}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4 py-2">
          {fields.map((f) => (
            <div key={f.key} className="space-y-2">
              <Label>{f.label}</Label>
              {f.type === "textarea" ? (
                <Textarea value={form[f.key] || ""} onChange={(e) => set(f.key, e.target.value)} placeholder={f.placeholder} data-testid={`${testid}-field-${f.key}`} />
              ) : f.type === "switch" ? (
                <div className="pt-1">
                  <Switch checked={!!form[f.key]} onCheckedChange={(v) => set(f.key, v)} data-testid={`${testid}-field-${f.key}`} />
                </div>
              ) : f.type === "select" ? (
                <Select value={form[f.key] != null ? String(form[f.key]) : ""} onValueChange={(v) => set(f.key, v)}>
                  <SelectTrigger data-testid={`${testid}-field-${f.key}`}>
                    <SelectValue placeholder={f.placeholder || "Seçin"} />
                  </SelectTrigger>
                  <SelectContent>
                    {(f.options || []).map((o) => (
                      <SelectItem key={o.value} value={String(o.value)}>{o.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : f.type === "multiselect" ? (
                <div className="grid grid-cols-2 gap-2 max-h-44 overflow-y-auto border border-slate-200 rounded-lg p-3" data-testid={`${testid}-field-${f.key}`}>
                  {(f.options || []).length === 0 && <div className="text-xs text-slate-400 col-span-2">Seçenek yok</div>}
                  {(f.options || []).map((o) => (
                    <label key={o.value} className="flex items-center gap-2 text-sm text-slate-700">
                      <Checkbox
                        checked={(form[f.key] || []).includes(o.value)}
                        onCheckedChange={(v) =>
                          set(f.key, v ? [...(form[f.key] || []), o.value] : (form[f.key] || []).filter((x) => x !== o.value))
                        }
                        data-testid={`${testid}-field-${f.key}-${o.value}`}
                      />
                      <span className="truncate">{o.label}</span>
                    </label>
                  ))}
                </div>
              ) : f.type === "file" ? (
                <Input
                  type="file"
                  accept={f.accept || "audio/*"}
                  onChange={(e) => set(f.key, e.target.files?.[0] || null)}
                  data-testid={`${testid}-field-${f.key}`}
                  className="cursor-pointer"
                />
              ) : (
                <Input
                  type={f.type || "text"}
                  value={form[f.key] ?? ""}
                  onChange={(e) => set(f.key, f.type === "number" ? Number(e.target.value) : e.target.value)}
                  placeholder={f.placeholder}
                  data-testid={`${testid}-field-${f.key}`}
                />
              )}
            </div>
          ))}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)} data-testid={`${testid}-cancel`}>İptal</Button>
          <Button disabled={busy} onClick={submit} className="bg-[#C5A059] hover:bg-[#B38F46] text-white" data-testid={`${testid}-submit`}>
            {submitLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ConfirmDelete({ onConfirm, title = "Silmek istediğinize emin misiniz?", desc = "Bu işlem geri alınamaz.", confirmLabel = "Sil", trigger, testid }) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>{trigger}</AlertDialogTrigger>
      <AlertDialogContent data-testid={testid}>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{desc}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel data-testid={`${testid}-cancel`}>İptal</AlertDialogCancel>
          <AlertDialogAction onClick={onConfirm} className="bg-rose-600 hover:bg-rose-700 text-white" data-testid={`${testid}-confirm`}>
            {confirmLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export const errMsg = (e) => {
  const d = e?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x?.msg || "").filter(Boolean).join(" ");
  return "İşlem başarısız";
};
