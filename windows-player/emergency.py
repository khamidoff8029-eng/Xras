"""Staff-authorized, device-only speech; charge only on completion ACK."""
from pathlib import Path
import tempfile
import time
import uuid
from contextlib import ExitStack
from errors import PlayerError
from playback import WindowsAudio
from speech import synthesize


def run_emergency(client, stop, text, email, password, engine_factory=WindowsAudio, synthesizer=synthesize):
    engine, record, key = None, None, None
    resources, path = ExitStack(), None
    stage = "device"
    try:
        if client.journal is None:
            raise PlayerError("Kalıcı yayın durumu hazır değil; yeniden bağlanın.")
        quota = client.emergency_status()
        if not quota.get("enabled") or quota.get("remaining", 0) <= 0:
            stop.last_error = "quota"
            raise PlayerError("Acil anons kapalı veya aylık hak bitti.")
        stage = "staff"
        bearer = client.login_staff(email, password)
        stage = "tts"
        password = None
        directory = resources.enter_context(tempfile.TemporaryDirectory(prefix="xras-emergency-"))
        path = synthesizer(text, Path(directory) / "voice.wav", quota["locale"], stop)
        if stop.is_set(): raise PlayerError("Acil anons durduruldu.")
        rid = uuid.uuid4().hex
        key = "emergency:" + rid
        record = {"kind": "emergency", "request_id": rid, "phase": "prepared"}
        client.live_deliveries.add(key)
        client.journal.write(key, record)
        stage = "device"
        response = client.reserve_emergency(rid, text, quota["locale"], bearer)
        bearer = None
        if response.get("status") != "reserved": raise PlayerError("İstek zaten işlenmiş veya kullanılamıyor.")
        response = client.emergency_state(rid, "start")
        if response.get("can_start") is not True: raise PlayerError("Yayın başlatma yetkisi alınamadı.")
        record["phase"] = "started"
        client.journal.write(key, record)  # Durable marker before sound.
        engine = engine_factory()
        if not stop.begin_emergency(engine, path): raise PlayerError("Yayın durduruldu.")
        deadline, checked = time.monotonic() + 65, time.monotonic()
        while not stop.is_set() and engine.playing():
            if time.monotonic() >= deadline: raise PlayerError("Acil anons süre sınırına ulaştı.")
            if stop.wait(0.1): break
            if time.monotonic() - checked >= 5:
                try: client.config()
                except PlayerError as exc:
                    if exc.status in (401, 403): raise
                checked = time.monotonic()
        if stop.is_set(): raise PlayerError("Yayın durduruldu.")
        stop.end_emergency(engine); engine = None
        record["phase"] = "completed"
        client.journal.write(key, record)
        try:
            result = client.emergency_state(rid, "completed")
            if result.get("status") not in ("completed", "completed_unbilled"): raise PlayerError("Merkez onayı alınamadı.")
            client.journal.write(key)
            stop.last_error = None
            return {"ok": True, "message": "Acil anons tamamlandı; merkez onayı alındı."}
        except PlayerError:
            stop.last_error = "ack"
            return {"ok": False, "message": "Ses oynatıldı; merkez onayı bekleniyor. Aynı yayın tekrar oynatılmayacak."}
    except Exception as exc:
        if record and key:
            phase = "completed" if record["phase"] == "completed" else ("uncertain" if record["phase"] == "started" else "failed")
            record["phase"] = phase
            client.journal.write(key, record)
            try:
                client.emergency_state(record["request_id"], phase)
                client.journal.write(key)
            except PlayerError: pass
        if isinstance(exc, PlayerError) and exc.status in (401, 403) and stage != "staff": stop.set()
        if stop.last_error not in ("quota", "ack"): stop.last_error = "tts" if record is None else "playback"
        return {"ok": False, "message": str(exc) if isinstance(exc, PlayerError) else "Acil anons başarısız. Hak tamamlanma onayı olmadan kullanılmaz."}
    finally:
        try:
            if engine: stop.end_emergency(engine)
        finally:
            try:
                resources.close()  # MCI must release its file before Windows cleanup.
            finally:
                if path:
                    with stop.audio_lock: stop.files.discard(path)
                if key: client.live_deliveries.discard(key)
                stop.emergency_pending = False
