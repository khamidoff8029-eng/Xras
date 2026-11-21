"""Optional verified local reads of staged legacy keys, with remote fallback."""
import hashlib
import json
import os
from pathlib import Path
import re
import threading

from local_music_storage import FileStream
from music_migration import atomic_json

_manifest_lock = threading.RLock()


def open_verified(key, mime):
    configured = os.environ.get("XRAS_LEGACY_MUSIC_MANIFEST")
    if not configured:
        return None
    manifest = Path(configured)
    file = None
    try:
        if not manifest.is_absolute() or manifest.is_symlink() or not manifest.is_file() or manifest.parent.is_symlink():
            return None
        data = json.loads(manifest.read_text(encoding="utf-8"))
        record = data["objects"].get(key)
        if data.get("schema") != 1 or not isinstance(record, dict) or record.get("deleted") is True:
            return None
        extension = key.rsplit(".", 1)[-1]
        name = hashlib.sha256(key.encode("utf-8")).hexdigest() + "." + extension
        expected_hash = record.get("sha256")
        size = record.get("size")
        if (extension not in mime or record.get("file") != name or type(size) is not int
                or not 0 < size <= 500 * 1024 * 1024
                or not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)):
            return None
        target = manifest.parent / name
        if target.is_symlink() or not target.is_file():
            return None
        file = target.open("rb")
        digest = hashlib.sha256()
        actual_size = 0
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            actual_size += len(chunk)
            if actual_size > size:
                return None
            digest.update(chunk)
        if actual_size != size or digest.hexdigest() != expected_hash:
            return None
        file.seek(0)
        result = FileStream(file), mime[extension]
        file = None
        return result
    except (OSError, ValueError, TypeError, KeyError):
        return None
    finally:
        if file is not None:
            file.close()


def delete_local(key):
    """Delete only a mapped legacy object after the existing GC reference checks."""
    configured = os.environ.get("XRAS_LEGACY_MUSIC_MANIFEST", "")
    manifest = Path(configured)
    with _manifest_lock:
        if not configured or not manifest.is_absolute() or manifest.is_symlink() or not manifest.is_file() or manifest.parent.is_symlink():
            raise ValueError("Verified legacy manifest is unavailable")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data.get("schema") != 1 or not isinstance(data.get("objects"), dict):
            raise ValueError("Invalid legacy manifest")
        record = data["objects"].get(key)
        if not isinstance(record, dict):
            raise ValueError("Legacy object is not explicitly mapped")
        extension = key.rsplit(".", 1)[-1]
        name = hashlib.sha256(key.encode("utf-8")).hexdigest() + "." + extension
        if extension not in {"mp3", "wav", "m4a", "ogg", "aac"} or record.get("file") != name:
            raise ValueError("Invalid legacy object mapping")
        if record.get("deleted") is True:
            return
        target = manifest.parent / name
        if target.is_symlink():
            raise ValueError("Symbolic links are not permitted")
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        record["deleted"] = True
        atomic_json(manifest, data)
