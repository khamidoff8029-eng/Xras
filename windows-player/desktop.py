"""Windows desktop integration. No device credentials enter this module."""
import ctypes
from ctypes import wintypes as wt
from pathlib import Path
import subprocess
import sys

from errors import PlayerError
from release import TEST_BUILD, PILOT_BUILD


def startup_command(executable=None, script=None):
    if getattr(sys, "frozen", False) and script is None:
        executable = Path(executable or sys.executable).resolve()
        if not executable.is_file():
            raise PlayerError("Kurulu Player bulunamadı.")
        return subprocess.list2cmdline([str(executable), "--background"])
    executable = Path(executable or sys.executable).resolve().with_name("pythonw.exe")
    if not executable.is_file():
        raise PlayerError("Otomatik başlangıç için pythonw.exe bulunamadı.")
    script = Path(script or Path(__file__).with_name("player.py")).resolve()
    return subprocess.list2cmdline([str(executable), str(script)])


class AutoStart:
    KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    NAME = "XRASWindowsPlayer.Pilot014.Test" if PILOT_BUILD else "XRASWindowsPlayer.Package8.Test" if TEST_BUILD else "XRASWindowsPlayer"

    def __init__(self, registry=None):
        if registry is None:
            import winreg
            registry = winreg
        self.registry = registry

    def enabled(self):
        r = self.registry
        try:
            with r.OpenKey(r.HKEY_CURRENT_USER, self.KEY) as key:
                value, kind = r.QueryValueEx(key, self.NAME)
            return kind == r.REG_SZ and value == startup_command()
        except FileNotFoundError:
            return False

    def set_enabled(self, enabled):
        r = self.registry
        with r.CreateKey(r.HKEY_CURRENT_USER, self.KEY) as key:
            if enabled:
                r.SetValueEx(key, self.NAME, 0, r.REG_SZ, startup_command())
            else:
                try:
                    r.DeleteValue(key, self.NAME)
                except FileNotFoundError:
                    pass


class SingleInstance:
    """Session-local mutex; a second launch requests the first window to open."""
    def __init__(self, kernel=None, name=None):
        name = name or (r"Local\XRASWindowsPlayer.Pilot014.Test" if PILOT_BUILD else r"Local\XRASWindowsPlayer.Package8.Test" if TEST_BUILD else r"Local\XRASWindowsPlayer.Stage3")
        self.kernel = kernel or ctypes.WinDLL("kernel32", use_last_error=True)
        k = self.kernel
        k.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
        k.CreateMutexW.restype = wt.HANDLE
        k.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
        k.CreateEventW.restype = wt.HANDLE
        k.CloseHandle.argtypes = [wt.HANDLE]
        k.SetEvent.argtypes = [wt.HANDLE]
        k.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        k.WaitForSingleObject.restype = wt.DWORD
        k.GetLastError.restype = wt.DWORD
        self.mutex = k.CreateMutexW(None, False, name)
        error = k.GetLastError()  # Must precede any other native call.
        self.event = None
        if not self.mutex:
            raise PlayerError("Player tek örnek kilidi oluşturulamadı.")
        self.primary = error != 183  # ERROR_ALREADY_EXISTS
        self.event = k.CreateEventW(None, False, False, name + ".Open")
        if not self.event:
            self.close()
            raise PlayerError("Player pencere bildirim kanalı oluşturulamadı.")
        if not self.primary:
            k.SetEvent(self.event)

    def open_requested(self):
        return self.kernel.WaitForSingleObject(self.event, 0) == 0

    def close(self):
        for attr in ("event", "mutex"):
            handle = getattr(self, attr, None)
            if handle:
                self.kernel.CloseHandle(handle)
                setattr(self, attr, None)


class NotifyIcon(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT),
        ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128), ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256), ("uTimeout", wt.UINT), ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wt.HICON),
    ]


