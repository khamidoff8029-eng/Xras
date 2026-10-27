"""Same album contracts on an explicitly owned local replica set, plus a write race."""
import asyncio,os,unittest,uuid
from urllib.parse import urlsplit
from motor.motor_asyncio import AsyncIOMotorClient
from fastapi import HTTPException
from tests.test_albums_progress import AlbumContracts
from tests.audit_support import server


class AlbumMongoTests(AlbumContracts,unittest.IsolatedAsyncioTestCase):
    async def make_database(self):
        uri=os.environ.get('XRAS_TEST_MONGO_URL','');parts=urlsplit(uri)
        if parts.scheme!='mongodb' or parts.hostname!='127.0.0.1' or parts.username or parts.password or ',' in parts.netloc:
            self.skipTest('Explicitly owned loopback replica set required')
        client=AsyncIOMotorClient(uri,serverSelectionTimeoutMS=3000)
        name='xras_album_test_'+uuid.uuid4().hex;database=client[name]
        async def cleanup(): await client.drop_database(name);client.close()
        self.addAsyncCleanup(cleanup)
        for collection in ('customers','albums','tracks','playlists','devices','branches'):
            await database[collection].create_index('id',unique=True)
        return database

    async def test_upload_attach_vs_album_delete_never_leaves_dangling_reference(self):
        results=await asyncio.gather(server.insert_customer_document('tracks',{'id':'late','title':'Late','customer_id':'own','album_id':self.album['id']}),
            server.delete_album(self.album['id'],self.user),return_exceptions=True)
        self.assertFalse(any(isinstance(r,Exception) and not isinstance(r,HTTPException) for r in results),results)
        self.assertEqual(await self.db.albums.count_documents({}),0)
        self.assertEqual(await self.db.tracks.count_documents({'album_id':self.album['id']}),0)
