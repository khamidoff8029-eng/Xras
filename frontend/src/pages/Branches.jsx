import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Badge } from "../components/ui/badge";
import { Plus, Search, MapPin, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import {
  FormDialog,
  ConfirmDelete,
  errMsg,
} from "../components/FormDialog";


export default function Branches() {
  const { isAdmin } = useAuth();

  const [branches, setBranches] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [q, setQ] = useState("");

  const [dlg, setDlg] = useState({
    open: false,
    mode: "create",
    data: {},
  });


  const load = () =>
    api.get("/branches").then((r) => setBranches(r.data));


  useEffect(() => {
    load();

    if (isAdmin) {
      api.get("/customers").then((r) =>
        setCustomers(
          r.data.filter((c) => c.active)
        )
      );
    }
  }, [isAdmin]);


  const filtered = branches.filter(
    (b) =>
      !q ||
      b.name.toLowerCase().includes(q.toLowerCase()) ||
      (b.city || "").toLowerCase().includes(q.toLowerCase())
  );


  const submit = async (form) => {
    const body = {
      name: form.name,
      city: form.city || "",
      address: form.address || "",
      active: !!form.active,

      ...(isAdmin && dlg.mode === "create"
        ? { customer_id: form.customer_id }
        : {}),
    };

    try {
      if (dlg.mode === "create") {
        await api.post("/branches", body);
        toast.success("Şube oluşturuldu");
      } else {
        await api.patch(
          `/branches/${dlg.data.id}`,
          body
        );

        toast.success("Şube güncellendi");
      }

      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };


  const remove = async (b) => {
    try {
      await api.delete(`/branches/${b.id}`);

      toast.success(`${b.name} silindi`);

      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };


  const fields = [
    ...(isAdmin && dlg.mode === "create"
      ? [
          {
            key: "customer_id",
            label: "Müşteri",
            type: "select",
            options: customers.map((c) => ({
              value: c.id,
              label: c.name,
            })),
          },
        ]
      : []),

    {
      key: "name",
      label: "Şube Adı",
    },

    {
      key: "city",
      label: "Şehir",
    },

    {
      key: "address",
      label: "Adres",
    },

    {
      key: "active",
      label: "Aktif",
      type: "switch",
    },
  ];


  return (
    <div className="space-y-6">

      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">

        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">
            Şubeler
          </h1>

          <p className="text-sm text-slate-500 mt-1">
            Fiziksel lokasyonlarınızı ve atanmış cihazları yönetin
          </p>
        </div>


        <Button
          className="bg-[#0F172A] hover:bg-[#1E293B] text-white"
          data-testid="add-branch-button"
          onClick={() =>
            setDlg({
              open: true,
              mode: "create",
              data: { active: true },
            })
          }
        >
          <Plus className="w-4 h-4 mr-1.5" />
          Yeni Şube
        </Button>

      </div>


      <div className="relative w-full sm:max-w-md">

        <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />

        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Şube veya şehir ara..."
          className="pl-9 bg-white"
          data-testid="branches-search-input"
        />

      </div>


      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">

        {filtered.map((b) => {

  const deviceStatus =
    b.device?.status || "offline";

  const branchActive =
    b.effective_active ?? b.active;

  return (
            <Card
              key={b.id}
              data-testid={`branch-card-${b.id}`}
              className="p-5 bg-white border border-slate-200/80 shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all duration-300 relative overflow-hidden"
            >

              <div
                className={`absolute top-0 left-0 right-0 h-1 ${
                  branchActive
                    ? "bg-[#C5A059]"
                    : "bg-slate-300"
                }`}
              />


              <div className="flex items-start justify-between mb-4">

                <div className="min-w-0">

                  <div className="text-[11px] uppercase tracking-widest text-slate-500 font-mono">
                    {b.customer_name || "—"}
                  </div>

                  <h3 className="font-display text-lg font-semibold text-slate-900 mt-1 truncate">
                    {b.name}
                  </h3>

                </div>


                {/* ŞUBE DURUMU */}
                <Badge
                  className={`${
                    branchActive
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
                      : "bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-100"
                  } border font-semibold text-[10px]`}
                >
                  {branchActive ? "Aktif" : "Pasif"}
                </Badge>

              </div>


              <div className="space-y-3 text-sm">

                <div className="flex items-center gap-2 text-slate-600">

                  <MapPin className="w-3.5 h-3.5 text-slate-400" />

                  <span className="truncate">
                    {b.city || "—"} · {b.address || "—"}
                  </span>

                </div>


                <div className="flex items-center justify-between gap-3">

                  <div className="text-xs text-slate-500 font-mono">
                    {b.device
                      ? b.device.name
                      : "Cihaz atanmadı"}
                  </div>


                  {/* CİHAZ BAĞLANTI DURUMU */}
                  <Badge
                    className={`${
                      deviceStatus === "online"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
                        : "bg-rose-50 text-rose-700 border-rose-200 hover:bg-rose-50"
                    } border font-semibold text-[10px]`}
                  >

                    <span
                      className={`w-1.5 h-1.5 rounded-full mr-1.5 ${
                        deviceStatus === "online"
                          ? "bg-emerald-500"
                          : "bg-rose-500"
                      }`}
                    />

                    {deviceStatus === "online"
                      ? "Çevrimiçi"
                      : "Çevrimdışı"}

                  </Badge>

                </div>

              </div>


              <div className="mt-5 pt-4 border-t border-slate-100 flex items-center justify-end gap-1">

                <Button
                  variant="ghost"
                  size="sm"
                  className="text-[#8b6f2f] hover:text-[#C5A059]"
                  data-testid={`branch-manage-${b.id}`}
                  onClick={() =>
                    setDlg({
                      open: true,
                      mode: "edit",
                      data: b,
                    })
                  }
                >
                  <Pencil className="w-3.5 h-3.5 mr-1" />
                  Düzenle
                </Button>


                <ConfirmDelete
                  testid={`branch-delete-${b.id}`}
                  title="Şubeyi sil?"
                  desc={`${b.name} kalıcı olarak silinecek.`}
                  onConfirm={() => remove(b)}
                  trigger={
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-rose-500 hover:text-rose-600"
                      data-testid={`branch-delete-btn-${b.id}`}
                    >
                      <Trash2 className="w-3.5 h-3.5 mr-1" />
                      Sil
                    </Button>
                  }
                />

              </div>

            </Card>
          );
        })}

      </div>


      <FormDialog
        open={dlg.open}
        onOpenChange={(v) =>
          setDlg((d) => ({
            ...d,
            open: v,
          }))
        }
        title={
          dlg.mode === "create"
            ? "Yeni Şube"
            : "Şubeyi Düzenle"
        }
        fields={fields}
        initial={dlg.data}
        onSubmit={submit}
        testid="branch-form-dialog"
      />

    </div>
  );
}