import asyncio
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from tests.audit_support import Database, server


class SeedLoginSecurityTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.db.raw.login_attempts.create_index("identifier", unique=True)
        for patcher in (patch.object(server, "db", self.db),
                        patch.dict(os.environ, {"ADMIN_EMAIL": "admin@example.com", "ADMIN_PASSWORD": "initial-only"}),
                        patch.object(server, "hash_password", side_effect=lambda p: "hashed:" + p),
                        patch.object(server, "verify_password", side_effect=lambda p, h: h == "hashed:" + p),
                        patch.object(server, "create_access_token", return_value="test-token")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.db.raw.users.insert_one({"id": "user", "email": "user@example.com", "name": "User",
                                      "role": "manager", "customer_id": "own", "active": True,
                                      "password_hash": "hashed:correct"})

    def login(self, password, email="user@example.com"):
        return asyncio.run(server.login(server.LoginIn(email=email, password=password), None))

    def test_seed_creates_admin_only_once_preserves_changed_password(self):
        asyncio.run(server.seed())
        self.db.raw.users.update_one({"email": "admin@example.com"}, {"$set": {"password_hash": "changed"}})
        with patch.dict(os.environ, {}, clear=True):
            os.environ["ADMIN_EMAIL"] = "admin@example.com"
            asyncio.run(server.seed())
        self.assertEqual(self.db.raw.users.find_one({"email": "admin@example.com"})["password_hash"], "changed")
        self.assertEqual(self.db.raw.users.count_documents({"email": "admin@example.com"}), 1)

    def test_normalized_failed_attempts_lock_correct_account(self):
        for _ in range(5):
            with self.assertRaises(HTTPException) as caught:
                self.login("wrong", " USER@EXAMPLE.COM ")
            self.assertEqual(caught.exception.status_code, 401)
        with self.assertRaises(HTTPException) as caught:
            self.login("correct")
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(self.db.raw.login_attempts.find_one({})["count"], 5)
        self.assertEqual(self.db.raw.login_attempts.count_documents({}), 1)

    def test_empty_initial_password_rejected(self):
        with patch.dict(os.environ, {"ADMIN_PASSWORD": " "}):
            with self.assertRaises(RuntimeError):
                asyncio.run(server.seed())
        self.assertIsNone(self.db.raw.users.find_one({"email": "admin@example.com"}))

    def test_legacy_string_lock_is_respected_and_expired_lock_resets(self):
        self.db.raw.login_attempts.insert_one({"identifier": "user@example.com", "count": 5,
            "locked_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()})
        with self.assertRaises(HTTPException) as caught:
            self.login("correct")
        self.assertEqual(caught.exception.status_code, 429)
        self.db.raw.login_attempts.update_one({"identifier": "user@example.com"}, {"$set": {
            "locked_until": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}})
        self.assertEqual(self.login("correct")["access_token"], "test-token")

    def test_success_resets_observed_failures_and_expired_lock_resets(self):
        with self.assertRaises(HTTPException):
            self.login("wrong")
        self.assertEqual(self.login("correct")["access_token"], "test-token")
        self.assertEqual(self.db.raw.login_attempts.count_documents({}), 0)
        self.db.raw.login_attempts.insert_one({"identifier": "user@example.com", "count": 5,
                                             "locked_until": datetime.now(timezone.utc) - timedelta(seconds=1)})
        with self.assertRaises(HTTPException) as caught:
            self.login("wrong")
        self.assertEqual(caught.exception.status_code, 401)
        attempt = self.db.raw.login_attempts.find_one({})
        self.assertEqual(attempt["count"], 1)
        self.assertIsInstance(attempt["locked_until"], datetime)

    def test_concurrent_failures_use_single_atomic_counter(self):
        async def run():
            return await asyncio.gather(*(server.login(server.LoginIn(email="user@example.com", password="wrong"), None)
                                          for _ in range(8)), return_exceptions=True)
        results = asyncio.run(run())
        self.assertTrue(all(isinstance(r, HTTPException) for r in results))
        self.assertEqual(self.db.raw.login_attempts.count_documents({}), 1)
        self.assertEqual(self.db.raw.login_attempts.find_one({})["count"], 8)

    def test_unknown_and_inactive_accounts_do_not_issue_token(self):
        with self.assertRaises(HTTPException):
            self.login("wrong", "missing@example.com")
        self.db.raw.users.update_one({"id": "user"}, {"$set": {"active": False}})
        with self.assertRaises(HTTPException) as caught:
            self.login("correct")
        self.assertEqual(caught.exception.status_code, 403)

    def test_identifier_cannot_be_interpreted_as_pipeline_expression(self):
        with self.assertRaises(HTTPException):
            self.login("wrong", "$user@example.com")
        self.assertEqual(self.db.raw.login_attempts.find_one({})["identifier"], "$user@example.com")

    def test_success_does_not_reset_newer_failures(self):
        self.db.raw.login_attempts.insert_one({"identifier": "user@example.com", "count": 1,
                                             "locked_until": datetime.now(timezone.utc) + timedelta(minutes=15)})
        def verify(*args):
            self.db.raw.login_attempts.update_one({"identifier": "user@example.com"}, {"$inc": {"count": 1}})
            return True
        with patch.object(server, "verify_password", side_effect=verify):
            self.login("correct")
        self.assertEqual(self.db.raw.login_attempts.find_one({})["count"], 2)

    def test_concurrent_lock_cannot_be_reset_by_older_success(self):
        self.db.raw.login_attempts.insert_one({"identifier": "user@example.com", "count": 1,
                                             "locked_until": datetime.now(timezone.utc) + timedelta(minutes=15)})
        def verify(*args):
            self.db.raw.login_attempts.update_one({"identifier": "user@example.com"}, {"$set": {"count": 5}})
            return True
        with patch.object(server, "verify_password", side_effect=verify):
            with self.assertRaises(HTTPException) as caught:
                self.login("correct")
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(self.db.raw.login_attempts.find_one({})["count"], 5)

    def test_db_failure_does_not_issue_token(self):
        with patch.object(server.db, "users") as users:
            users.find_one = AsyncMock(side_effect=RuntimeError("database unavailable"))
            with self.assertRaises(RuntimeError):
                self.login("correct")