class WindowsTray:
    MESSAGE = 0x8000 + 42

    def __init__(self, root, emit):
        self.emit = emit  # Queue only; never invoke Tk inside a native callback.
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.shell = ctypes.WinDLL("shell32", use_last_error=True)
        u = self.user
        pointer = ctypes.c_ssize_t
        self.proc_type = ctypes.WINFUNCTYPE(pointer, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        u.LoadIconW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
        u.LoadIconW.restype = wt.HICON
        u.CallWindowProcW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.CallWindowProcW.restype = pointer
        self.set_proc = u.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else u.SetWindowLongW
        self.set_proc.argtypes = [wt.HWND, ctypes.c_int, pointer]
        self.set_proc.restype = pointer
        u.CreatePopupMenu.restype = wt.HMENU
        u.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
        u.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, ctypes.c_void_p]
        u.TrackPopupMenu.restype = wt.UINT
        u.DestroyMenu.argtypes = [wt.HMENU]
        u.SetForegroundWindow.argtypes = [wt.HWND]
        u.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
        u.RegisterWindowMessageW.restype = wt.UINT
        self.shell.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NotifyIcon)]
        self.shell.Shell_NotifyIconW.restype = wt.BOOL
        root.update_idletasks()
        self.hwnd = u.GetAncestor(root.winfo_id(), 2)  # GA_ROOT, the Tk wrapper.
        self.restart_message = u.RegisterWindowMessageW("TaskbarCreated")
        self.icon = NotifyIcon()
        self.icon.cbSize = ctypes.sizeof(NotifyIcon)
        self.icon.hWnd, self.icon.uID = self.hwnd, 1
        self.icon.uFlags, self.icon.uCallbackMessage = 1 | 2 | 4, self.MESSAGE
        self.icon.hIcon = u.LoadIconW(None, ctypes.c_void_p(32512))
        if not self.hwnd or not self.icon.hIcon:
            raise PlayerError("Sistem tepsisi pencere veya simge kaynağı bulunamadı.")
        self.icon.szTip = "XRAS - PLAYER"
        self.callback = self.proc_type(self._window_proc)
        self.original = self.set_proc(self.hwnd, -4, ctypes.cast(self.callback, ctypes.c_void_p).value)
        if not self.original:
            raise PlayerError("Sistem tepsisi pencere bağlantısı kurulamadı.")
        self.closed = False
        if not self.ensure_visible():
            self.close()
            raise PlayerError("Sistem tepsisi simgesi oluşturulamadı.")

    def ensure_visible(self):
        if self.closed:
            return False
        # NIM_MODIFY avoids duplicate icons; NIM_ADD repairs Explorer restarts.
        return bool(self.shell.Shell_NotifyIconW(1, ctypes.byref(self.icon)) or
                    self.shell.Shell_NotifyIconW(0, ctypes.byref(self.icon)))

    def _window_proc(self, hwnd, message, wparam, lparam):
        try:
            if message == self.MESSAGE:
                if lparam == 0x203:  # WM_LBUTTONDBLCLK
                    self.emit("open")
                elif lparam == 0x205:  # WM_RBUTTONUP
                    self._menu()
                return 0
            if message == self.restart_message:
                self.emit("repair_tray")
        except Exception:
            self.emit("tray_error")  # No exception text or credentials in logs.
        return self.user.CallWindowProcW(self.original, hwnd, message, wparam, lparam)

    def _menu(self):
        menu = self.user.CreatePopupMenu()
        if not menu:
            self.emit("tray_error")
            return
        try:
            self.user.AppendMenuW(menu, 3, 0, "XRAS - PLAYER")
            self.user.AppendMenuW(menu, 0x800, 0, None)
            self.user.AppendMenuW(menu, 0, 1, "Player'ı Göster")
            self.user.AppendMenuW(menu, 0, 3, "Acil Anons")
            self.user.AppendMenuW(menu, 0x800, 0, None)
            self.user.AppendMenuW(menu, 0, 2, "Çıkış")
            position = wt.POINT()
            self.user.GetCursorPos(ctypes.byref(position))
            self.user.SetForegroundWindow(self.hwnd)
            selection = self.user.TrackPopupMenu(menu, 0x100 | 0x2, position.x, position.y, 0, self.hwnd, None)
            self.user.PostMessageW(self.hwnd, 0, 0, 0)
            if selection in (1, 2, 3):
                self.emit({1: "open", 2: "exit", 3: "announcement"}[selection])
        finally:
            self.user.DestroyMenu(menu)

    def close(self):
        if not self.closed:
            self.closed = True
            self.shell.Shell_NotifyIconW(2, ctypes.byref(self.icon))
            self.set_proc(self.hwnd, -4, self.original)
