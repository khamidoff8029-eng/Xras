import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_music_storage as storage

KEY = "xras/audio/__local_music_v1__/customer_1/" + "a" * 32 + ".mp3"


def test_atomic_roundtrip_and_no_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv("XRAS_LOCAL_MUSIC_DIR", str(tmp_path))
    assert storage.put(KEY, io.BytesIO(b"audio"), 5) == {"path": KEY, "size": 5}
    with pytest.raises(ValueError):
        storage.put(KEY, io.BytesIO(b"other"), 5)
    file, content_type = storage.get(KEY, {"mp3": "audio/mpeg"})
    assert b"".join(file) == b"audio"
    assert content_type == "audio/mpeg"
    storage.delete(KEY)
    storage.delete(KEY)
    assert not list((tmp_path / "customer_1").iterdir())


def test_failed_size_does_not_publish(tmp_path, monkeypatch):
    monkeypatch.setenv("XRAS_LOCAL_MUSIC_DIR", str(tmp_path))
    with pytest.raises(ValueError):
        storage.put(KEY, io.BytesIO(b"small"), 6)
    assert not list((tmp_path / "customer_1").iterdir())


def test_stream_chunks_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setenv("XRAS_LOCAL_MUSIC_DIR", str(tmp_path))
    payload = b"x" * (200 * 1024)
    storage.put(KEY, io.BytesIO(payload), len(payload))
    stream, _ = storage.get(KEY, {"mp3": "audio/mpeg"})
    chunks = list(stream)
    assert all(len(chunk) <= 64 * 1024 for chunk in chunks)
    assert b"".join(chunks) == payload


@pytest.mark.parametrize("key", ["xras/audio/customer/file.mp3", "xras/audio/local/" + "a" * 32 + ".mp3", storage.PREFIX + "../" + "a" * 32 + ".mp3", storage.PREFIX + "customer/" + "a" * 32 + ".exe"])
def test_only_explicit_local_keys_are_routed_locally(key):
    assert not storage.is_local(key)


def test_requires_absolute_private_storage_path(monkeypatch):
    monkeypatch.setenv("XRAS_LOCAL_MUSIC_DIR", "relative")
    with pytest.raises(ValueError):
        storage.location(KEY)


def test_rejects_customer_symlink(tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    try:
        (tmp_path / "customer_1").symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit creating test symlinks")
    monkeypatch.setenv("XRAS_LOCAL_MUSIC_DIR", str(tmp_path))
    with pytest.raises(ValueError):
        storage.put(KEY, io.BytesIO(b"audio"), 5)
