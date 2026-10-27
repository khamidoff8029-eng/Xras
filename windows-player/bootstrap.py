"""Frozen entry point. Diagnostic modes never connect to production by themselves."""
import argparse
import json
from pathlib import Path
import sys


def initialize_compiled_runtime(compiled=None):
    """Normalize standalone Nuitka startup for our existing frozen helpers."""
    if compiled is None:
        compiled = globals().get("__compiled__")
    if compiled is not None:
        if Path(sys.executable).name.lower() != "xrasplayer.exe":
            raise RuntimeError("Standalone Player executable identity required")
        sys.frozen = True


class PlayerArgumentParser(argparse.ArgumentParser):
    """Windowed Python/PyInstaller can have no stdout or stderr streams."""
    def error(self, message):
        # Python 3.8 otherwise opens one dialog for usage and a second for the
        # actual error. Keep the diagnostic atomic on every bundled runtime.
        self._print_message(self.format_usage() + f"{self.prog}: error: {message}\n", sys.stderr)
        self.exit(2)

    def _print_message(self, message, file=None):
        if not message:
            return
        stream = file if file is not None else (sys.stderr or sys.stdout)
        # All shipped frozen Player builds are windowed. Python 3.8 can expose
        # unusable/dummy streams there as well as None, so use a dialog for both.
        if stream is not None and not getattr(sys, "frozen", False):
            stream.write(message)
            return
        try:
            from tkinter import messagebox
            messagebox.showinfo("XRAS Player - Komut satırı", message)
        except Exception:
            # An unavailable desktop must not replace argparse's exit status
            # with a second exception. Never log command-line values to disk.
            pass


def main(argv=None):
    if (sys.argv[1:] if argv is None else argv) == ['--mci-worker']:
        from mci_worker import main as worker_main
        return worker_main()
    initialize_compiled_runtime()
    parser = PlayerArgumentParser(prog="XRASPlayer.exe")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--self-test", type=Path, metavar="OUTPUT_JSON",
                        help="Çevrimdışı test; çıktı dosyasının üst dizini xras-package8- ile başlamalıdır.")
    parser.add_argument("--verify-update", type=Path)
    args = parser.parse_args(argv)
    if args.self_test:
        from frozen_smoke import run
        return run(args.self_test)
    if args.verify_update:
        from player import Settings
        from updates import select_release, verify_installer
        from errors import PlayerError
        try:
            client = Settings().load()
            if client is None or not client.base.startswith("https://"):
                raise PlayerError("HTTPS eşleştirmesi gerekli.")
            client.config()  # Revalidate key/customer/branch before trusting catalog.
            release = select_release(client.request("/player/releases"))
            if release is None: raise PlayerError("Bu hedef için yeni sürüm yok.")
            verify_installer(args.verify_update, release)
            message = "Hash, Windows imzası ve yayıncı kimliği doğrulandı. Otomatik çalıştırılmadı."
        except (PlayerError, OSError):
            message = "Güncelleme doğrulanamadı. Kurulum çalıştırılmadı."
        from tkinter import messagebox
        messagebox.showinfo("XRAS güncelleme doğrulaması", message)
        return 0 if message.startswith("Hash,") else 1
    from player import main as player_main
    player_main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
