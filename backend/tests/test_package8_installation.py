"""Authenticated pairing identity and public release catalog contracts."""
from pathlib import Path
import tempfile
import unittest
from fastapi import HTTPException
from tests.audit_support import Database, server
from tests.test_package6_broadcast import BroadcastContracts
from player_releases import Catalog, read_releases


class PairingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database()
        await BroadcastContracts.prepare(self)

    async def test_pairing_identity_is_scoped_and_never_exposes_keys(self):
        await self.db.customers.update_one({"id": "own"}, {"$set": {"name": "Own customer"}})
        await self.db.branches.update_one({"id": "source"}, {"$set": {"name": "Own branch"}})
        response = await self.http.get("/api/player/config", headers={"X-Device-Key": "synthetic-key"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["customer_name"], body["branch_name"], body["device_id"]), ("Own customer", "Own branch", "device"))
        self.assertNotIn("api_key", body)
        self.assertNotIn("synthetic-key", response.text)

    async def test_release_endpoint_requires_valid_active_device(self):
        self.assertEqual((await self.http.get("/api/player/releases")).status_code, 401)
        headers = {"X-Device-Key": "synthetic-key"}
        response = await self.http.get("/api/player/releases", headers=headers)
        self.assertEqual(response.json(), {"protocol": 1, "releases": []})
        await self.db.devices.update_one({"id": "device"}, {"$set": {"activated": False}})
        for endpoint in ("config", "releases"):
            self.assertEqual((await self.http.get("/api/player/" + endpoint, headers=headers)).status_code, 403)


class ReleaseCatalogTests(unittest.TestCase):
    def test_malformed_catalog_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "release.json"
            path.write_text('{"protocol":1,"releases":[{"url":"http://bad"}]}', encoding="utf-8")
            with self.assertRaises(HTTPException) as caught: read_releases(path)
            self.assertEqual(caught.exception.status_code, 503)

    def test_public_signed_https_catalog_and_secret_field_rejection(self):
        release = {"version": "0.9.0", "channel": "modern", "architecture": "x64", "url": "https://updates.example.invalid/a.exe",
            "sha256": "a" * 64, "signer_thumbprint": "b" * 40}
        Catalog(protocol=1, releases=[release])
        for changes in ({"url": "http://bad"}, {"device_key": "synthetic"}, {"signer_thumbprint": ""}):
            with self.assertRaises(ValueError): Catalog(protocol=1, releases=[{**release, **changes}])
