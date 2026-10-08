"""Current-user DPAPI journal: IDs/phases only, never text, passwords or tokens."""
import json
import os
from pathlib import Path
import threading

from errors import PlayerError


class DeliveryJournal:
    def __init__(self, path, protector=None):
        if protector is None:
            from player import protect
            protector = protect
        self.path, self.protector = Path(path), protector
        self.lock = threading.RLock()
        self.entries = {}
        if self.path.exists():
            try:
                self.entries = json.loads(self.protector(self.path.read_bytes(), decrypt=True).decode("utf-8"))
                if not isinstance(self.entries, dict): raise ValueError()
            except Exception:
                raise PlayerError("Kalıcı yayın durumu okunamadı; yayın güvenli olarak engellendi.") from None

    def write(self, key, record=None):
        with self.lock:
            updated = dict(self.entries)
            if record is None: updated.pop(key, None)
            else: updated[key] = dict(record)
            data = self.protector(json.dumps(updated).encode("utf-8"))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            try:
                with temporary.open("wb") as output:
                    output.write(data); output.flush(); os.fsync(output.fileno())
                temporary.replace(self.path)
                self.entries = updated
            finally:
                temporary.unlink(missing_ok=True)

    def snapshot(self):
        with self.lock: return {k: dict(v) for k, v in self.entries.items()}
