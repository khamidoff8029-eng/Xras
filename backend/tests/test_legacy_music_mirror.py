import json
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import legacy_music_mirror
import music_migration

KEY = "xras/audio/customer_a/test.wav"
MIME = {"wav": "audio/wav"}


def test_mirror_serves_verified_copy_without_changing_key(tmp_path, monkeypatch):
    @contextmanager
    def source(_):
        yield [b"synthetic audio"]
    music_migration.copy_inventory([{"customer_id": "customer_a", "storage_path": KEY, "size": 15}], tmp_path, source)
    monkeypatch.setenv("XRAS_LEGACY_MUSIC_MANIFEST", str(tmp_path / "manifest.json"))
    stream, content_type = legacy_music_mirror.open_verified(KEY, MIME)
    assert b"".join(stream) == b"synthetic audio"
    assert content_type == "audio/wav"
    assert legacy_music_mirror.open_verified("xras/audio/other/test.wav", MIME) is None


def test_corruption_or_bad_manifest_requires_remote_fallback(tmp_path, monkeypatch):
    @contextmanager
    def source(_):
        yield [b"audio"]
    music_migration.copy_inventory([{"customer_id": "customer_a", "storage_path": KEY, "size": 5}], tmp_path, source)
    manifest = tmp_path / "manifest.json"
    monkeypatch.setenv("XRAS_LEGACY_MUSIC_MANIFEST", str(manifest))
    record = json.loads(manifest.read_text())["objects"][KEY]
    (tmp_path / record["file"]).write_bytes(b"wrong")
    assert legacy_music_mirror.open_verified(KEY, MIME) is None
    manifest.write_text("invalid json")
    assert legacy_music_mirror.open_verified(KEY, MIME) is None
