"""Distinguish tenant/format validation from storage authentication failures."""
import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import requests
from tests.audit_support import Database, server, wav_bytes


class TrackUploadDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.db.raw.customers.insert_one({"id": "customer"})
        patcher = patch.object(server, "db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = {"role": "xras"}
        server.app.dependency_overrides[server.get_current_user] = lambda: self.user
        self.addCleanup(server.app.dependency_overrides.clear)

    def upload(self, customer=None, data=None):
        boundary = "test-upload-boundary"
        body = b""
        if customer:
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="customer_id"\r\n\r\n{customer}\r\n'.encode()
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="test.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
        body += wav_bytes() if data is None else data
        body += f"\r\n--{boundary}--\r\n".encode()

        async def request():
            messages = []
            async def receive():
                return {"type": "http.request", "body": body, "more_body": False}
            async def send(message):
                messages.append(message)
            try:
                await server.app({
                    "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                    "scheme": "http", "path": "/api/tracks/upload", "query_string": b"", "root_path": "",
                    "headers": [(b"content-type", f"multipart/form-data; boundary={boundary}".encode())],
                    "client": ("127.0.0.1", 1), "server": ("test", 80),
                }, receive, send)
            except requests.HTTPError:
                pass  # ServerErrorMiddleware sends 500 and then rethrows for logging.
            status = next(m["status"] for m in messages if m["type"] == "http.response.start")
            text = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body").decode()
            return SimpleNamespace(status_code=status, text=text, json=lambda: json.loads(text))
        return asyncio.run(request())

    def test_xras_missing_customer_400_before_storage(self):
        with patch.object(server, "put_object") as storage:
            response = self.upload()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "customer_id zorunludur")
        storage.assert_not_called()

    def test_invalid_wav_400_before_storage(self):
        with patch.object(server, "put_object") as storage:
            response = self.upload("customer", b"invalid")
        self.assertEqual(response.status_code, 400)
        storage.assert_not_called()

    def test_storage_init_401_produces_500_not_validation_400(self):
        response = requests.Response()
        from io import BytesIO
        response.raw = BytesIO(b"")
        response.status_code = 401
        response.url = "https://storage.example/init"
        with patch.object(server, "storage_key", None), patch.object(server.requests, "post", return_value=response) as init:
            result = self.upload("customer")
        self.assertEqual(result.status_code, 500)
        init.assert_called_once()
        self.assertEqual(self.db.raw.tracks.count_documents({}), 0)
        self.assertEqual(self.db.raw.files.count_documents({}), 0)

    def test_valid_wav_xras_selected_customer_and_manager_scope(self):
        for user, supplied in (({"role": "xras"}, "customer"),
                               ({"role": "manager", "customer_id": "customer"}, "other")):
            self.user = user
            with patch.object(server, "put_object", side_effect=lambda path, data, mime: {"path": path, "size": len(data)}):
                response = self.upload(supplied)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["customer_id"], "customer")
            self.assertTrue(response.json()["has_file"])


if __name__ == "__main__":
    unittest.main()
