"""Deterministic policy and transaction wiring tests (not real Mongo proof)."""
import asyncio
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from tests.audit_support import Database, server

MANAGER = {"role": "manager", "customer_id": "own"}
XRAS = {"role": "xras"}


async def populate(database):
    await database.customers.insert_one({"id": "own", "active": True})
    await database.customers.insert_one({"id": "other", "active": True})
    for name, docs in {
        "branches": [{"id": "source", "customer_id": "own", "active": False},
                     {"id": "active", "customer_id": "own", "active": True},
                     {"id": "inactive", "customer_id": "own", "active": False},
                     {"id": "foreign", "customer_id": "other", "active": True}],
        "devices": [{"id": "device", "customer_id": "own", "branch_id": "source", "activated": True}],
        "tracks": [{"id": "track", "customer_id": "own"}],
        "playlists": [{"id": "playlist", "customer_id": "own", "track_ids": ["track"], "active": True}],
        "announcements": [{"id": "announcement", "customer_id": "own", "target_branch_ids": ["active"],
                           "target_device_ids": [], "active": True}],
        "schedules": [{"id": "schedule", "customer_id": "own", "type": "playlist", "ref_id": "playlist",
                       "start_time": "08:00", "target_branch_ids": [], "target_device_ids": []}],
    }.items():
        await database[name].insert_many(docs)


def race_operations(kind):
    if kind == "branch_target":
        return (lambda: server.delete_branch("active", MANAGER),
                lambda: server.update_announcement("announcement", server.AnnouncementUpdateIn(
                    target_branch_ids=["active"]), MANAGER))
    if kind == "device_target":
        return (lambda: server.delete_device("device", XRAS),
                lambda: server.update_announcement("announcement", server.AnnouncementUpdateIn(
                    target_device_ids=["device"]), MANAGER))
    if kind == "branch_create":
        return (lambda: server.delete_branch("active", MANAGER),
                lambda: server.create_device(server.DeviceIn(name="New", branch_id="active"), MANAGER))
    if kind == "branch_update":
        return (lambda: server.delete_branch("active", MANAGER),
                lambda: server.update_device("device", server.DeviceUpdateIn(branch_id="active"), XRAS))
    if kind == "track_playlist":
        return (lambda: server.delete_track("track", MANAGER),
                lambda: server.update_playlist("playlist", server.PlaylistUpdateIn(track_ids=["track"]), MANAGER))
    if kind == "playlist_device":
        return (lambda: server.delete_playlist("playlist", MANAGER),
                lambda: server.update_device("device", server.DeviceUpdateIn(current_playlist_id="playlist"), MANAGER))
    target_type = "playlist" if kind.startswith("playlist") else "announcement"
    delete = (lambda: server.delete_playlist("playlist", MANAGER)) if target_type == "playlist" else (
        lambda: server.delete_announcement("announcement", MANAGER))
    if kind.endswith("create"):
        change = lambda: server.create_schedule(server.ScheduleIn(title="New", type=target_type,
                                ref_id=target_type, start_time="10:00"), MANAGER)
    else:
        change = lambda: server.update_schedule("schedule", server.ScheduleUpdateIn(
                                type=target_type, ref_id=target_type), MANAGER)
    return delete, change


async def assert_invariants(test, database):
    for device in await database.devices.find({}).to_list(None):
        for field, collection in (("branch_id", "branches"), ("current_playlist_id", "playlists")):
            if device.get(field):
                test.assertIsNotNone(await database[collection].find_one(
                    {"id": device[field], "customer_id": device["customer_id"]}))
    for playlist in await database.playlists.find({}).to_list(None):
        for track_id in playlist.get("track_ids", []):
            test.assertIsNotNone(await database.tracks.find_one(
                {"id": track_id, "customer_id": playlist["customer_id"]}))
    for schedule in await database.schedules.find({}).to_list(None):
        collection = "playlists" if schedule["type"] == "playlist" else "announcements"
        test.assertIsNotNone(await database[collection].find_one(
            {"id": schedule["ref_id"], "customer_id": schedule["customer_id"]}))
    for collection in ("announcements", "schedules"):
        for doc in await database[collection].find({}).to_list(None):
            for field, target in (("target_branch_ids", "branches"), ("target_device_ids", "devices")):
                for target_id in doc.get(field, []):
                    test.assertIsNotNone(await database[target].find_one(
                        {"id": target_id, "customer_id": doc["customer_id"]}))


