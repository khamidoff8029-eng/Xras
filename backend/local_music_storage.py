"""Private local storage for newly uploaded music; old object keys stay remote."""
import os
import re
import tempfile
from pathlib import Path

PREFIX = "xras/audio/__local_music_v1__/"
KEY = re.compile(r"xras/audio/__local_music_v1__/([A-Za-z0-9_-]+)/([a-f0-9]{32})\.(mp3|wav|m4a|ogg|aac)\Z")


def is_local(key):
    return isinstance(key, str) and KEY.fullmatch(key) is not None


def location(key):
    match = KEY.fullmatch(key)
    root = os.environ.get("XRAS_LOCAL_MUSIC_DIR", "")
    if not match or not root or not Path(root).is_absolute():
        raise ValueError("Invalid local music key or storage directory")
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Local music directory must be an existing private directory")
    customer = root / match.group(1)
    if customer.is_symlink():
        raise ValueError("Symbolic links are not permitted")
    return customer, customer / (match.group(2) + "." + match.group(3)), match.group(3)


def put(key, source, size):
    folder, target, _ = location(key)
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or target.is_symlink() or target.exists():
        raise ValueError("Unsafe or existing music object")
    source.seek(0)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".upload-", delete=False) as tmp:
            name = tmp.name
            total = 0
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > size:
                    raise ValueError("Music size changed during upload")
                tmp.write(chunk)
            if total != size:
                raise ValueError("Music size changed during upload")
            tmp.flush()
            os.fsync(tmp.fileno())
        # A hard link provides atomic publish without replacing an existing object.
        os.link(name, target)
        return {"path": key, "size": total}
    finally:
        if name:
            os.unlink(name)


def get(key, mime):
    folder, target, ext = location(key)
    if folder.is_symlink() or target.is_symlink():
        raise ValueError("Symbolic links are not permitted")
    stream = FileStream(target.open("rb"))
    return stream, mime[ext]


class FileStream:
    def __init__(self, file):
        self.file = file

    def __iter__(self):
        try:
            while True:
                chunk = self.file.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            self.close()

    def close(self):
        self.file.close()


def delete(key):
    folder, target, _ = location(key)
    if folder.is_symlink() or target.is_symlink():
        raise ValueError("Symbolic links are not permitted")
    try:
        target.unlink()
    except FileNotFoundError:
        pass
