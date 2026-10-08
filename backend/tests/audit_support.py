"""Local audit test helpers; no production database or storage is contacted."""
import asyncio
import importlib.util
from io import BytesIO
import os
from pathlib import Path
import wave
import copy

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

    def sort(self, *args):
        self.cursor = self.cursor.sort(*args)
        return self

    def skip(self, value):
        self.cursor = self.cursor.skip(value)
        return self

    def limit(self, value):
        self.cursor = self.cursor.limit(value)
        return self

    async def to_list(self, length):
        return list(self.cursor) if length is None else list(self.cursor)[:length]


class Collection:
    def __init__(self, collection, database):
        self.raw = collection
        self.database = database

    def find(self, *args, **kwargs):
        self.database.operations.append((self.raw.name, "find", kwargs.pop("session", None)))
        return Cursor(self.raw.find(*args, **kwargs))

    def aggregate(self, *args, **kwargs):
        self.database.operations.append((self.raw.name, "aggregate", kwargs.pop("session", None)))
        return Cursor(self.raw.aggregate(*args, **kwargs))

    def list_indexes(self):
        return Cursor(self.raw.list_indexes())

    def __getattr__(self, name):
        async def call(*args, **kwargs):
            await asyncio.sleep(0)
            self.database.operations.append((self.raw.name, name, kwargs.pop("session", None)))
            if self.database.fail_operation == (self.raw.name, name):
                raise RuntimeError("Injected database failure")
            return getattr(self.raw, name)(*args, **kwargs)
        return call


class Database:
    def __init__(self, transactions=True):
        self.raw = mongomock.MongoClient(tz_aware=True).audit
        self.operations = []
        self.fail_operation = None
        self.client = Client(self, transactions)

    def __getitem__(self, name):
        return Collection(self.raw[name], self)

    def __getattr__(self, name):
        return self[name]


class Client:
    def __init__(self, database, transactions):
        self.database = database
        self.transactions = transactions
        self.admin = self
        self.lock = asyncio.Lock()

    async def command(self, command):
        return {"setName": "test", "logicalSessionTimeoutMinutes": 30, "maxWireVersion": 17} if self.transactions else {}

    async def start_session(self):
        return Session(self)


class Session:
    """Rollback simulation for unit tests; real Mongo tests verify real isolation."""
    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def with_transaction(self, callback, **kwargs):
        async with self.client.lock:
            raw = self.client.database.raw
            snapshot = {name: copy.deepcopy(list(raw[name].find())) for name in raw.list_collection_names()}
            try:
                return await callback(self)
            except Exception:
                for name in raw.list_collection_names():
                    raw[name].delete_many({})
                for name, docs in snapshot.items():
                    if docs:
                        raw[name].insert_many(docs)
                raise


class FakeObjectStream:
    """Bounded in-memory storage adapter for authorization/replacement tests."""
    def __init__(self, content):
        self.content = content
        self.closed = False

    def __iter__(self):
        try:
            for offset in range(0, len(self.content), 65536):
                yield self.content[offset:offset + 65536]
        finally:
            self.close()

    def close(self):
        self.closed = True


def response_body(response):
    async def consume():
        return b"".join([chunk async for chunk in response.body_iterator])
    return asyncio.run(consume())
