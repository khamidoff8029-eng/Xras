import asyncio
from datetime import datetime, timezone
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from pydantic import ValidationError
from tests.audit_support import Database, server
from albums import AlbumIn, AlbumUpdate, AlbumTracks, AlbumSelection, resolved_tracks
from playback_progress import ProgressSample, save_progress
from music_controls import MusicAck


class AlbumContracts:
    async def make_database(self): return Database()

    async def asyncSetUp(self):
        self.db = await self.make_database()
        patcher = patch.object(server, "db", self.db);patcher.start();self.addCleanup(patcher.stop)
        for cid in ("own", "other"): await self.db.customers.insert_one({"id": cid, "active": True})
        self.user = {"id": "manager", "role": "manager", "customer_id": "own"}
        self.album = await server.create_album(AlbumIn(name="First"), self.user)
        for tid, cid in (("a", "own"), ("b", "own"), ("foreign", "other")):
            await self.db.tracks.insert_one({"id": tid, "customer_id": cid, "title": tid, "storage_path": "unchanged/"+tid})
        for pid in ("dynamic", "static", "second"):
            await self.db.playlists.insert_one({"id": pid, "customer_id": "own", "track_ids": [], "active": True})

    async def test_dynamic_album_and_static_selection_reuse_objects(self):
        await server.add_album_tracks(self.album["id"], AlbumTracks(track_ids=["a"]), self.user)
        for pid, whole in (("dynamic", True), ("second", True), ("static", False)):
            await server.select_album(pid, AlbumSelection(album_id=self.album["id"], whole_album=whole, track_ids=[] if whole else ["a"]), self.user)
        await server.add_album_tracks(self.album["id"], AlbumTracks(track_ids=["b"]), self.user)
        for pid, expected in (("dynamic", ["a","b"]), ("second", ["a","b"]), ("static", ["a"])):
            playlist = await self.db.playlists.find_one({"id": pid})
            self.assertEqual([t["id"] for t in await resolved_tracks(server.__dict__, playlist)], expected)
        self.assertEqual(await self.db.tracks.count_documents({}), 3)
        self.assertEqual((await self.db.tracks.find_one({"id":"a"}))["storage_path"], "unchanged/a")
        self.assertEqual(await self.db.files.count_documents({}), 0)

    async def test_cross_tenant_and_album_membership_rejected(self):
        other = {"id":"other-manager", "role":"manager", "customer_id":"other"}
        for operation in (server.update_album(self.album["id"], AlbumUpdate(name="No"), other),
                          server.add_album_tracks(self.album["id"], AlbumTracks(track_ids=["foreign"]), self.user),
                          server.select_album("static", AlbumSelection(album_id=self.album["id"],track_ids=["a"]), self.user)):
            with self.assertRaises(HTTPException): await operation
        self.assertEqual(await self.db.tracks.count_documents({"album_id":self.album["id"]}), 0)
        self.assertEqual(await self.db.playlists.count_documents({"album_ids":self.album["id"]}), 0)

    async def test_delete_freezes_dynamic_lists_without_deleting_tracks(self):
        await server.add_album_tracks(self.album["id"], AlbumTracks(track_ids=["a","b"]), self.user)
        await server.select_album("dynamic", AlbumSelection(album_id=self.album["id"],whole_album=True), self.user)
        await server.update_album(self.album["id"], AlbumUpdate(name="Renamed"), self.user)
        await server.delete_album(self.album["id"], self.user)
        playlist = await self.db.playlists.find_one({"id":"dynamic"})
        self.assertEqual(playlist["track_ids"], ["a","b"])
        self.assertEqual(playlist["album_ids"], [])
        self.assertEqual(await self.db.tracks.count_documents({}), 3)
        self.assertEqual(await self.db.albums.count_documents({}), 0)

    async def test_branch_selection_must_match_existing_assignment(self):
        await self.db.branches.insert_one({"id":"branch", "customer_id":"own", "active":True})
        await self.db.devices.insert_one({"id":"device", "branch_id":"branch", "customer_id":"own", "current_playlist_id":"second"})
        body=AlbumSelection(album_id=self.album["id"],whole_album=True,branch_id="branch")
        with self.assertRaises(HTTPException): await server.select_album("dynamic", body, self.user)
        await server.select_album("second", body, self.user)
        self.assertEqual((await self.db.devices.find_one({"id":"device"}))["current_playlist_id"],"second")

    async def test_upload_reference_revalidated_before_attach(self):
        with self.assertRaises(HTTPException):
            await server.insert_customer_document("tracks", {"id":"bad","customer_id":"other","album_id":self.album["id"]})
        self.assertIsNone(await self.db.tracks.find_one({"id":"bad"}))

    async def test_catalog_counts_and_player_resolve_dynamic_members_once(self):
        await server.add_album_tracks(self.album['id'],AlbumTracks(track_ids=['a','b']),self.user)
        await self.db.playlists.update_one({'id':'dynamic'},{'$set':{'track_ids':['a'],'album_ids':[self.album['id']]}})
        catalog=await server.list_albums(limit=None,offset=0,response=None,user=self.user)
        self.assertEqual([(a['id'],a['track_count']) for a in catalog],[(self.album['id'],2)])
        playlists=await server.list_playlists(user=self.user,limit=None,offset=0,response=None)
        self.assertEqual(next(p for p in playlists if p['id']=='dynamic')['track_count'],2)
        playlist=await server.get_playlist('dynamic',self.user)
        self.assertEqual([t['id'] for t in playlist['tracks']],['a','b'])
        result=await server.player_playlist({'customer_id':'own','current_playlist_id':'dynamic','id':'test'})
        self.assertEqual([t['id'] for t in result['tracks']],['a','b'])


