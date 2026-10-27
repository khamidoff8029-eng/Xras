"""Normal panel/scheduled announcements on an independent MCI engine.

The current Player uses prepare/start/completed ACK and a DPAPI phase journal.
Uncertain started occurrences are never automatically replayed. Legacy clients
retain the claim protocol; neither protocol guarantees physical exactly-once.
"""
import tempfile
import time
import uuid
from time import monotonic as scope_clock

from errors import PlayerError


def run_announcements(client, stop, emit, engine_factory, poll_seconds=5, audio_poll=0.2):
    engine = None
    seen = set()
    try:
        with tempfile.TemporaryDirectory(prefix="xras-announcement-") as directory:
            while not stop.is_set():
                try:
                    if getattr(stop, 'manual_paused', stop.paused):
                        stop.wait(poll_seconds)
                        continue
                    result = client.announcements()
                    for event in result["events"]:
                        if stop.is_set() or getattr(stop, 'manual_paused', stop.paused):
                            break
                        if event["event_id"] in seen:
                            continue
                        path = None
                        completed = False
                        journal_key, record = None, None
                        try:
                            while getattr(stop, "emergency_pending", False) and not stop.is_set():
                                stop.wait(0.2)
                            if stop.is_set() or getattr(stop, 'manual_paused', stop.paused):
                                break
                            # Revalidates tenant, scope, target and server deadline.
                            reliable = callable(getattr(type(client), "prepare_delivery", None)) and client.journal is not None
                            if reliable:
                                journal_key = "normal:" + event["event_id"]
                                record = {"kind": "normal", "id": event["id"], "event_id": event["event_id"],
                                    "attempt_id": uuid.uuid4().hex, "phase": "prepared"}
                                client.live_deliveries.add(journal_key)
                                client.journal.write(journal_key, record)
                                if not client.prepare_delivery(event, record["attempt_id"]).get("prepared"):
                                    client.journal.write(journal_key); record = None
                                    continue
                            # Prepare before download so download failures are reported
                            # and count toward the server's bounded pre-start retries.
                            path = client.download_announcement(event, directory, stop)
                            if stop.is_set() or getattr(stop, 'manual_paused', stop.paused):
                                break
                            if reliable:
                                if not client.delivery_state(event, record["attempt_id"], "start").get("can_start"):
                                    raise PlayerError("Anons başlatma onayı alınamadı.")
                                record["phase"] = "started"
                                client.journal.write(journal_key, record)
                            elif not client.claim_announcement(event):
                                seen.add(event["event_id"]); continue
                            seen.add(event["event_id"])
                            engine = engine_factory()
                            if not stop.begin_announcement(engine, path):
                                break
                            emit("music", "Anons: " + str(event.get("name") or "Anons"))
                            checked = time.monotonic()
                            deadline = checked + 600
                            authorized_until = scope_clock() + 300
                            while not stop.is_set() and engine.playing():
                                if time.monotonic() >= deadline:
                                    raise PlayerError("Anons güvenli süre sınırına ulaştı.")
                                if scope_clock() >= authorized_until:
                                    raise PlayerError("Anons yetkisi ağ kesintisinde yenilenemedi.")
                                if stop.wait(audio_poll):
                                    break
                                if time.monotonic() - checked >= poll_seconds:
                                    try:
                                        fresh=client.config()  # Cached music authority does not extend a broadcast lease.
                                        if fresh.get('offline_cache'):raise PlayerError('Anons yetkisi çevrimdışı yenilenemez')
                                        authorized_until = scope_clock() + 300
                                    except PlayerError as exc:
                                        if exc.status in (401, 403):
                                            raise
                                        emit("music", "Ağ kesildi; indirilen anons tamamlanıyor.")
                                    checked = time.monotonic()
                            completed = not stop.is_set()
                            if completed and record:
                                record["phase"] = "completed"
                                client.journal.write(journal_key, record)
                                try:
                                    client.delivery_state(event, record["attempt_id"], "completed")
                                    client.journal.write(journal_key)
                                except PlayerError:
                                    stop.last_error = "ack"
                        except PlayerError as exc:
                            if exc.status in (401, 403):
                                raise
                            stop.last_error = "playback" if record and record["phase"] == "started" else "download"
                            emit("music", "Anons erişilemiyor veya süresi doldu; müzik devam ediyor.")
                        finally:
                            try:
                                if engine:
                                    stop.end_announcement(engine)
                            finally:
                                engine = None
                                if record and not completed:
                                    phase = "uncertain" if record["phase"] == "started" else "failed"
                                    record["phase"] = phase
                                    client.journal.write(journal_key, record)
                                    try:
                                        client.delivery_state(event, record["attempt_id"], phase)
                                        client.journal.write(journal_key)
                                    except PlayerError: pass
                                if journal_key: client.live_deliveries.discard(journal_key)
                                if path:
                                    path.unlink(missing_ok=True)
                                    with stop.audio_lock:
                                        stop.files.discard(path)
                                if completed:
                                    emit("music", "Anons tamamlandı; müzik normal sesinde devam ediyor.")
                    # A bounded local optimization; durable dedup is on MongoDB.
                    if len(seen) > 1024:
                        seen.clear()
                except PlayerError as exc:
                    if exc.status in (401, 403):
                        emit("music", str(exc))
                        stop.set()
                        return
                    emit("music", "Anons bağlantısı kesildi; yeniden denenecek.")
                except Exception:
                    emit("music", "Anons işlemi başarısız; müzik devam ediyor.")
                stop.wait(poll_seconds)
    except Exception:
        emit("music", "Anons servisi durdu; bağlantıyı yeniden başlatın.")
        stop.set()
    finally:
        if engine:
            stop.end_announcement(engine)
