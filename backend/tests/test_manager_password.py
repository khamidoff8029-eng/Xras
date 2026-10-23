"""Password management using synthetic users and ASGI; no external database."""
import json
import os
import unittest
from unittest.mock import patch

import httpx

with patch('dotenv.load_dotenv', return_value=False), patch.dict(os.environ, {
        'MONGO_URL': 'mongodb://127.0.0.1:27017', 'DB_NAME': 'synthetic_password_test'}):
    from tests.audit_support import Database, server


class ManagerPasswordTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = Database()
        self.patch_db = patch.object(server, 'db', self.database)
        self.patch_db.start()
        self.addCleanup(self.patch_db.stop)
        secret = patch.object(server, 'get_jwt_secret', return_value='synthetic-test-signing-secret-' * 3)
        secret.start()
        self.addCleanup(secret.stop)
        self.old = 'Synthetic-old-123'
        self.new = 'Synthetic-new-456'
        for cid in ('a', 'b'):
            await self.database.customers.insert_one({'id': cid, 'name': cid, 'active': True})
        for uid, role, cid, active in (('admin', 'xras', None, True), ('manager', 'manager', 'a', True),
                                       ('inactive', 'manager', 'a', False), ('foreign', 'manager', 'b', True)):
            await self.database.users.insert_one({'id': uid, 'role': role, 'customer_id': cid,
                'name': uid, 'email': uid + '@example.invalid', 'active': active,
                'password_hash': server.hash_password(self.old)})
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url='http://test')
        self.addAsyncCleanup(self.http.aclose)
        self.admin = self.headers('admin')
        self.manager = self.headers('manager')

    def headers(self, uid, version=0):
        return {'Authorization': 'Bearer ' + server.create_access_token(uid, uid + '@example.invalid', version)}

    async def test_list_is_customer_scoped_includes_inactive_and_excludes_secrets(self):
        response = await self.http.get('/api/customers/a/managers', headers=self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual({u['id'] for u in response.json()}, {'manager', 'inactive'})
        for user in response.json():
            self.assertEqual(set(user), {'id', 'name', 'email', 'active'})
        self.assertEqual((await self.http.get('/api/customers/missing/managers', headers=self.admin)).status_code, 404)

    async def test_only_central_admin_can_list_or_change_password(self):
        for headers, status in (({}, 401), (self.manager, 403)):
            self.assertEqual((await self.http.get('/api/customers/a/managers', headers=headers)).status_code, status)
            self.assertEqual((await self.http.patch('/api/users/foreign', headers=headers,
                             json={'password': self.new})).status_code, status)
        self.assertTrue(server.verify_password(self.old, (await self.database.users.find_one({'id': 'foreign'}))['password_hash']))

    async def test_change_hashes_password_revokes_sessions_and_keeps_other_accounts(self):
        before = await self.database.users.find_one({'id': 'foreign'})
        response = await self.http.patch('/api/users/manager', headers=self.admin, json={'password': self.new})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('password_hash', response.json())
        stored = await self.database.users.find_one({'id': 'manager'})
        self.assertTrue(server.verify_password(self.new, stored['password_hash']))
        self.assertFalse(server.verify_password(self.old, stored['password_hash']))
        self.assertEqual(stored['token_version'], 1)
        self.assertEqual(stored['customer_id'], 'a')
        self.assertTrue(stored['active'])
        self.assertEqual(await self.database.users.find_one({'id': 'foreign'}), before)
        self.assertEqual((await self.http.get('/api/auth/me', headers=self.manager)).status_code, 401)
        self.assertEqual((await self.http.get('/api/auth/me', headers=self.headers('manager', 1))).status_code, 200)
        login = await self.http.post('/api/auth/login', json={'email': 'manager@example.invalid', 'password': self.new})
        self.assertEqual(login.status_code, 200)
        old_login = await self.http.post('/api/auth/login', json={'email': 'manager@example.invalid', 'password': self.old})
        self.assertEqual(old_login.status_code, 401)
        audit = await self.database.audit_events.find_one({'resource_id': 'manager'})
        self.assertEqual(audit['outcome'], 'success')
        serialized = json.dumps(audit, default=str) + response.text
        self.assertNotIn(self.new, serialized)
        self.assertNotIn(stored['password_hash'], serialized)

    async def test_invalid_password_rejected_without_echo_or_mutation(self):
        before = await self.database.users.find_one({'id': 'manager'})
        for password in ('short', ' ' * 10, 'ü' * 37):
            response = await self.http.patch('/api/users/manager', headers=self.admin, json={'password': password})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(password, response.text)
        self.assertEqual(await self.database.users.find_one({'id': 'manager'}), before)
        self.assertEqual((await self.http.patch('/api/users/missing', headers=self.admin,
                         json={'password': self.new})).status_code, 404)

    async def test_password_change_does_not_activate_inactive_manager(self):
        response = await self.http.patch('/api/users/inactive', headers=self.admin, json={'password': self.new})
        self.assertEqual(response.status_code, 200)
        self.assertFalse((await self.database.users.find_one({'id': 'inactive'}))['active'])
