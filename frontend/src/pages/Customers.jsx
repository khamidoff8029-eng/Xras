import { useCallback, useDeferredValue, useEffect, useMemo, useState } from "react";
import { api, getList } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Card } from "../components/ui/card";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "../components/ui/table";
import {
  Plus,
  Search,
  Mail,
  Phone,
  Building2,
  MonitorSpeaker,
  Pencil,
  Trash2,
  UserPlus,
} from "lucide-react";
import { toast } from "sonner";
import ManagerPasswordDialog from "../components/ManagerPasswordDialog";
import {
  FormDialog,
  ConfirmDelete,
  errMsg,
} from "../components/FormDialog";


const customerFields = [
  { key: "name", label: "Müşteri Adı" },
  { key: "contact_name", label: "Yetkili Adı" },
  { key: "contact_email", label: "Yetkili E-posta" },
  { key: "contact_phone", label: "Telefon" },

];


export default function Customers() {
  const { isAdmin } = useAuth();
  
  const fields = isAdmin
  ? [...customerFields, { key: "active", label: "Aktif", type: "switch" }]
  : customerFields;

  const [customers, setCustomers] = useState([]);
  const [q, setQ] = useState("");
  const [dlg, setDlg] = useState({
    open: false,
    mode: "create",
    data: {},
  });
  const [mgrDlg, setMgrDlg] = useState(false);
  const [passwordCustomer, setPasswordCustomer] = useState(null);


  const load = useCallback(() =>
    getList("/customers").then((r) => setCustomers(r.data)).catch((e) => toast.error(errMsg(e))), []);


  useEffect(() => {
    load();
  }, [load]);


  const search = useDeferredValue(q.toLowerCase());
  const filtered = useMemo(() => customers.filter(
    (c) =>
      !search ||
      c.name.toLowerCase().includes(search) ||
      (c.manager_name || "")
        .toLowerCase()
        .includes(search)
  ), [customers, search]);


  const submitCustomer = async (form) => {
    const body = {
      name: form.name,
      contact_name: form.contact_name || "",
      contact_email: form.contact_email || "",
      contact_phone: form.contact_phone || "",
      active: !!form.active,
    };

    try {
      if (dlg.mode === "create") {
        await api.post("/customers", body);
        toast.success("Müşteri oluşturuldu");
      } else {
        await api.patch(
          `/customers/${dlg.data.id}`,
          body
        );
        toast.success("Müşteri güncellendi");
      }

      load();
    } catch (e) {
      throw e;
    }
  };


  const submitManager = async (form) => {
    try {
      await api.post("/users/managers", {
        name: form.name,
        email: form.email,
        password: form.password,
        customer_id: form.customer_id,
      });

      toast.success("Yönetici hesabı oluşturuldu");
      load();
    } catch (e) {
      throw e;
    }
  };


  const deleteCustomer = useCallback(async (c) => {
    try {
      await api.delete(`/customers/${c.id}`);

      toast.success(`${c.name} silindi`);

      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  }, [load]);


  const renderedList = useMemo(() => (filtered.map((c) => (

                <TableRow
                  key={c.id}
                  className="hover:bg-[#FAF9F6]"
                  data-testid={`customer-row-${c.id}`}
                >

                  <TableCell>

                    <div className="flex items-center gap-3">

                      <div className="w-9 h-9 rounded-lg bg-[#0F172A] text-[#C5A059] flex items-center justify-center font-bold text-sm">
                        {c.name.substring(0, 2).toUpperCase()}
                      </div>

                      <div>

                        <div className="font-semibold text-slate-900">
                          {c.name}
                        </div>

                        <div className="text-xs text-slate-500 font-mono">
                          {c.id}
                        </div>

                      </div>

                    </div>

                  </TableCell>


                  <TableCell className="font-medium text-slate-800">
                    {c.manager_name || "—"}
                  </TableCell>


                  <TableCell>

                    <div className="text-xs text-slate-600 flex items-center gap-1.5">
                      <Mail className="w-3 h-3" />
                      {c.manager_email || c.contact_email || "—"}
                    </div>

                    <div className="text-xs text-slate-500 flex items-center gap-1.5 mt-1">
                      <Phone className="w-3 h-3" />
                      {c.contact_phone || "—"}
                    </div>

                  </TableCell>


                  <TableCell className="text-center">

                    <div className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-800">

                      <Building2 className="w-3.5 h-3.5 text-slate-400" />

                      {c.branch_count}

                    </div>

                  </TableCell>


                  <TableCell className="text-center">

                    <div className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-800">

                      <MonitorSpeaker className="w-3.5 h-3.5 text-slate-400" />

                      {c.device_count}

                    </div>

                  </TableCell>


                  {isAdmin && (
  <TableCell>
    <Badge
      className={`${
        c.active
          ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-50"
          : "bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-100"
      } border font-semibold`}
    >
      {c.active ? "Aktif" : "Pasif"}
    </Badge>
  </TableCell>
)}


                  <TableCell className="text-right">

                    <div className="inline-flex items-center gap-1">

                      {/* DÜZENLE */}
                      <Button
                        variant="ghost"
                        size="icon"
                        title="Müşteriyi düzenle"
                        data-testid={`customer-edit-${c.id}`}
                        onClick={() =>
                          setDlg({
                            open: true,
                            mode: "edit",
                            data: c,
                          })
                        }
                      >
                        <Pencil className="w-4 h-4 text-slate-500" />
                      </Button>


                      {/* KALICI SİL */}
                      <ConfirmDelete
                        testid={`customer-delete-${c.id}`}
                        title="Müşteriyi kalıcı olarak sil?"
                        desc={`${c.name} müşterisi, şubeleri ve bağlı yönetici hesabı kalıcı olarak silinecek. Bu işlem geri alınamaz.`}
                        confirmLabel="Kalıcı Olarak Sil"
                        onConfirm={() => deleteCustomer(c)}
                        trigger={
                          <Button
                            variant="ghost"
                            size="icon"
                            title="Müşteriyi sil"
                            data-testid={`customer-delete-btn-${c.id}`}
                          >
                            <Trash2 className="w-4 h-4 text-rose-500" />
                          </Button>
                        }
                      />

                    </div>

                  </TableCell>

                </TableRow>

              ))), [filtered, isAdmin, deleteCustomer]);

  return (
    <div className="space-y-6">

      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">

        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">
            Müşteriler & Yöneticiler
          </h1>

          <p className="text-sm text-slate-500 mt-1">
            Xras platformundaki tüm işletme hesapları
          </p>
        </div>


        <div className="flex gap-2">

          <Button
            variant="outline"
            className="border-[#C5A059]/50 text-[#8b6f2f] hover:bg-[#C5A059]/10"
            data-testid="add-manager-button"
            onClick={() => setMgrDlg(true)}
          >
            <UserPlus className="w-4 h-4 mr-1.5" />
            Yeni Yönetici
          </Button>


          <Button
            className="bg-[#0F172A] hover:bg-[#1E293B] text-white"
            data-testid="add-customer-button"
            onClick={() =>
              setDlg({
                open: true,
                mode: "create",
                data: { active: true },
              })
            }
          >
            <Plus className="w-4 h-4 mr-1.5" />
            Yeni Müşteri
          </Button>

        </div>
      </div>


      <Card className="bg-white border-slate-200/80 shadow-sm overflow-hidden">

        <div className="p-4 border-b border-slate-100 flex flex-col sm:flex-row gap-3 items-center justify-between">

          <div className="relative w-full sm:w-96">

            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />

            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Müşteri veya yönetici ara..."
              className="pl-9 bg-white"
              data-testid="customers-search-input"
            />

          </div>


          <div className="text-xs text-slate-500 font-mono uppercase tracking-widest">
            {filtered.length} kayıt
          </div>

        </div>


        <div className="overflow-x-auto">

          <Table>

            <TableHeader>
              <TableRow className="bg-slate-50/60">

                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Müşteri
                </TableHead>

                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Yönetici
                </TableHead>

                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  İletişim
                </TableHead>

                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500 text-center">
                  Şubeler
                </TableHead>

                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500 text-center">
                  Cihazlar
                </TableHead>

                {isAdmin && (
                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Durum
                </TableHead>
                )}

                <TableHead className="text-xs font-semibold uppercase tracking-wider text-slate-500 text-right">
                  İşlemler
                </TableHead>

              </TableRow>
            </TableHeader>


            <TableBody>

              {renderedList}

            </TableBody>

          </Table>

        </div>

      </Card>


      {/* MÜŞTERİ EKLE / DÜZENLE */}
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
            ? "Yeni Müşteri"
            : "Müşteriyi Düzenle"
        }
        fields={fields}
        initial={dlg.data}
        onSubmit={submitCustomer}
        testid="customer-form-dialog"
      >
        {isAdmin && dlg.mode === "edit" && (
          <Button type="button" variant="outline" data-testid="customer-manager-password"
            onClick={() => setPasswordCustomer(dlg.data)}>
            Yönetici Şifresini Değiştir
          </Button>
        )}
      </FormDialog>

      {isAdmin && passwordCustomer && (
        <ManagerPasswordDialog key={passwordCustomer.id} customer={passwordCustomer}
          onClose={() => setPasswordCustomer(null)} />
      )}


      {/* YÖNETİCİ EKLE */}
      <FormDialog
        open={mgrDlg}
        onOpenChange={setMgrDlg}
        title="Yeni Yönetici Hesabı"
        fields={[
          {
            key: "name",
            label: "Ad Soyad",
          },
          {
            key: "email",
            label: "E-posta",
            type: "email",
          },
          {
            key: "password",
            label: "Şifre",
            type: "password",
          },
          {
            key: "customer_id",
            label: "Müşteri",
            type: "select",
            options: customers
              .filter((c) => c.active)
              .map((c) => ({
                value: c.id,
                label: c.name,
              })),
          },
        ]}
        initial={{}}
        onSubmit={submitManager}
        testid="manager-form-dialog"
      />

    </div>
  );
}