async def controlled_race(test, database, kind, reverse=False, real=False):
    """Hold the first actual parent write; start the competing request before release."""
    first_locked, second_started, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    second_lock_attempted = asyncio.Event()
    original = server.lock_customer_for_write
    first_task = None
    async def lock(customer_id, session):
        if asyncio.current_task() is not first_task:
            second_lock_attempted.set()
        await original(customer_id, session)
        if asyncio.current_task() is first_task and not first_locked.is_set():
            first_locked.set()
            await release.wait()
    first, second = race_operations(kind)
    if reverse:
        first, second = second, first
    async def competitor():
        second_started.set()
        return await second()
    with patch.object(server, "lock_customer_for_write", lock):
        first_task = asyncio.create_task(first())
        await asyncio.wait_for(first_locked.wait(), 5)
        second_task = asyncio.create_task(competitor())
        await asyncio.wait_for(second_started.wait(), 5)
        if real:
            # The real driver has entered the competing parent write before
            # release, exercising conflict/retry rather than accidental order.
            await asyncio.wait_for(second_lock_attempted.wait(), 5)
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.wait_for(asyncio.gather(first_task, second_task, return_exceptions=True), 15)
    for result in results:
        if isinstance(result, Exception):
            test.assertIsInstance(result, HTTPException)
            test.assertIn(result.status_code, (400, 404, 409))
    await assert_invariants(test, database)


class Package3PolicyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = Database(transactions=True)
        await populate(self.database)
        patcher = patch.object(server, "db", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_manager_suspended_source_cannot_move_to_null_active_or_inactive(self):
        for target in (None, "active", "inactive"):
            with self.subTest(target=target), self.assertRaises(HTTPException) as error:
                await server.update_device("device", server.DeviceUpdateIn(branch_id=target), MANAGER)
            self.assertEqual(error.exception.status_code, 403)
            self.assertEqual(self.database.raw.devices.find_one({"id": "device"})["branch_id"], "source")

    async def test_manager_active_move_and_invalid_target_boundaries(self):
        self.database.raw.branches.update_one({"id": "source"}, {"$set": {"active": True}})
        await server.update_device("device", server.DeviceUpdateIn(branch_id="active"), MANAGER)
        for target, status in (("foreign", 400), ("missing", 400), ("inactive", 403)):
            with self.subTest(target=target), self.assertRaises(HTTPException) as error:
                await server.update_device("device", server.DeviceUpdateIn(branch_id=target), MANAGER)
            self.assertEqual(error.exception.status_code, status)

    async def test_xras_can_move_suspended_and_unassign(self):
        await server.update_device("device", server.DeviceUpdateIn(branch_id="active"), XRAS)
        await server.update_device("device", server.DeviceUpdateIn(branch_id=None), XRAS)
        doc = self.database.raw.devices.find_one({"id": "device"})
        await server.require_active_device_scope(doc)
        self.assertIsNone(doc["branch_id"])

    async def test_standalone_creates_and_safe_edits_but_not_relationship_changes(self):
        self.database.client.transactions = False
        await server.create_device(server.DeviceIn(name="Unassigned"), MANAGER)
        await server.update_device("device", server.DeviceUpdateIn(volume=40), MANAGER)
        await server.update_playlist("playlist", server.PlaylistUpdateIn(name="Renamed", track_ids=["track"]), MANAGER)
        for operation in (lambda: server.delete_branch("active", MANAGER),
                          lambda: server.update_device("device", server.DeviceUpdateIn(branch_id=None), XRAS)):
            with self.assertRaises(HTTPException) as error:
                await operation()
            self.assertEqual(error.exception.status_code, 503)

    async def test_failure_rolls_back_track_delete_file_retirement_and_playlist_detach(self):
        self.database.raw.files.insert_one({"id": "file", "customer_id": "own", "owner_type": "track", "owner_id": "track", "is_deleted": False})
        self.database.fail_operation = ("playlists", "update_many")
        with self.assertRaises(RuntimeError):
            await server.delete_track("track", MANAGER)
        self.assertIsNotNone(self.database.raw.tracks.find_one({"id": "track"}))
        self.assertFalse(self.database.raw.files.find_one({"id": "file"})["is_deleted"])
        self.assertEqual(self.database.raw.playlists.find_one({"id": "playlist"})["track_ids"], ["track"])

    async def test_reference_validation_and_mutation_share_parent_session(self):
        self.database.operations.clear()
        await server.update_playlist("playlist", server.PlaylistUpdateIn(track_ids=["track"]), MANAGER)
        relevant = [(name, op, session) for name, op, session in self.database.operations
                    if (name, op) in (("customers", "update_one"), ("tracks", "count_documents"), ("playlists", "update_one"))]
        self.assertEqual(len(relevant), 3)
        self.assertIsNotNone(relevant[0][2])
        self.assertTrue(all(item[2] is relevant[0][2] for item in relevant))


RACE_KINDS = ("branch_create", "branch_update", "track_playlist", "playlist_device",
              "playlist_schedule_create", "playlist_schedule_update",
              "announcement_schedule_create", "announcement_schedule_update", "branch_target", "device_target")

for kind in RACE_KINDS:
    def make_test(race_kind):
        async def test(self):
            for reverse in (False, True):
                with self.subTest(reverse=reverse):
                    database = Database(transactions=True)
                    await populate(database)
                    with patch.object(server, "db", database):
                        await controlled_race(self, database, race_kind, reverse)
        return test
    setattr(Package3PolicyTests, "test_race_" + kind, make_test(kind))
