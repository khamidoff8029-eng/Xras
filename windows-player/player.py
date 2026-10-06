"""XRAS Windows Player stage 1. Standard library only; run with Python 3.10+."""
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import socket
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

VERSION = "0.1.0"
HEARTBEAT_SECONDS = 30


class PlayerError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward a device key to a redirected host.


class Client:
    def __init__(self, address, key):
        parts = urlsplit(address.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.path.rstrip("/") not in ("", "/api"):
            raise PlayerError("Backend adresi http(s)://sunucu[:port] veya /api ile bitmeli.")
        self.base = address.strip().rstrip("/")
        if not self.base.endswith("/api"):
            self.base += "/api"
        self.key = key.strip()
        if not self.key or any(ord(c) < 33 or ord(c) > 126 for c in self.key):
            raise PlayerError("Geçerli bir cihaz anahtarı girin.")
        self.opener = build_opener(NoRedirect())

    def request(self, path, body=None):
        headers = {"X-Device-Key": self.key, "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        try:
            with self.opener.open(Request(self.base + path, data=data, headers=headers), timeout=10) as response:
                result = json.loads(response.read())
        except HTTPError as exc:
            exc.close()
            messages = {401: "Cihaz anahtarı geçersiz. Kurulumu kontrol edin.",
                        403: "Cihaz, müşteri veya şube pasif. Panelden kontrol edin."}
            raise PlayerError(messages.get(exc.code, f"Backend HTTP {exc.code} hatası."), exc.code) from None
        except (URLError, TimeoutError, OSError):
            raise PlayerError("Backend bağlantısı kurulamadı. Adresi ve ağı kontrol edin.") from None
        except (ValueError, UnicodeError):
            raise PlayerError("Backend geçerli JSON döndürmedi.") from None
        if not isinstance(result, dict):
            raise PlayerError("Backend yanıtı beklenen yapıda değil.")
        return result

    def config(self):
        result = self.request("/player/config")
        if not isinstance(result.get("device_id"), str) or not result["device_id"] or not isinstance(result.get("name"), str) or type(result.get("volume")) is not int or not 0 <= result["volume"] <= 100:
            raise PlayerError("Cihaz config yanıtı geçersiz.")
        return result

    def heartbeat(self):
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            ip = ""
        result = self.request("/player/heartbeat", {"ip": ip, "version": VERSION})
        if result.get("ok") is not True or not isinstance(result.get("server_time"), str):
            raise PlayerError("Heartbeat yanıtı geçersiz.")
        return result


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    """DPAPI current-user protection; ciphertext works only for this Windows user."""
    if os.name != "nt":
        raise PlayerError("Güvenli anahtar saklama Windows gerektirir.")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        function = crypt.CryptUnprotectData
        function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        args = [ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)]
    else:
        function = crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        args = [ctypes.byref(source), "XRAS device key", None, None, None, 1, ctypes.byref(target)]
    function.restype = wintypes.BOOL
    if not function(*args):
        raise PlayerError(f"Windows güvenli anahtar saklama işlemi başarısız (kod {ctypes.get_last_error()}).")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class Settings:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "XRASPlayer" / "settings.json"

    def save(self, client):
        encrypted = base64.b64encode(protect(client.key.encode())).decode("ascii")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"address": client.base, "protected_key": encrypted}), encoding="utf-8")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def load(self):
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            key = protect(base64.b64decode(data["protected_key"], validate=True), decrypt=True).decode()
            return Client(data["address"], key)
        except (ValueError, KeyError, OSError, PlayerError):
            raise PlayerError("Kayıtlı kurulum okunamadı. Adresi ve cihaz anahtarını yeniden girin.") from None


def run_session(client, stop, emit, save=None, interval=HEARTBEAT_SECONDS):
    """Validate before saving, heartbeat immediately, retry network errors periodically."""
    verified = False
    while not stop.is_set():
        try:
            if not verified:
                config = client.config()
                if save:
                    save(client)
                verified = True
                emit("config", config)
            result = client.heartbeat()
            emit("online", result["server_time"])
        except (PlayerError, OSError) as exc:
            emit("error", str(exc))
            if isinstance(exc, PlayerError) and exc.status in (401, 403):
                emit("stopped", None)
                return
        if stop.wait(interval):
            break
    emit("stopped", None)


class App:
    def __init__(self, root):
        self.root, self.settings = root, Settings()
        self.events, self.stop = queue.Queue(), threading.Event()
        self.worker = None
        root.title("XRAS Windows Player — Kurulum ve Bağlantı")
        root.geometry("560x320")
        frame = ttk.Frame(root, padding=20)
        frame.pack(fill="both", expand=True)
        self.address, self.key = tk.StringVar(value="http://localhost:8000"), tk.StringVar()
        self.status, self.device = tk.StringVar(value="Bağlantı bekleniyor"), tk.StringVar()
        for label, variable, mask in [("Backend adresi", self.address, ""), ("Cihaz anahtarı", self.key, "*")]:
            ttk.Label(frame, text=label).pack(anchor="w")
            ttk.Entry(frame, textvariable=variable, show=mask).pack(fill="x", pady=(2, 10))
        self.button = ttk.Button(frame, text="Doğrula ve Bağlan", command=self.connect)
        self.button.pack(anchor="w")
        ttk.Button(frame, text="Bağlantıyı Durdur", command=self.stop.set).pack(anchor="w", pady=5)
        ttk.Label(frame, textvariable=self.device, wraplength=510).pack(anchor="w", pady=5)
        ttk.Label(frame, textvariable=self.status, wraplength=510).pack(anchor="w")
        try:
            client = self.settings.load()
            if client:
                self.address.set(client.base)
                self.key.set(client.key)
                root.after(0, self.connect)
        except PlayerError as exc:
            self.status.set(str(exc))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def connect(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            client = Client(self.address.get(), self.key.get())
        except PlayerError as exc:
            messagebox.showerror("Kurulum", str(exc))
            return
        self.stop = threading.Event()
        self.button.configure(state="disabled")
        self.status.set("Config doğrulanıyor…")
        self.worker = threading.Thread(target=run_session, args=(client, self.stop, lambda kind, value: self.events.put((kind, value)), self.settings.save), daemon=True)
        self.worker.start()

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == "config":
                self.device.set(f"{value['name']} | Cihaz: {value['device_id']} | Ses: %{value['volume']}")
            elif kind == "online":
                self.status.set(f"Bağlı — Son heartbeat (UTC): {value}")
            elif kind == "error":
                self.status.set(value)
            elif kind == "stopped":
                self.button.configure(state="normal")
                if self.stop.is_set():
                    self.status.set("Bağlantı durduruldu.")
        self.root.after(100, self.poll)

    def close(self):
        self.stop.set()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
