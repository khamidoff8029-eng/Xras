"""Bounded single-flight preparation. No network/MCI operation holds audio_lock."""
import hashlib
import json
from pathlib import Path
import queue
import shutil
import tempfile
import threading
import time

from errors import PlayerError


def media_key(track):
    # Names, artists and playback telemetry do not change the audio object.
    fields = {k: track.get(k) for k in ('id', 'stream_url', 'storage_path', 'size_bytes', 'file_size', 'sha256', 'content_type')}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def signature(path):
    s = path.stat()
    return (s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_ino)


class Cancel:
    def __init__(self, parent):
        self.parent, self.local = parent, threading.Event()
    def is_set(self):
        return self.parent.is_set() or self.local.is_set()


class PreparedMusic:
    def __init__(self, client, directory, stop):
        self.client, self.stop = client, stop
        self.root = Path(directory) / 'prepared'; self.root.mkdir()
        self.jobs, self.lock, self.tasks = {}, threading.RLock(), queue.PriorityQueue()
        self.serial, self.closed, self.fatal = 0, False, None
        self.wanted = set()
        self.workers = [threading.Thread(target=self.run, daemon=True) for _ in range(2)]
        for worker in self.workers: worker.start()

    def request(self, track, priority=1):
        key = media_key(track)
        with self.lock:
            job = self.jobs.get(key)
            if job and job['done'].is_set() and job['error'] and time.monotonic() >= job.get('retry_at',0): job=None
            if job and job['done'].is_set() and not job['error']:
                try:
                    if signature(job['path']) != job['signature']: job = None
                except OSError: job = None
            if job: return job
            for old_key, old in list(self.jobs.items()):
                if self.wanted and old_key not in self.wanted and old['done'].is_set():
                    shutil.rmtree(old['folder']);del self.jobs[old_key]
            if len(self.jobs)>=4 and key not in self.jobs:raise PlayerError('Hazırlık kapasitesi dolu; mevcut müzik korunuyor')
            if self.closed or self.stop.is_set(): raise PlayerError('Hazırlık durduruldu')
            self.serial += 1
            folder = Path(tempfile.mkdtemp(prefix='item-', dir=str(self.root)))
            job = {'track': dict(track), 'folder': folder, 'done': threading.Event(), 'cancel': Cancel(self.stop),
                   'path': None, 'error': None, 'signature': None}
            self.jobs[key] = job
            self.tasks.put((priority, self.serial, job))
            return job

    def run(self):
        while True:
            _, _, job = self.tasks.get()
            if job is None: return
            started = time.monotonic()
            try:
                if job['cancel'].is_set(): raise PlayerError('Hazırlık durduruldu')
                self.stop.trace('prepare_start', track_id=job['track']['id'])
                self.client._download_context.progress = lambda size, total: self.stop.preparation_progress(job['track']['id'], size, total)
                path = self.client.download_track(job['track'], job['folder'], job['cancel'])
                job['path'], job['signature'] = path, signature(path)
                self.stop.trace('prepare_ready', track_id=job['track']['id'], elapsed_ms=round((time.monotonic()-started)*1000, 2))
            except Exception as exc:
                job['error'] = exc if isinstance(exc, PlayerError) else PlayerError('Parça hazırlanamadı')
                job['retry_at'] = time.monotonic()+5
                if isinstance(exc, PlayerError) and exc.status in (401, 403): self.fatal = exc
            finally:
                self.client._download_context.progress = None
                job['done'].set(); self.stop.music_wake.set()

    def ready(self, track):
        job = self.request(track, 0)
        if not job['done'].is_set(): return False
        if job['error']: raise job['error']
        return True

    def get(self, track):
        job = self.request(track, 0)
        while not job['done'].wait(.05):
            if self.stop.is_set(): raise PlayerError('Hazırlık durduruldu')
        if job['error']: raise job['error']
        if self.stop.is_set() or self.client.offline_revoked: raise PlayerError('Yayın yetkisi kaldırılmış', 403)
        return job['path']

    def window(self, current, following, previous):
        wanted = {media_key(t) for t in (current, following, previous)}
        with self.lock:
            self.wanted = wanted
            for key, job in list(self.jobs.items()):
                if key not in wanted:
                    job['cancel'].local.set()
                    if job['done'].is_set():
                        shutil.rmtree(job['folder']); del self.jobs[key]
        self.request(following)

    def close(self):
        with self.lock:
            self.closed = True
            for job in self.jobs.values(): job['cancel'].local.set()
            for _ in self.workers:
                self.serial += 1; self.tasks.put((-1, self.serial, None))
        for worker in self.workers: worker.join(7)
        if any(worker.is_alive() for worker in self.workers):
            raise PlayerError('İndirme işçisi güvenli kapanışı tamamlayamadı')
