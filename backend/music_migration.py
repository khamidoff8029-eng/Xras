"""Copy an explicit legacy music inventory without reading or changing MongoDB.

The result is a staged archive, not an automatic database or playback cutover.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

import requests

LEGACY_KEY = re.compile(r"xras/audio/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+\.(?:mp3|wav|m4a|ogg|aac))\Z")
MAX_SIZE = 500 * 1024 * 1024


def digest_file(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def atomic_json(path, value):
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            name = file.name
            json.dump(value, file, indent=2, sort_keys=True)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
        name = None
    finally:
        if name:
            os.unlink(name)


def copy_inventory(inventory, destination, fetch):
    """Copy records using fetch(key), which returns a context-managed chunk stream."""
    root = Path(destination)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise ValueError("Destination must be an existing private absolute directory")
    if not isinstance(inventory, list):
        raise ValueError("Inventory must be a list")
    records = {}
    for entry in inventory:
        if not isinstance(entry, dict):
            raise ValueError("Invalid inventory entry")
        key, customer, size = entry.get("storage_path"), entry.get("customer_id"), entry.get("size")
        match = LEGACY_KEY.fullmatch(key) if isinstance(key, str) else None
        if not match or customer != match.group(1) or type(size) is not int or not 0 < size <= MAX_SIZE:
            raise ValueError("Invalid legacy music inventory entry")
        if key in records and records[key] != size:
            raise ValueError("Conflicting duplicate inventory entry")
        records[key] = size

    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Manifest must not be a symbolic link")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"schema": 1, "objects": {}}
    if manifest.get("schema") != 1 or not isinstance(manifest.get("objects"), dict):
        raise ValueError("Invalid migration manifest")
    copied = skipped = 0
    for key, size in records.items():
        name = hashlib.sha256(key.encode("utf-8")).hexdigest() + "." + key.rsplit(".", 1)[1]
        target = root / name
        if target.is_symlink():
            raise ValueError("Destination object must not be a symbolic link")
        previous = manifest["objects"].get(key)
        if previous:
            if previous.get("file") != name or previous.get("size") != size or not target.is_file() or digest_file(target) != (size, previous.get("sha256")):
                raise ValueError("Previously copied object failed verification")
            skipped += 1
            continue
        temp = None
        try:
            source_hash = hashlib.sha256()
            written = 0
            with tempfile.NamedTemporaryFile(dir=root, prefix=".migration-", delete=False) as out:
                temp = out.name
                with fetch(key) as stream:
                    for chunk in stream:
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > size:
                            raise ValueError("Source object exceeds inventory size")
                        source_hash.update(chunk)
                        out.write(chunk)
                if written != size:
                    raise ValueError("Source object size differs from inventory")
                out.flush()
                os.fsync(out.fileno())
            sha = source_hash.hexdigest()
            if digest_file(Path(temp)) != (size, sha):
                raise ValueError("Copied object failed SHA-256 verification")
            if target.exists():
                if digest_file(target) != (size, sha):
                    raise ValueError("Existing untracked object conflicts")
            else:
                os.link(temp, target)
            manifest["objects"][key] = {"file": name, "size": size, "sha256": sha}
            atomic_json(manifest_path, manifest)
            copied += 1
        finally:
            if temp:
                os.unlink(temp)
    return {"copied": copied, "verified_existing": skipped, "total": len(records)}


class EmergentSource:
    def __init__(self, origin, credential):
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment or not credential:
            raise ValueError("An HTTPS object storage origin and credential are required")
        self.base = origin.rstrip("/") + "/objstore/api/v1/storage"
        self.credential = credential
        self.key = None

    def fetch(self, key):
        if not self.key:
            with requests.post(self.base + "/init", json={"emergent_key": self.credential}, timeout=(5, 10), allow_redirects=False) as response:
                if 300 <= response.status_code < 400:
                    raise ValueError("Storage redirect refused")
                response.raise_for_status()
                self.key = response.json()["storage_key"]
        return ObjectResponse(self.base + "/objects/" + key, self.key)


class ObjectResponse:
    def __init__(self, url, key):
        self.response = requests.get(url, headers={"X-Storage-Key": key}, timeout=(5, 60), allow_redirects=False, stream=True)

    def __enter__(self):
        try:
            if 300 <= self.response.status_code < 400:
                raise ValueError("Storage redirect refused")
            self.response.raise_for_status()
            return self.response.iter_content(chunk_size=64 * 1024)
        except BaseException:
            self.response.close()
            raise

    def __exit__(self, *_):
        self.response.close()


def main():
    parser = argparse.ArgumentParser(description="Stage verified legacy music copies; never changes MongoDB")
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
    source = EmergentSource(os.environ.get("INTEGRATION_PROXY_URL", "https://integrations.emergentagent.com"), os.environ.get("EMERGENT_LLM_KEY", ""))
    print(json.dumps(copy_inventory(inventory, args.destination, source.fetch)))


if __name__ == "__main__":
    main()
