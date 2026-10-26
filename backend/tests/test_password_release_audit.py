"""Candidate-only password audit boundaries, synthetic ASGI database."""
from tests import test_manager_password as password_tests


class PasswordAuditFailureTests(password_tests.ManagerPasswordTests):
    async def test_audit_unavailable_blocks_password_write(self):
        self.database.fail_operation = ('audit_events', 'insert_one')
        before = await self.database.users.find_one({'id': 'manager'})
        response = await self.http.patch('/api/users/manager', headers=self.admin, json={'password': self.new})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(await self.database.users.find_one({'id': 'manager'}), before)

    async def test_finalize_failure_keeps_pending_evidence_without_claiming_rollback(self):
        self.database.fail_operation = ('audit_events', 'update_one')
        response = await self.http.patch('/api/users/manager', headers=self.admin, json={'password': self.new})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.database.audit_events.find_one({'resource_id': 'manager'}))['outcome'], 'pending')
        self.assertEqual((await self.http.get('/api/auth/me', headers=self.manager)).status_code, 401)

    async def test_plain_profile_edit_does_not_reset_password_or_emit_password_audit(self):
        before = await self.database.users.find_one({'id': 'manager'})
        response = await self.http.patch('/api/users/manager', headers=self.admin, json={'name': 'Changed'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await self.database.audit_events.count_documents({'action': 'reset_manager_password'}), 0)
        events = await self.database.audit_events.find({'action': 'update_user'}).to_list(None)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['outcome'], 'success')
        self.assertEqual(events[0]['resource_id'], 'manager')
        after = await self.database.users.find_one({'id': 'manager'})
        self.assertEqual(after['password_hash'], before['password_hash'])
        self.assertEqual(after.get('token_version'), before.get('token_version'))
        self.assertEqual((await self.http.get('/api/auth/me', headers=self.manager)).status_code, 200)


def load_tests(loader, tests, pattern):
    import unittest
    return unittest.TestSuite(PasswordAuditFailureTests(name) for name in (
        'test_audit_unavailable_blocks_password_write',
        'test_finalize_failure_keeps_pending_evidence_without_claiming_rollback',
        'test_plain_profile_edit_does_not_reset_password_or_emit_password_audit'))
