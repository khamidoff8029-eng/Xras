"""Local audit test helpers; no production database or storage is contacted."""
import asyncio
import importlib.util
from io import BytesIO
import os
from pathlib import Path
import wave

import mongomock
from unittest.mock import patch


with patch.dict(os.environ, {"MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "audit_test"}):
    spec = importlib.util.spec_from_file_location("audit_server", Path(__file__).resolve().parents[1] / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)


def wav_bytes():
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 800)
    return output.getvalue()


class Cursor:
    def __init__(self, cursor):
        self.cursor = cursor

    async def to_list(self, length):
        return list(self.cursor) if length is None else list(self.cursor)[:length]


class Collection:
    def __init__(self, collection):
        self.raw = collection

    def find(self, *args, **kwargs):
        return Cursor(self.raw.find(*args, **kwargs))

    def aggregate(self, *args, **kwargs):
        return Cursor(self.raw.aggregate(*args, **kwargs))

    def __getattr__(self, name):
        async def call(*args, **kwargs):
            await asyncio.sleep(0)
            return getattr(self.raw, name)(*args, **kwargs)
        return call


class Database:
    def __init__(self):
        self.raw = mongomock.MongoClient(tz_aware=True).audit

    def __getitem__(self, name):
        return Collection(self.raw[name])

    def __getattr__(self, name):
        return self[name]
