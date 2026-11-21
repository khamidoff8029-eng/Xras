from contextlib import contextmanager
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import music_migration as migration

KEY = "xras/audio/customer_a/0123456789abcdef.wav"
INVENTORY = [{"customer_id": "customer_a", "storage_path": KEY, "size": 5}]


def source(calls, payload=b"sound"):
    @contextmanager
    def fetch(key):
        calls.append(key)
        yield [payload[:2], payload[2:]]
    return fetch


def test_copy_verify_and_resume_without_network(tmp_path):
    calls = []
    assert migration.copy_inventory(INVENTORY, tmp_path, source(calls))["copied"] == 1
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert migration.digest_file(tmp_path / manifest["objects"][KEY]["file"]) == (5, manifest["objects"][KEY]["sha256"])
    assert migration.copy_inventory(INVENTORY, tmp_path, source(calls))["verified_existing"] == 1
    assert calls == [KEY]


def test_corrupt_copy_stops_without_redownload(tmp_path):
    calls = []
    migration.copy_inventory(INVENTORY, tmp_path, source(calls))
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    (tmp_path / manifest["objects"][KEY]["file"]).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="verification"):
        migration.copy_inventory(INVENTORY, tmp_path, source(calls))
    assert calls == [KEY]


def test_short_transfer_is_not_published(tmp_path):
    with pytest.raises(ValueError, match="size"):
        migration.copy_inventory(INVENTORY, tmp_path, source([], b"bad"))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("entry", [
    {"customer_id": "other", "storage_path": KEY, "size": 5},
    {"customer_id": "customer_a", "storage_path": "xras/audio/customer_a/../bad.wav", "size": 5},
    {"customer_id": "customer_a", "storage_path": KEY, "size": -1},
])
def test_invalid_inventory_never_fetches(tmp_path, entry):
    calls = []
    with pytest.raises(ValueError):
        migration.copy_inventory([entry], tmp_path, source(calls))
    assert not calls


def test_resume_after_publish_before_manifest(tmp_path):
    name = migration.hashlib.sha256(KEY.encode()).hexdigest() + ".wav"
    (tmp_path / name).write_bytes(b"sound")
    assert migration.copy_inventory(INVENTORY, tmp_path, source([]))["copied"] == 1


def test_untracked_conflict_is_not_overwritten(tmp_path):
    name = migration.hashlib.sha256(KEY.encode()).hexdigest() + ".wav"
    path = tmp_path / name
    path.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="conflicts"):
        migration.copy_inventory(INVENTORY, tmp_path, source([]))
    assert path.read_bytes() == b"wrong"
