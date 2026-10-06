"""Real MongoDB tests; use new random databases, never existing XRAS data."""
import asyncio
import os
import unittest
import uuid
from unittest.mock import patch

from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from tests.audit_support import server


class FailingCollection:
    def __init__(self, collection, operation):
        self.collection = collection
        self.operation = operation

    def __getattr__(self, name):
        if name == self.operation:
            async def fail(*args, **kwargs):
                raise RuntimeError("Injected failure after previous transactional writes")
            return fail
        return getattr(self.collection, name)


class FailingDatabase:
    def __init__(self, database, collection, operation):
        self.database = database
        self.collection = collection
        self.operation = operation
        self.client = database.client

    def __getitem__(self, name):
        collection = self.database[name]
        return FailingCollection(collection, self.operation) if name == self.collection else collection

    def __getattr__(self, name):
        return self[name]


class CustomerDeletionMongoTests(unittest.TestCase):
    async def setup_data(self, db):
        await db.customers.create_index("id", unique=True)
        for cid in ("own", "other"):
            await db.customers.insert_one({"id": cid, "active": True})
            for name in ("branches", "playlists", "tracks", "announcements", "schedules", "files"):
                await db[name].insert_one({"id": name + cid, "customer_id": cid, "is_deleted": False})
            await db.users.insert_one({"id": "manager" + cid, "customer_id": cid,
                                       "role": "manager", "email": cid + "@example.com"})
            await db.login_attempts.insert_one({"identifier": cid + "@example.com", "count": 1})
        await db.create_collection("devices")

    async def snapshot(self, db):
        return {name: sorted(await db[name].find({}).to_list(None), key=lambda d: str(d["_id"]))
                for name in await db.list_collection_names()}

    def run_mongo(self, body, standalone=False):
        uri = os.environ.get("XRAS_TEST_STANDALONE_MONGO_URL" if standalone else "XRAS_TEST_MONGO_URL")
        if not uri:
            self.skipTest("Explicit MongoDB test URI is not configured")

        async def run():
            client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=5000)
            name = "xras_customer_delete_test_" + uuid.uuid4().hex
            db = client[name]
            try:
                await client.admin.command("ping")
                with patch.object(server, "db", db):
                    supported = await server.customer_transactions_supported()
                    if standalone and supported:
                        self.skipTest("Standalone rejection test requires a standalone MongoDB")
                    if not standalone and not supported:
                        self.skipTest("Transactional tests require a replica set or sharded cluster")
                    await self.setup_data(db)
                    await body(db)
            finally:
                # UUID name belongs exclusively to this invocation.
                await client.drop_database(name)
                client.close()
        asyncio.run(run())

    def test_atomic_success_and_cross_customer_isolation(self):
        async def body(db):
            before = await self.snapshot(db)
            self.assertEqual(await server.delete_customer("own", {"role": "xras"}), {"ok": True})
            for name in ("branches", "tracks", "playlists", "announcements", "schedules", "users"):
                self.assertEqual(await db[name].count_documents({"customer_id": "own"}), 0)
            self.assertIsNone(await db.customers.find_one({"id": "own"}))
            self.assertTrue((await db.files.find_one({"customer_id": "own"}))["is_deleted"])
            for name, docs in before.items():
                for doc in docs:
                    if doc.get("customer_id") == "other" or doc.get("id") == "other" or doc.get("identifier") == "other@example.com":
                        self.assertEqual(await db[name].find_one({"_id": doc["_id"]}), doc)
        self.run_mongo(body)

    def test_real_rollback_at_each_cascade_stage(self):
        async def body(db):
            before = await self.snapshot(db)
            stages = [("files", "update_many"), ("branches", "delete_many"),
                      *((c, "delete_many") for c in ("playlists", "tracks", "announcements", "schedules", "login_attempts", "users")),
                      ("customers", "delete_one")]
            for collection, operation in stages:
                with self.subTest(collection=collection), patch.object(server, "db", FailingDatabase(db, collection, operation)):
                    with self.assertRaises(RuntimeError):
                        await server.delete_customer("own", {"role": "xras"})
                self.assertEqual(await self.snapshot(db), before)
        self.run_mongo(body)

    def test_existing_device_conflict_preserves_all_records(self):
        async def body(db):
            await db.devices.insert_one({"id": "device", "customer_id": "own"})
            before = await self.snapshot(db)
            with self.assertRaises(HTTPException) as caught:
                await server.delete_customer("own", {"role": "xras"})
            self.assertEqual(caught.exception.status_code, 409)
            self.assertEqual(await self.snapshot(db), before)
        self.run_mongo(body)

    async def race(self, db, collection, delete_first):
        original = server.lock_customer_for_write
        held = asyncio.Event()
        second_started = asyncio.Event()
        release = asyncio.Event()
        first_name = "audit-delete" if delete_first else "audit-create"
        first_held = False

        async def fence(cid, session):
            nonlocal first_held
            name = asyncio.current_task().get_name()
            if name != first_name:
                second_started.set()
            await original(cid, session)
            if name == first_name and not first_held:
                first_held = True
                held.set()
                await release.wait()

        new_doc = {"id": "racing-child", "customer_id": "own", "is_deleted": False,
                   "role": "manager", "email": "racing@example.com"}
        async def create():
            return await server.insert_customer_document(collection, new_doc)

        with patch.object(server, "lock_customer_for_write", side_effect=fence):
            first = asyncio.create_task(server.delete_customer("own", {"role": "xras"}) if delete_first else create(), name=first_name)
            second = None
            try:
                await asyncio.wait_for(held.wait(), 10)
                second = asyncio.create_task(create() if delete_first else server.delete_customer("own", {"role": "xras"}),
                                             name="audit-create" if delete_first else "audit-delete")
                await asyncio.wait_for(second_started.wait(), 10)
                release.set()
                results = await asyncio.wait_for(asyncio.gather(first, second, return_exceptions=True), 30)
            finally:
                release.set()
                pending = [task for task in (first, second) if task is not None and not task.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

        if delete_first:
            self.assertEqual(results[0], {"ok": True})
            self.assertIsInstance(results[1], HTTPException)
            self.assertEqual(results[1].status_code, 404)
            self.assertEqual(await db[collection].count_documents({"id": "racing-child"}), 0)
        elif collection == "devices":
            self.assertIsInstance(results[1], HTTPException)
            self.assertEqual(results[1].status_code, 409)
            self.assertIsNotNone(await db.customers.find_one({"id": "own"}))
            self.assertIsNotNone(await db.devices.find_one({"id": "racing-child"}))
        else:
            self.assertEqual(results[1], {"ok": True})
            self.assertIsNone(await db.customers.find_one({"id": "own"}))
            if collection == "files":
                self.assertTrue((await db.files.find_one({"id": "racing-child"}))["is_deleted"])
            else:
                self.assertIsNone(await db[collection].find_one({"id": "racing-child"}))

    def test_delete_first_rejects_all_concurrent_child_inserts(self):
        for collection in ("branches", "devices", "tracks", "playlists", "announcements", "schedules", "files", "users"):
            with self.subTest(collection=collection):
                async def body(db):
                    await self.race(db, collection, delete_first=True)
                self.run_mongo(body)

    def test_create_first_is_cleaned_up_or_blocks_delete_for_devices(self):
        for collection in ("branches", "devices", "tracks", "playlists", "announcements", "schedules", "files", "users"):
            with self.subTest(collection=collection):
                async def body(db):
                    await self.race(db, collection, delete_first=False)
                self.run_mongo(body)

    def test_real_standalone_refuses_delete_without_modifications(self):
        async def body(db):
            before = await self.snapshot(db)
            with self.assertRaises(HTTPException) as caught:
                await server.delete_customer("own", {"role": "xras"})
            self.assertEqual(caught.exception.status_code, 503)
            self.assertEqual(await self.snapshot(db), before)
        self.run_mongo(body, standalone=True)
