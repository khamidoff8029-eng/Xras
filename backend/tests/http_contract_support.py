"""Fresh per-class loopback backend/storage/database; reuses network fixture.

Only used when an owned local replica set is explicitly provided by the runner.
No production seed, dotenv, existing database, or external storage is used.
"""
import asyncio
from contextlib import contextmanager
import inspect
import secrets
import threading

from tests.test_package9_network import NetworkAcceptance
from tests.audit_support import server


@contextmanager
def contract_backend():
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    case = NetworkAcceptance()

    async def cleanup():
        # unittest stores synchronous and asynchronous fixture cleanup together.
        while case._cleanups:
            function, args, kwargs = case._cleanups.pop()
            result = function(*args, **kwargs)
            if inspect.isawaitable(result):
                await result

    async def prepare():
        await case.asyncSetUp()
        db = case.db
        credentials = {}
        for prefix, uid, role, cid in (
            ('ADMIN', 'admin', 'xras', None),
            ('MANAGER_KAHVE', 'u_ahmet', 'manager', 'c_kahve'),
            ('MANAGER_MAVI', 'u_ceren', 'manager', 'c_mavi')):
            password = secrets.token_urlsafe(24)
            email = prefix.lower() + '@example.invalid'
            credentials[prefix] = {'email': email, 'password': password}
            await db.users.insert_one({'id': uid, 'email': email, 'name': prefix, 'role': role,
                'customer_id': cid, 'active': True, 'password_hash': server.hash_password(password)})
        for cid in ('c_kahve', 'c_mavi', 'c_pasa', 'c_tekno'):
            await db.customers.insert_one({'id': cid, 'name': cid, 'active': True})
        for index, branch in enumerate(('b_nis', 'b_moda', 'b_bagdat', 'b_alsancak')):
            cid = 'c_kahve' if index < 3 else 'c_mavi'
            await db.branches.insert_one({'id': branch, 'customer_id': cid, 'name': branch, 'active': True})
            await db.devices.insert_one({'id': 'fixture-device-' + branch, 'customer_id': cid,
                'branch_id': branch, 'name': branch, 'api_key': 'xpk_' + secrets.token_hex(20),
                'activated': True, 'status': 'offline'})
        for index in range(1, 5):
            await db.tracks.insert_one({'id': 't' + str(index), 'customer_id': 'c_kahve',
                'title': 'Synthetic track', 'has_file': False})
        for pid, tracks in (('p_acoustic', ['t1', 't2', 't4']), ('p_jazz', ['t3'])):
            await db.playlists.insert_one({'id': pid, 'customer_id': 'c_kahve', 'name': pid,
                'track_ids': tracks, 'active': True})
        for index in range(2):
            await db.announcements.insert_one({'id': 'fixture-ann-' + str(index),
                'customer_id': 'c_kahve', 'name': 'Synthetic announcement', 'active': True})
            await db.schedules.insert_one({'id': 'fixture-schedule-' + str(index),
                'customer_id': 'c_kahve', 'type': 'playlist', 'ref_id': 'p_acoustic',
                'start_time': '00:00', 'active': False})
        return case.origin, credentials

    try:
        yield asyncio.run_coroutine_threadsafe(prepare(), loop).result(timeout=30)
    finally:
        try:
            asyncio.run_coroutine_threadsafe(cleanup(), loop).result(timeout=30)
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=5)
            loop.close()
