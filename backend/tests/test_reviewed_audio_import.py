import hashlib
import io
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reviewed_audio_import as importer
import legacy_music_mirror


def setup_case(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir(); target.mkdir()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000)
        audio.writeframes(b"\0\0" * 800)
    data = buf.getvalue()
    (source / "original.wav").write_bytes(data)
    entry = {"approved": True, "customer_id": "test_customer", "storage_path": "xras/audio/test_customer/original.wav",
             "source_filename": "original.wav", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    return source, target, entry, data


def test_reviewed_original_reconciles_legacy_key_and_resumes(tmp_path, monkeypatch):
    source, target, entry, data = setup_case(tmp_path)
    assert importer.stage_reviewed([entry], source, target)["copied"] == 1
    assert importer.stage_reviewed([entry], source, target)["verified_existing"] == 1
    monkeypatch.setenv("XRAS_LEGACY_MUSIC_MANIFEST", str(target / "manifest.json"))
    stream, _ = legacy_music_mirror.open_verified(entry["storage_path"], {"wav": "audio/wav"})
    assert b"".join(stream) == data


@pytest.mark.parametrize("change", [{"approved": False}, {"sha256": "0" * 64}, {"customer_id": "other"}, {"source_filename": "../original.wav"}])
def test_unreviewed_or_mismatched_mapping_never_publishes(tmp_path, change):
    source, target, entry, _ = setup_case(tmp_path)
    with pytest.raises(ValueError):
        importer.stage_reviewed([{**entry, **change}], source, target)
    assert list(target.iterdir()) == []


def test_duplicate_mapping_is_rejected(tmp_path):
    source, target, entry, _ = setup_case(tmp_path)
    with pytest.raises(ValueError):
        importer.stage_reviewed([entry, entry], source, target)
    assert list(target.iterdir()) == []


def test_gc_can_remove_only_explicit_legacy_mapping(tmp_path, monkeypatch):
    import json
    source, target, entry, _ = setup_case(tmp_path)
    importer.stage_reviewed([entry], source, target)
    manifest = target / "manifest.json"
    monkeypatch.setenv("XRAS_LEGACY_MUSIC_MANIFEST", str(manifest))
    name = json.loads(manifest.read_text())["objects"][entry["storage_path"]]["file"]
    with pytest.raises(ValueError):
        legacy_music_mirror.delete_local("xras/audio/other/unknown.wav")
    assert (target / name).is_file()
    legacy_music_mirror.delete_local(entry["storage_path"])
    assert not (target / name).exists()
    assert json.loads(manifest.read_text())["objects"][entry["storage_path"]]["deleted"] is True
    legacy_music_mirror.delete_local(entry["storage_path"])
    with pytest.raises(ValueError):
        importer.stage_reviewed([entry], source, target)
