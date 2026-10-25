import { useEffect, useRef, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "./ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "./ui/alert-dialog";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { PasswordInput } from "./ui/password-input";
import { Label } from "./ui/label";
import { Textarea } from "./ui/textarea";
import { Switch } from "./ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Checkbox } from "./ui/checkbox";
import { toast } from "sonner";

const EMPTY_FORM = {};
export function FormDialog({ open, onOpenChange, title, description, fields, initial = EMPTY_FORM, onSubmit, submitLabel = "Kaydet", testid, children }) {
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  const [readingFile, setReadingFile] = useState(false);
  const fileRead = useRef(0);
  const openRef = useRef(open);
  openRef.current = open;
  const busyRef = useRef(false);
  const initialRef = useRef(initial);
  initialRef.current = initial;
  useEffect(() => {
    fileRead.current += 1;
    setReadingFile(false);
    if (open) setForm(initialRef.current || {});
  }, [open]);
  const set = (k, v, clearFields = [], clearValues = {}) => setForm((f) => ({
    ...f, ...Object.fromEntries(clearFields.map((key) => [key, []])), ...clearValues, [k]: v,
  }));
  const submit = async () => {
    if (busyRef.current || readingFile) return;
    busyRef.current = true;
    setBusy(true);
    try {
      await onSubmit(form);
      onOpenChange(false);
    } catch (e) {
      toast.error(e?.response ? errMsg(e) : (e?.message || "İşlem başarısız"));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(value) => { if (!busyRef.current) onOpenChange(value); }}>
      <DialogContent className="max-w-lg max-h-[85vh] overflow-y-auto" data-testid={testid}>
        <DialogHeader>
          <DialogTitle className="font-display">{title}</DialogTitle>
        </DialogHeader>
        {description && <p className="text-sm text-amber-700" data-testid={`${testid}-description`}>{description}</p>}
        <div className="space-y-4 py-2">
          {(typeof fields === "function" ? fields(form) : fields).map((f) => (
            <div key={f.key} className="space-y-2">
              <Label>{f.label}</Label>
              {f.type === "textarea" ? (
                <Textarea value={form[f.key] || ""} onChange={(e) => set(f.key, e.target.value)} placeholder={f.placeholder} data-testid={`${testid}-field-${f.key}`} />
              ) : f.type === "switch" ? (
                <div className="pt-1">
                  <Switch checked={!!form[f.key]} onCheckedChange={(v) => set(f.key, v)} data-testid={`${testid}-field-${f.key}`} />
                </div>
              ) : f.type === "select" ? (
                <Select disabled={f.disabled} value={form[f.key] != null ? String(form[f.key]) : (f.nullable ? "__unassigned__" : "")} onValueChange={(v) => set(f.key, f.nullable && v === "__unassigned__" ? null : v, f.clearFields, f.clearValues)}>
                  <SelectTrigger data-testid={`${testid}-field-${f.key}`}>
                    <SelectValue placeholder={f.placeholder || "Seçin"} />
                  </SelectTrigger>
                  <SelectContent>
                    {(f.options || []).map((o) => (
                      <SelectItem key={o.value ?? "__unassigned__"} value={o.value == null && f.nullable ? "__unassigned__" : String(o.value)}>{o.label}</SelectItem>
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
                  onChange={async (e) => {
                    const file = e.target.files?.[0] || null;
                    set(f.key, file);
                    const readId = ++fileRead.current;
                    setReadingFile(false);
                    if (!file || !f.onFileSelect) return;
                    setReadingFile(true);
                    try {
                      const detected = await f.onFileSelect(file);
                      if (readId !== fileRead.current || !openRef.current) return;
                      setForm((current) => current[f.key] !== file ? current : { ...current,
                        ...Object.fromEntries(Object.entries(detected).filter(([key]) => current[key] === form[key])),
                      });
                    } catch {
                      if (readId === fileRead.current && openRef.current) toast.error("Dosya bilgileri okunamadı; bilgileri elle girebilirsiniz.");
                    } finally {
                      if (readId === fileRead.current && openRef.current) setReadingFile(false);
                    }
                  }}
                  data-testid={`${testid}-field-${f.key}`}
                  className="cursor-pointer"
                />
              ) : f.type === "password" ? (
                <PasswordInput
                  disabled={busy || f.disabled}
                  value={form[f.key] ?? ""}
                  onChange={(e) => set(f.key, e.target.value, f.clearFields, f.clearValues)}
                  placeholder={f.placeholder}
                  aria-label={f.label}
                  autoComplete={f.autoComplete || "new-password"}
                  data-testid={`${testid}-field-${f.key}`}
                />
              ) : (
                <Input
                  type={f.type || "text"}
                  disabled={f.disabled}
                  value={form[f.key] ?? ""}
                  onChange={(e) => set(f.key, f.type === "number" ? Number(e.target.value) : e.target.value, f.clearFields, f.clearValues)}
                  placeholder={f.placeholder}
                  data-testid={`${testid}-field-${f.key}`}
                />
              )}
            </div>
          ))}
        </div>
        {children}
        {readingFile && <p role="status" className="text-sm text-slate-500">Dosya bilgileri okunuyor…</p>}
        <DialogFooter>
          <Button disabled={busy} variant="ghost" onClick={() => onOpenChange(false)} data-testid={`${testid}-cancel`}>İptal</Button>
          <Button disabled={busy || readingFile} onClick={submit} className="bg-[#C5A059] hover:bg-[#B38F46] text-white" data-testid={`${testid}-submit`}>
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