class AlbumTests(AlbumContracts, unittest.IsolatedAsyncioTestCase):
    async def test_failed_delete_rolls_back_playlist_and_track_membership(self):
        await server.add_album_tracks(self.album['id'],AlbumTracks(track_ids=['a']),self.user)
        await server.select_album('dynamic',AlbumSelection(album_id=self.album['id'],whole_album=True),self.user)
        self.db.fail_operation=('albums','delete_one')
        with self.assertRaises(RuntimeError): await server.delete_album(self.album['id'],self.user)
        self.assertIsNotNone(await self.db.albums.find_one({'id':self.album['id']}))
        self.assertEqual((await self.db.tracks.find_one({'id':'a'}))['album_id'],self.album['id'])
        self.assertEqual((await self.db.playlists.find_one({'id':'dynamic'}))['album_ids'],[self.album['id']])

    async def test_standalone_legacy_playlist_accepts_unchanged_empty_album_selection(self):
        from unittest.mock import AsyncMock
        with patch.object(server,'customer_transactions_supported',new=AsyncMock(return_value=False)):
            result=await server.update_playlist('static',server.PlaylistUpdateIn(name='Changed',album_ids=[]),self.user)
        self.assertEqual(result['name'],'Changed')


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=Database();p=patch.object(server,"db",self.db);p.start();self.addCleanup(p.stop)
        await self.db.customers.insert_one({"id":"own","active":True})
        self.device={"id":"device","customer_id":"own","activated":True}
        await self.db.devices.insert_one(self.device.copy())
        await self.db.tracks.insert_one({"id":"track","customer_id":"own"})

    def sample(self, sequence=1, **kwargs):
        return ProgressSample(session_id="a"*32,sequence=sequence,track_id="track",position_ms=5075000,duration_ms=13200000,state="playing",**kwargs)

    async def test_long_position_sequence_and_ack_without_heartbeat_overwrite(self):
        await save_progress(server.__dict__,self.device,self.sample(2))
        await save_progress(server.__dict__,self.device,self.sample(1))
        row=await self.db.devices.find_one({"id":"device"})
        self.assertEqual(row["playback_progress"]["sequence"],2)
        self.assertEqual(row["playback_progress"]["position_ms"],5075000)
        paused=self.sample(3).model_copy(update={"state":"paused"})
        await server.ack_music_command("absent",MusicAck(status="applied",progress=paused),self.device)
        self.assertEqual((await self.db.devices.find_one({"id":"device"}))["playback_progress"]["state"],"paused")

    async def test_foreign_track_and_bad_samples_rejected(self):
        await self.db.tracks.update_one({"id":"track"},{"$set":{"customer_id":"other"}})
        with self.assertRaises(HTTPException): await save_progress(server.__dict__,self.device,self.sample())
        base=self.sample().model_dump()
        for fields in ({"position_ms":True},{"position_ms":-1},{"position_ms":13200001},{"duration_ms":None},{"state":"seeking"},{"sequence":-1}):
            with self.subTest(fields=fields),self.assertRaises(ValidationError): ProgressSample(**{**base,**fields})

    async def test_transition_progress_is_bounded_and_tenant_scoped(self):
        await self.db.tracks.insert_one({'id':'foreign','customer_id':'other'})
        base=self.sample().model_dump()
        with self.assertRaises(HTTPException):
            await save_progress(server.__dict__,self.device,ProgressSample(**{**base,'transition':{'phase':'preparing','track_id':'foreign'}}))
        for value in ({'phase':'preparing','bytes_received':True},{'phase':'playing','bytes_received':500*1024*1024+1},{'phase':'preparing','bytes_received':10,'bytes_total':9},{'phase':'guessed'}):
            with self.subTest(value=value),self.assertRaises(ValidationError):ProgressSample(**{**base,'transition':value})

    async def test_poll_claims_once_while_updating_real_position(self):
        await self.db.devices.update_one({"id":"device"},{"$set":{"music_command":{"id":"cmd","status":"pending","expires_at":"2099-01-01T00:00:00+00:00","action":"pause"}}})
        device=await self.db.devices.find_one({"id":"device"})
        rows=await asyncio.gather(*(server.poll_music_progress(self.sample(i),device) for i in range(1,4)))
        self.assertEqual(sum(bool(r["command"]) for r in rows),1)
        self.assertTrue(all(r["progress_supported"] for r in rows))

    async def test_progress_json_body_is_bounded_before_parsing(self):
        import httpx
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),base_url="http://test") as client:
            response=await client.post('/api/player/music-command/poll',content=b'x'*4097,headers={'Content-Type':'application/json'})
        self.assertEqual(response.status_code,413)
        self.assertNotIn('playback_progress',await self.db.devices.find_one({'id':'device'}))
