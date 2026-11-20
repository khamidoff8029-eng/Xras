"""Compact Tkinter storefront UI. Connection administration lives in Settings."""
import tkinter as tk
import math
from tkinter import ttk

BACKGROUND = "#0F172A"
PANEL = "#172238"
FOREGROUND = "#FAF9F6"
NAVY = "#0F172A"
GOLD = "#C5A059"
MUTED = "#A1ABBA"


def progress_time(milliseconds):
    if type(milliseconds) is not int or milliseconds < 0: return "—:—:—"
    seconds = milliseconds // 1000
    return "%02d:%02d:%02d" % (seconds // 3600, seconds // 60 % 60, seconds % 60)


def connection_display(message):
    if message.startswith("Bağlı"):
        return "Bağlı", "#15803D", ""
    if message.startswith("Config"):
        return "Bağlanıyor", GOLD, "Cihaz doğrulanıyor…"
    if message == "Bağlantı bekleniyor":
        return "Bağlı değil", MUTED, "Bağlantı için Ayarlar'ı açın."
    if message == "Bağlantı durduruldu.":
        return "Bağlı değil", MUTED, "Bağlantı durduruldu."
    if message.startswith("Player kapanıyor"):
        return "Kapanıyor", MUTED, message
    return "Kontrol gerekli", "#B91C1C", message


class PlayerView:
    def __init__(self, app):
        self.app, self.root = app, app.root
        self.syncing_volume = False
        self.programmatic_volume = None
        self.connected = False
        self.has_track = False
        self.settings_window = None
        root = self.root
        self.announcement_window = None
        root.title("XRAS - PLAYER")
        root.geometry("700x530")
        root.minsize(640, 530)
        root.configure(bg=BACKGROUND)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = tk.Frame(root, bg=BACKGROUND, padx=24, pady=14)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self.label(header, "XRAS - PLAYER", fg=FOREGROUND, font=("Segoe UI", 16, "bold")).grid(row=0, column=0, sticky="w", padx=(44, 0))
        emblem = tk.Canvas(header, width=32, height=32, bg=BACKGROUND, highlightthickness=0)
        emblem.place(x=0, y=0)
        emblem.create_line(1, 17, 7, 17, 11, 7, 15, 27, 20, 3, 24, 22, 28, 13, 32, 13,
                           fill=GOLD, width=3, joinstyle="round")
        tk.Frame(root, bg="#35425A", height=1).grid(row=0, column=0, sticky="sew")

        body = tk.Frame(root, bg=BACKGROUND, padx=24, pady=18)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)
        state = tk.Frame(body, bg=BACKGROUND)
        state.grid(row=0, column=1, sticky="e")
        self.dot = self.label(state, "●", fg=MUTED, font=("Segoe UI", 11))
        self.dot.pack(side="left", padx=(0, 5))
        self.connection = tk.StringVar(value="Bağlı değil")
        self.label(state, textvariable=self.connection, font=("Segoe UI", 9)).pack(side="left")

        self.cover = tk.Canvas(body, width=210, height=210, bg="#101923", highlightthickness=1,
                               highlightbackground="#35425A", takefocus=0)
        self.cover.grid(row=0, column=0, rowspan=7, sticky="nw", padx=(0, 24))
        for line in range(15):
            points = []
            for x in range(0, 213, 3):
                y = 164 + line * 2 + 19 * math.sin(x / 50 + line / 15)
                points.extend((x, y))
            self.cover.create_line(*points, fill="#735F3D" if line % 3 else GOLD, width=1)
        self.cover.create_text(105, 95, text="XRAS", fill=GOLD, font=("Segoe UI", 32, "bold"))
        self.cover.create_text(105, 128, text="MAĞAZA MÜZİK SİSTEMİ", fill=FOREGROUND, font=("Segoe UI", 7))
        self.label(body, "ŞU AN ÇALIYOR", fg=GOLD, font=("Segoe UI", 9, "bold")).grid(row=0, column=1, sticky="w", pady=(0, 6), padx=(0, 120))
        self.title = tk.StringVar(value="Henüz parça yok")
        self.artist = tk.StringVar(value="")
        self.title_label = self.label(body, textvariable=self.title, font=("Segoe UI", 15, "bold"), wraplength=340, height=2, width=1)
        self.title_label.configure(anchor="w", justify="left")
        self.title_label.grid(row=1, column=1, sticky="ew")
        self.artist_label = self.label(body, textvariable=self.artist, fg=MUTED, font=("Segoe UI", 10), wraplength=340, height=1, width=1)
        self.artist_label.configure(anchor="w", justify="left")
        self.artist_label.grid(row=2, column=1, sticky="ew", pady=(3, 6))
        self.duration = tk.StringVar(value="Süre: —")
        self.duration_label = self.label(body, textvariable=self.duration, fg=MUTED, font=("Segoe UI", 9))
        self.duration_label.grid(row=3, column=1, sticky="w")
        self.flow_label = self.label(body, "Yayın akışı otomatik olarak devam ediyor.", fg=MUTED,
                                    font=("Segoe UI", 8), anchor="w", justify="left", wraplength=330)
        self.flow_label.configure(wraplength=180)
        self.flow_label.grid(row=5, column=1, sticky="ew", pady=(6, 0))
        # Theme-independent elements prevent the native white progress trough.
        progress_style = ttk.Style(root)
        for element in ("trough", "pbar"):
            name = "XRAS.Progress." + element
            if name not in progress_style.element_names():
                progress_style.element_create(name, "from", "clam", "Horizontal.Progressbar." + element)
        progress_style.layout("XRAS.Horizontal.TProgressbar", [("XRAS.Progress.trough", {
            "sticky": "nswe", "children": [("XRAS.Progress.pbar", {"side": "left", "sticky": "ns"})]})])
        progress_style.configure("XRAS.Horizontal.TProgressbar", background=GOLD,
                                 troughcolor="#35425A", bordercolor="#35425A",
                                 lightcolor=GOLD, darkcolor=GOLD, borderwidth=0, thickness=6)
        self.progress = ttk.Progressbar(body, orient="horizontal", mode="determinate", maximum=1,
                                        takefocus=False, style="XRAS.Horizontal.TProgressbar")
        self.progress.grid(row=4, column=1, sticky="ew", pady=(6, 0))

        volume_row = tk.Frame(body, bg=BACKGROUND)
        volume_row.grid(row=6, column=1, sticky="ew", pady=(6, 7))
        volume_row.columnconfigure(1, weight=1)
        self.label(volume_row, "Ses", fg=MUTED, font=("Segoe UI", 9)).grid(row=0, column=0, padx=(0, 10))
        self.volume = tk.DoubleVar(value=50)
        self.volume_text = tk.StringVar(value="%50")
        style = ttk.Style(root)
        for element in ("trough", "slider"):
            name = "XRAS.Scale." + element
            if name not in style.element_names():
                style.element_create(name, "from", "clam", "Horizontal.Scale." + element)
        style.layout("XRAS.Horizontal.TScale", [("XRAS.Scale.trough", {
            "sticky": "we", "children": [("XRAS.Scale.slider", {"side": "left", "sticky": ""})]})])
        style.configure("XRAS.Horizontal.TScale", background=GOLD, troughcolor="#35425A",
                        bordercolor="#35425A", lightcolor=GOLD, darkcolor=GOLD)
        self.slider = ttk.Scale(volume_row, from_=0, to=100, orient="horizontal", variable=self.volume,
                                command=self.volume_changed, style="XRAS.Horizontal.TScale",
                                state="disabled", takefocus=1)
        self.slider.grid(row=0, column=1, sticky="ew")
        self.label(volume_row, textvariable=self.volume_text, font=("Segoe UI", 9), width=5, anchor="e").grid(row=0, column=2)

        self.device_name = tk.StringVar(value="Cihaz bağlı değil")
        self.branch = tk.StringVar(value="Şube bilgisi yok")
        self.notice = tk.StringVar()
        self.program_status=tk.StringVar()
        self.label(body,textvariable=self.program_status,fg=GOLD,font=('Segoe UI',8),anchor='w',width=1).grid(row=7,column=0,columnspan=2,sticky='ew')
        self.notice_label = self.label(body, textvariable=self.notice, fg=MUTED, font=("Segoe UI", 9), wraplength=340, height=2, width=1)
        self.notice_label.configure(anchor="w", justify="left")
        self.notice_label.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        footer = tk.Frame(root, bg=BACKGROUND, padx=24, pady=12)
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        announcement = tk.Frame(footer, bg=PANEL, highlightthickness=1, highlightbackground=GOLD)
        announcement.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 7))
        announcement.columnconfigure(0, weight=1)
        self.announcement_button = tk.Button(announcement, text="ACİL ANONS", command=self.open_announcement,
                  relief="flat", bd=0, bg=PANEL, fg=GOLD, activebackground="#253148", activeforeground=FOREGROUND,
                  anchor="w", font=("Segoe UI", 10, "bold"), padx=14, pady=9)
        self.announcement_button.grid(row=0, column=0, sticky="ew")
        self.allowance = tk.StringVar(value="Hakkınız: -- / --")
        tk.Label(announcement, textvariable=self.allowance, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9), padx=14).grid(row=0, column=1)
        tk.Frame(footer, bg="#35425A", height=1).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 12))
        info = tk.Frame(footer, bg=BACKGROUND)
        info.grid(row=2, column=0, sticky="ew")
        self.label(info, textvariable=self.device_name, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.label(info, textvariable=self.branch, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        tk.Button(footer, text="Ayarlar", command=self.open_settings, relief="flat", bd=0,
                  bg=BACKGROUND, fg=MUTED, activebackground=PANEL, activeforeground=FOREGROUND,
                  font=("Segoe UI", 11), padx=14, pady=8).grid(row=2, column=1, sticky="e")
        root.bind("<Configure>", self.resize)
        self.build_settings()
        app.status.trace_add("write", self.status_changed)
        self.status_changed()

    @staticmethod
    def label(parent, text=None, **kwargs):
        return tk.Label(parent, text=text, bg=BACKGROUND, fg=kwargs.pop("fg", FOREGROUND), **kwargs)

    @staticmethod
    def compact(text, limit):
        text = " ".join(str(text).split())
        return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"

    def build_settings(self):
        app = self.app
        window = self.settings_window = tk.Toplevel(self.root)
        window.withdraw()
        window.title("XRAS Player · Ayarlar")
        window.configure(bg=BACKGROUND)
        window.geometry("480x440")
        window.minsize(380, 400)
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self.hide_settings)
        frame = tk.Frame(window, bg=BACKGROUND, padx=20, pady=18)
        frame.pack(fill="both", expand=True)
        self.settings_heading = self.label(frame, "Bağlantı Ayarları", font=("Segoe UI", 15, "bold"))
        self.settings_heading.pack(anchor="w", pady=(0, 12))
        self.pairing_identity = tk.StringVar(value="HTTPS backend adresini ve panelden verilen cihaz anahtarını girin. Bağlantı doğrulanmadan yayın başlamaz.")
        self.label(frame, textvariable=self.pairing_identity, fg=MUTED, font=("Segoe UI", 9), wraplength=430).pack(anchor="w", pady=(0, 10))
        self.entries = []
        for label, variable, mask in [("Backend adresi", app.address, ""), ("Cihaz anahtarı", app.key, "*")]:
            self.label(frame, label, font=("Segoe UI", 9)).pack(anchor="w")
            entry = ttk.Entry(frame, textvariable=variable, show=mask)
            entry.pack(fill="x", pady=(4, 10))
            self.entries.append(entry)
        row = tk.Frame(frame, bg=BACKGROUND)
        row.pack(fill="x", pady=(0, 10))
        self.connect_button = ttk.Button(row, text="Doğrula ve Bağlan", command=app.connect)
        self.connect_button.pack(side="left")
        ttk.Button(row, text="Bağlantıyı Durdur", command=app.stop_connection).pack(side="left", padx=(8, 0))
        ttk.Checkbutton(frame, text="Windows oturum açılışında başlat", variable=app.start_at_login,
                        command=app.toggle_autostart).pack(anchor="w", pady=(0, 10))
        self.label(frame, textvariable=app.status, fg=MUTED, font=("Segoe UI", 9), wraplength=395).pack(anchor="w", fill="x")
        from release import VERSION
        self.update_status = tk.StringVar(value="Sürüm " + VERSION + " · Güncellemeler otomatik çalıştırılmaz.")
        self.label(frame, textvariable=self.update_status, fg=MUTED, font=("Segoe UI", 8), wraplength=430).pack(anchor="w", pady=(8, 0))
        ttk.Button(frame, text="Güncelleme kontrolü", command=app.check_updates).pack(anchor="w", pady=(5, 0))
        ttk.Button(frame, text="Player'dan Çık", command=app.close).pack(anchor="e", side="bottom")

    def open_pairing(self):
        self.settings_heading.configure(text="Cihaz Eşleştirme")
        self.open_settings()

    def open_settings(self):
        if not self.app.exiting:
            self.app.show_window()
            self.settings_window.deiconify()
            self.settings_window.lift()

    def hide_settings(self):
        self.settings_window.withdraw()

    def resize(self, event):
        if event.widget == self.root:
            width = max(220, event.width - 282)
            for label in (self.title_label, self.artist_label, self.flow_label):
                label.configure(wraplength=width)
            self.notice_label.configure(wraplength=max(300, event.width - 48))

    def status_changed(self, *args):
        text, color, detail = connection_display(self.app.status.get())
        self.connection.set(text)
        self.dot.configure(fg=color)
        self.notice.set(detail)
        if text in ("Bağlı değil", "Kapanıyor"):
            self.connected = False
            self.slider.configure(state="disabled")

    def config_received(self, config):
        self.connected = True
        self.device_name.set(self.compact(config["name"], 36))
        self.branch.set(self.compact(config.get("branch_name") or "Şube bilgisi paylaşılmadı", 42))
        self.settings_heading.configure(text="Bağlantı Ayarları")
        self.pairing_identity.set("Müşteri: {0} · Şube: {1} · Cihaz: {2}".format(
            config.get("customer_name") or config.get("customer_id") or "Paylaşılmadı",
            config.get("branch_name") or "Şube atanmamış", config.get("name") or config.get("device_id")))
        self.slider.configure(state="normal")
        self.sync_volume(self.app.stop.sync_volume(config["volume"]))

    def sync_volume(self, volume):
        self.syncing_volume = True
        try:
            if int(self.volume.get()) != int(volume):
                self.programmatic_volume = int(volume)
                self.volume.set(volume)
            self.volume_text.set(f"%{int(volume)}")
        finally:
            self.syncing_volume = False

    def volume_changed(self, value):
        value = int(float(value))
        self.volume_text.set(f"%{value}")
        if self.programmatic_volume == value:
            self.programmatic_volume = None
            return
        self.programmatic_volume = None
        if not self.syncing_volume and self.connected and not self.app.stop.is_set():
            self.app.set_volume(value)

    def open_announcement(self):
        if self.app.exiting:
            return
        self.app.show_window()
        if self.announcement_window is None:
            window = self.announcement_window = tk.Toplevel(self.root)
            window.title("ACİL ANONS")
            window.configure(bg=BACKGROUND)
            window.geometry("460x510")
            window.minsize(420, 510)
            window.transient(self.root)
            window.protocol("WM_DELETE_WINDOW", window.withdraw)
            frame = tk.Frame(window, bg=BACKGROUND, padx=22, pady=18)
            frame.pack(fill="both", expand=True)
            self.label(frame, "ACİL ANONS", fg=GOLD, font=("Segoe UI", 16, "bold")).pack(anchor="w")
            self.label(frame, "Kısa ve acil anonslar için kullanın.", fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 12))
            self.announcement_text = tk.Text(frame, height=5, wrap="word", bg=PANEL, fg=FOREGROUND,
                    insertbackground=GOLD, relief="flat", highlightthickness=1, highlightbackground="#35425A",
                    font=("Segoe UI", 11), padx=10, pady=10, undo=False)
            self.announcement_text.pack(fill="both", expand=True)
            self.announcement_placeholder = tk.Label(self.announcement_text, text="Anonsunuzu buraya yazın...",
                    bg=PANEL, fg=MUTED, font=("Segoe UI", 10), cursor="xterm")
            self.announcement_placeholder.place(x=10, y=10)
            self.announcement_placeholder.bind("<Button-1>", lambda event: self.announcement_text.focus_set())
            self.announcement_text.bind("<<Modified>>", self.announcement_changed)
            self.announcement_count = tk.StringVar(value="0 / 100")
            tk.Label(self.announcement_text, textvariable=self.announcement_count, bg=PANEL,
                     fg=MUTED, font=("Segoe UI", 9)).place(relx=1, rely=1, x=-10, y=-8, anchor="se")
            self.staff_email = tk.StringVar()
            self.staff_password = tk.StringVar()
            self.label(frame, "Yetkili XRAS / Manager hesabı", fg=MUTED).pack(anchor="w", pady=(8, 0))
            tk.Entry(frame, textvariable=self.staff_email, bg=PANEL, fg=FOREGROUND, insertbackground=FOREGROUND).pack(fill="x")
            tk.Entry(frame, textvariable=self.staff_password, show="•", bg=PANEL, fg=FOREGROUND, insertbackground=FOREGROUND).pack(fill="x", pady=(4, 0))
            self.publish_button = tk.Button(frame, text="ANONSU YAYINLA", state="disabled", relief="flat",
                    bg=GOLD, disabledforeground=NAVY, font=("Segoe UI", 10, "bold"), pady=9, command=self.publish_emergency)
            self.publish_button.pack(fill="x", pady=(16, 0))
            self.label(frame, "Anons sırasında müzik kısılır, anons bitince normale döner.",
                       fg=MUTED, font=("Segoe UI", 8), wraplength=400).pack(pady=(10, 3))
            self.emergency_message = tk.StringVar(value="Hak bilgisi ve kurulu dil sesi doğrulanmalıdır.")
            self.label(frame, textvariable=self.emergency_message, fg=GOLD, font=("Segoe UI", 8), wraplength=400).pack()
        self.announcement_window.deiconify()
        self.announcement_window.lift()
        if hasattr(self.app, "refresh_emergency"): self.app.refresh_emergency()

    def emergency_quota(self, quota):
        self.allowance.set("Kalan: %s / %s · Kullanılan: %s · Bekleyen: %s" % (quota["remaining"], quota["limit"], quota["used"], quota["reserved"]))
        self.emergency_allowed = bool(quota.get("enabled") and quota.get("remaining", 0) > 0)
        if getattr(self, "publish_button", None):
            self.publish_button.configure(state="normal" if self.emergency_allowed and not getattr(self.app, "emergency_busy", False) else "disabled")

    def emergency_working(self):
        self.publish_button.configure(state="disabled")
        self.emergency_message.set("Ses hazırlanıyor ve cihaz hakkı doğrulanıyor…")

    def emergency_result(self, ok, message):
        if getattr(self, "emergency_message", None): self.emergency_message.set(message)
        if getattr(self, "publish_button", None):
            self.publish_button.configure(state="normal" if getattr(self, "emergency_allowed", False) and not getattr(self.app, "emergency_busy", False) else "disabled")

    def publish_emergency(self):
        password = self.staff_password.get()
        self.staff_password.set("")
        self.app.publish_emergency(self.announcement_text.get("1.0", "end-1c"), self.staff_email.get(), password)

    def announcement_changed(self, event=None):
        text = self.announcement_text
        if not text.edit_modified():
            return
        value = text.get("1.0", "end-1c")
        if len(value) > 100:
            text.delete("1.0", "end")
            text.insert("1.0", value[:100])
            value = value[:100]
        self.announcement_count.set(f"{len(value)} / 100")
        if value:
            self.announcement_placeholder.place_forget()
        else:
            self.announcement_placeholder.place(x=10, y=10)
        text.edit_modified(False)

    def hide_auxiliary(self):
        self.hide_settings()
        if self.announcement_window is not None:
            self.announcement_window.withdraw()

    def music_event(self, kind, value):
        if kind == "progress":
            self.program_status.set(self.compact(value.get('program_status',''),100))
            position, total = value.get("position_ms"), value.get("duration_ms")
            remaining = (total - position if type(position) is int and type(total) is int
                         and 0 <= position <= total else None)
            self.duration.set(progress_time(position) + " / " + progress_time(total)
                              + "  ·  Kalan " + progress_time(remaining))
            self.progress.configure(maximum=total or 1, value=position or 0)
        elif kind == "track":
            self.has_track = True
            self.title.set(self.compact(value["title"], 64))
            self.artist.set(self.compact(value["artist"], 42))
            self.duration.set("Süre: " + value.get("duration", "—"))
            self.progress.configure(maximum=1, value=0)
        elif kind == "volume":
            # Read the current session value: an older queued event must not
            # overwrite a slider adjustment made after that event was emitted.
            current = self.app.stop.current_volume()
            self.sync_volume(value if current is None else current)
        elif kind == "music" and not value.startswith("Çalıyor:"):
            self.notice.set(value)
            if value == "Müzik durduruldu." or self.app.stop.is_set() or "Uygun parça yok" in value:
                self.has_track = False
                self.title.set("Henüz parça yok")
                self.artist.set("")
                self.duration.set("Süre: —")
                self.progress.configure(maximum=1, value=0)

    def reset(self):
        self.connected, self.has_track = False, False
        self.title.set("Henüz parça yok")
        self.artist.set("")
        self.duration.set("Süre: —")
        self.program_status.set('')
        self.progress.configure(maximum=1, value=0)
        self.slider.configure(state="disabled")
