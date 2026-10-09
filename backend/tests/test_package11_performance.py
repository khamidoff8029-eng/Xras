"""Read-only API regressions on in-memory Mongo; no startup or production access."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import Response
from tests.audit_support import Database, server

ADMIN = {"role": "xras", "id": "admin"}
MANAGER = {"role": "manager", "id": "manager", "customer_id": "own"}


class PerformanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database()
        self.patcher = patch.object(server, "db", self.db)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.db.raw.customers.insert_many([
            {"id": "own", "name": "Own", "active": True},
            {"id": "foreign", "name": "Foreign", "active": False},
        ])

    async def test_empty_pages_skip_enrichment_but_preserve_total(self):
        for route in (server.list_customers, server.list_branches, server.list_devices):
            self.db.operations.clear()
            response = Response()
            with patch.object(server, "refresh_device_statuses", new=AsyncMock()):
                result = await route(user=ADMIN, limit=1, offset=100, response=response)
            self.assertEqual(result, [])
            self.assertEqual(response.headers["x-has-more"], "false")
            self.assertEqual(response.headers["x-next-offset"], "")
            self.assertEqual(len(self.db.operations), 2)  # list plus count, no joins
            self.assertEqual(response.headers["x-total-count"], "2" if route == server.list_customers else "0")

    async def test_customer_counts_and_first_manager_unchanged(self):
        self.db.raw.branches.insert_one({"id": "b", "customer_id": "own"})
        self.db.raw.devices.insert_one({"id": "d", "customer_id": "own"})
        self.db.raw.users.insert_many([
            {"id": "u1", "customer_id": "own", "role": "manager", "active": True, "name": "First", "email": "first@example.invalid"},
            {"id": "u2", "customer_id": "own", "role": "manager", "active": True, "name": "Second"},
        ])
        result = await server.list_customers(user=ADMIN)
        self.assertEqual([c["id"] for c in result], ["foreign", "own"])
        self.assertEqual(result[1]["branch_count"], 1)
        self.assertEqual(result[1]["device_count"], 1)
        self.assertEqual(result[1]["manager_name"], "First")
        self.assertEqual(result[0]["manager_email"], "")

    async def test_branch_enrichment_keeps_tenant_status_and_projection(self):
        self.db.raw.branches.insert_many([
            {"id": "b", "customer_id": "own", "active": True},
            {"id": "f", "customer_id": "foreign", "active": True},
        ])
        self.db.raw.devices.insert_one({"id": "d", "customer_id": "own", "branch_id": "b", "name": "Device",
                                       "activated": True, "status": "online", "last_seen": server.now_iso(), "api_key": "synthetic"})
        result = await server.list_branches(customer_id="foreign", user=MANAGER)
        self.assertEqual([b["id"] for b in result], ["b"])
        self.assertEqual(result[0]["customer_name"], "Own")
        self.assertTrue(result[0]["effective_active"])
        self.assertEqual(result[0]["device"]["status"], "online")
        self.assertNotIn("api_key", result[0]["device"])

    async def test_unassigned_device_skips_related_queries(self):
        self.db.raw.devices.insert_one({"id": "d", "customer_id": "own", "activated": True, "api_key": "synthetic"})
        with patch.object(server, "refresh_device_statuses", new=AsyncMock()) as refresh:
            result = await server.list_devices(customer_id="foreign", user=MANAGER)
        refresh.assert_awaited_once_with({"customer_id": "own"})
        self.assertNotIn("api_key", result[0])
        self.assertEqual(result[0]["branch_name"], "—")
        self.assertEqual(result[0]["current_playlist"], "—")
        self.assertFalse(any(name in ("branches", "playlists") for name, _, _ in self.db.operations))

    async def test_device_join_cannot_use_foreign_assignment(self):
        self.db.raw.devices.insert_one({"id": "d", "customer_id": "own", "branch_id": "foreign-b",
                                       "current_playlist_id": "foreign-p", "activated": True, "api_key": "synthetic"})
        self.db.raw.branches.insert_one({"id": "foreign-b", "customer_id": "foreign", "name": "Foreign"})
        self.db.raw.playlists.insert_one({"id": "foreign-p", "customer_id": "foreign", "name": "Foreign"})
        with patch.object(server, "refresh_device_statuses", new=AsyncMock()):
            result = await server.list_devices(user=MANAGER)
        self.assertEqual(result[0]["branch_name"], "—")
        self.assertEqual(result[0]["current_playlist"], "—")
        self.assertEqual(result[0]["status"], "offline")

    async def test_tracks_playlists_paging_and_tenant_are_preserved(self):
        for name, route in (("tracks", server.list_tracks), ("playlists", server.list_playlists)):
            self.db.raw[name].insert_many([
                {"id": "a", "customer_id": "own"}, {"id": "b", "customer_id": "own"},
                {"id": "foreign", "customer_id": "foreign"},
            ])
            response = Response()
            result = await route(customer_id="foreign", user=MANAGER, limit=1, offset=0, response=response)
            self.assertEqual([r["id"] for r in result], ["a"])
            self.assertEqual(response.headers["x-total-count"], "2")
            self.assertEqual(response.headers["x-has-more"], "true")
            self.assertEqual(response.headers["x-next-offset"], "1")
            legacy = await route(user=MANAGER)
            self.assertEqual([r["id"] for r in legacy], ["a", "b"])

    async def test_empty_device_scope_performs_no_queries(self):
        self.assertEqual(await server.device_scope_maps([]), ({}, {}))
        self.assertEqual(self.db.operations, [])

    async def test_pagination_reads_overlap_without_timing_claims(self):
        reading, counting = asyncio.Event(), asyncio.Event()
        class Cursor:
            def sort(self, *args): return self
            def skip(self, *args): return self
            def limit(self, *args): return self
            async def to_list(self, *args):
                reading.set()
                await counting.wait()
                return [{"id": "one"}]
        class Collection:
            def find(self, *args): return Cursor()
            async def count_documents(self, *args):
                counting.set()
                await reading.wait()
                return 2
        response = Response()
        result = await asyncio.wait_for(server.list_page(Collection(), {}, {}, 1, response=response), 2)
        self.assertEqual(result, [{"id": "one"}])
        self.assertEqual(response.headers["x-next-offset"], "1")

    async def test_count_failure_does_not_return_partial_page(self):
        self.db.fail_operation = ("customers", "count_documents")
        response = Response()
        with self.assertRaises(RuntimeError):
            await server.list_page(self.db.customers, {}, {}, response=response)
        self.assertNotIn("x-total-count", response.headers)
