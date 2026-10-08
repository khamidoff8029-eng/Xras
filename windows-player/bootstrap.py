"""Frozen entry point. Diagnostic modes never connect to production by themselves."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--self-test", type=Path)
    parser.add_argument("--verify-update", type=Path)
    args = parser.parse_args()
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
