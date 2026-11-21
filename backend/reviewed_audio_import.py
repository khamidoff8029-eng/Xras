"""Stage locally supplied originals under explicitly reviewed legacy keys.

This tool never contacts MongoDB or an object provider and does not alter records.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re

from music_migration import LEGACY_KEY, MAX_SIZE, copy_inventory, digest_file
from audio_file_validation import inspect_file


def stage_reviewed(mapping, source_dir, destination):
    source = Path(source_dir)
    if not source.is_absolute() or source.is_symlink() or not source.is_dir():
        raise ValueError("Source must be an existing private absolute directory")
    if not isinstance(mapping, list) or not mapping:
        raise ValueError("Reviewed mappings must be a non-empty list")
    inventory = []
    sources = {}
    for entry in mapping:
        if not isinstance(entry, dict) or entry.get("approved") is not True:
            raise ValueError("Each mapping requires explicit approval")
        key = entry.get("storage_path")
        customer = entry.get("customer_id")
        size = entry.get("size")
        name = entry.get("source_filename")
        expected = entry.get("sha256")
        match = LEGACY_KEY.fullmatch(key) if isinstance(key, str) else None
        if (not match or match.group(1) != customer or key in sources
                or type(size) is not int or not 0 < size <= MAX_SIZE
                or not isinstance(name, str) or not name or name in (".", "..")
                or "/" in name or "\\" in name or ":" in name
                or not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)):
            raise ValueError("Invalid or duplicate reviewed mapping")
        file = source / name
        if file.is_symlink() or not file.is_file() or file.stat().st_size != size:
            raise ValueError("Source file is missing or has unexpected size")
        extension = key.rsplit(".", 1)[1]
        if file.suffix.lower() != "." + extension or digest_file(file) != (size, expected):
            raise ValueError("Source file failed reviewed format or SHA-256 verification")
        with file.open("rb") as stream:
            inspect_file(stream, name, extension, size)
        sources[key] = (file, size, expected)
        inventory.append({"customer_id": customer, "storage_path": key, "size": size})

    @contextmanager
    def fetch(key):
        file, size, expected = sources[key]
        if file.is_symlink():
            raise ValueError("Source file must not be a symbolic link")
        with file.open("rb") as stream:
            def chunks():
                digest = hashlib.sha256()
                length = 0
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    length += len(chunk)
                    digest.update(chunk)
                    yield chunk
                if length != size or digest.hexdigest() != expected:
                    raise ValueError("Source file failed reviewed SHA-256 verification")
            yield chunks()

    # Existing staged objects are verified against the reviewed hash too.
    manifest_path = Path(destination) / "manifest.json"
    if manifest_path.exists():
        if manifest_path.is_symlink():
            raise ValueError("Manifest must not be a symbolic link")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key, (_, size, expected) in sources.items():
            record = manifest.get("objects", {}).get(key)
            if record and (record.get("deleted") is True or record.get("sha256") != expected or record.get("size") != size):
                raise ValueError("Existing staged object differs from reviewed mapping")
    return copy_inventory(inventory, destination, fetch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--reviewed", action="store_true", help="Confirm all mappings were reviewed by an operator")
    args = parser.parse_args()
    if not args.reviewed:
        parser.error("Explicit review confirmation is required")
    mapping = json.loads(args.mapping.read_text(encoding="utf-8"))
    print(json.dumps(stage_reviewed(mapping, args.source_dir, args.destination)))


if __name__ == "__main__":
    main()
