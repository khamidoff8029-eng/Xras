"""Large-track validation uses seekable files, never a whole-file bytes buffer."""
import asyncio
from io import BytesIO
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException, UploadFile
from mutagen.id3 import ID3, TIT2, TPE1
from audio_file_validation import BoundedAudioFile, inspect_file
from tests.audit_support import Database, server


def wav_file(file, size):
    file.write(struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', size - 8, b'WAVE', b'fmt ', 16,
                           1, 1, 22050, 44100, 2, 16, b'data', size - 44))
    file.truncate(size)
    file.seek(0)


class LargeAudioTests(unittest.TestCase):
    def test_large_upload_concurrency_is_bounded_and_cancellation_releases_slot(self):
        from production import UploadLimitMiddleware
        async def run():
            entered, release = asyncio.Event(), asyncio.Event()
            async def application(scope, receive, send):
                entered.set()
                await release.wait()
            middleware = UploadLimitMiddleware(application)
            scope = {'type': 'http', 'path': '/api/tracks/upload', 'headers': [
                (b'content-type', b'multipart/form-data; boundary=test'),
                (b'content-length', str(30 * 1024 * 1024).encode())]}
            async def receive(): return {'type': 'http.request', 'body': b'', 'more_body': False}
            messages = []
            async def send(message): messages.append(message)
            first = asyncio.create_task(middleware(scope.copy(), receive, send))
            await entered.wait()
            await middleware(scope.copy(), receive, send)
            self.assertEqual(messages[0]['status'], 429)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError): await first
            self.assertEqual(middleware.active_large_uploads, 0)
        asyncio.run(run())

    def test_disconnected_multipart_closes_partial_spooled_file(self):
        async def run():
            files, messages = [], []
            factory = tempfile.SpooledTemporaryFile
            def spool(*args, **kwargs):
                file = factory(*args, **kwargs); files.append(file); return file
            chunks = iter([{'type': 'http.request', 'more_body': True,
                'body': b'--test\r\nContent-Disposition: form-data; name="file"; filename="test.wav"\r\nContent-Type: audio/wav\r\n\r\n' + b'x' * 1024},
                {'type': 'http.disconnect'}])
            async def receive(): return next(chunks)
            async def send(message): messages.append(message)
            with patch('starlette.formparsers.SpooledTemporaryFile', side_effect=spool):
                await server.app({'type':'http','asgi':{'version':'3.0','spec_version':'2.4'},'http_version':'1.1',
                    'method':'POST','scheme':'http','path':'/api/tracks/upload','query_string':b'',
                    'headers':[(b'content-type',b'multipart/form-data; boundary=test')],
                    'client':('127.0.0.1',1),'server':('test',80)},receive,send)
            self.assertEqual(messages[0]['status'], 400)
            self.assertTrue(files and all(file.closed for file in files))
        asyncio.run(run())

    def test_three_hour_wav_duration_without_reading_frames(self):
        with tempfile.TemporaryFile() as audio:
            size = 44 + 3 * 3600 * 44100
            wav_file(audio, size)
            metadata = inspect_file(audio, 'three_hours.wav', 'wav', size)
            self.assertEqual(metadata['duration'], '3:00:00')
            self.assertEqual(metadata['duration_seconds'], 10800)
            self.assertEqual(audio.tell(), 0)

    def test_truncated_large_wav_is_rejected(self):
        with tempfile.TemporaryFile() as audio:
            wav_file(audio, 28 * 1024 * 1024)
            with self.assertRaises(ValueError):
                inspect_file(audio, 'truncated.wav', 'wav', 26 * 1024 * 1024)

    def test_parser_cannot_request_unbounded_or_large_allocations(self):
        for size in (-1, 2 * 1024 * 1024):
            with self.subTest(size=size), self.assertRaises(ValueError):
                BoundedAudioFile(BytesIO(b'a' * (2 * 1024 * 1024))).read(size)

    def test_mp3_optional_tags_and_duration_are_preserved(self):
        with tempfile.TemporaryFile() as audio:
            tags = ID3()
            tags.add(TIT2(encoding=3, text='Large Track'))
            tags.add(TPE1(encoding=3, text='Synthetic Artist'))
            tags.save(audio, padding=lambda info: 0)
            audio.write((Path(__file__).parent / 'fixtures/silence.mp3').read_bytes())
            audio.truncate(26 * 1024 * 1024)
            audio.seek(0)
            result = inspect_file(audio, 'fallback.mp3', 'mp3', 26 * 1024 * 1024)
            self.assertEqual(result['title'], 'Large Track')
            self.assertEqual(result['artist'], 'Synthetic Artist')
            self.assertGreater(result['duration_seconds'], 0)

    def test_large_upload_records_metadata_and_checks_storage_size(self):
        async def run():
            database = Database()
            await database.customers.insert_one({'id': 'own', 'active': True})
            with tempfile.TemporaryFile() as audio:
                size = 26 * 1024 * 1024
                wav_file(audio, size)
                uploaded = UploadFile(audio, filename='long.wav')
                def store(path, source, content_type, count):
                    self.assertIs(source, audio)
                    self.assertEqual(count, size)
                    return {'path': path, 'size': count}
                with patch.object(server, 'db', database), patch.object(server, 'put_object_stream', side_effect=store):
                    result = await server.save_audio_upload(uploaded, 'own', 'track', 'track')
                    self.assertGreater(result['detected_metadata']['duration_seconds'], 600)
                with patch.object(server, 'db', database), patch.object(server, 'put_object_stream',
                        side_effect=lambda path, *args: {'path': path, 'size': 1}):
                    with self.assertRaises(HTTPException) as error:
                        await server.save_audio_upload(uploaded, 'own', 'track', 'bad')
                    self.assertEqual(error.exception.status_code, 502)
        asyncio.run(run())

    def test_music_and_announcement_boundaries_remain_distinct(self):
        self.assertEqual(server.MAX_TRACK_BYTES, 500 * 1024 * 1024)
        self.assertEqual(server.MAX_AUDIO_BYTES, 25 * 1024 * 1024)
        with tempfile.TemporaryFile() as audio:
            wav_file(audio, 26 * 1024 * 1024)
            with self.assertRaises(HTTPException):
                asyncio.run(server.inspect_audio_upload(UploadFile(audio, filename='announcement.wav')))

    def test_stream_retry_rewinds_and_closes_each_response(self):
        from unittest.mock import MagicMock
        audio = BytesIO(b'synthetic')
        responses = [MagicMock(status_code=404), MagicMock(status_code=200)]
        for response in responses: response.__enter__.return_value = response
        responses[1].json.return_value = {'path': 'xras/audio/own/test.wav', 'size': 9}
        positions = []
        def put(*args, **kwargs):
            positions.append(kwargs['data'].tell())
            kwargs['data'].read(4)
            return responses[len(positions) - 1]
        with patch.object(server, 'init_storage', return_value='synthetic'), patch.object(server.requests, 'put', side_effect=put):
            server.put_object_stream('xras/audio/own/test.wav', audio, 'audio/wav', 9)
        self.assertEqual(positions, [0, 0])
        for response in responses: response.__exit__.assert_called_once()
