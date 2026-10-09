"""Actual ASGI middleware, synthetic production config, no startup/DB/storage."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx
from production import validate_config

FRONTEND = "https://xras-1.onrender.com"
ENV = {"XRAS_ENV": "production", "MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "isolated_cors",
       "JWT_SECRET": "synthetic-cors-signing-key-at-least-32-bytes", "EMERGENT_LLM_KEY": "synthetic-only",
       "CORS_ORIGINS": FRONTEND}


def load_server(env):
    with patch.dict(os.environ, env, clear=False), patch("dotenv.load_dotenv", return_value=False):
        spec = importlib.util.spec_from_file_location("cors_test_server", Path(__file__).resolve().parents[1] / "server.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class ConfigTests(unittest.TestCase):
    def test_production_requires_explicit_https_allowlist(self):
        for origins in ("", "*", "null", "https://*.onrender.com", "http://xras-1.onrender.com",
                        "https://xras-1.onrender.com/path", "https://xras-1.onrender.com?query=1",
                        "https://user:synthetic@xras-1.onrender.com", FRONTEND + ",*"):
            with self.subTest(origins=origins), self.assertRaises(RuntimeError):
                validate_config({**ENV, "CORS_ORIGINS": origins})
        self.assertEqual(validate_config({**ENV, "CORS_ORIGINS": FRONTEND + "/"})["cors"], [FRONTEND])

    def test_render_defaults_to_production(self):
        env = {**ENV, "RENDER": "true"}
        env.pop("XRAS_ENV")
        self.assertTrue(validate_config(env)["production"])

    def test_development_defaults_are_preserved(self):
        config = validate_config({"XRAS_ENV": "development", "MONGO_URL": ENV["MONGO_URL"], "DB_NAME": ENV["DB_NAME"]})
        self.assertEqual(config["cors"], ["http://localhost:3000", "http://127.0.0.1:3000"])


class CorsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        env_patch = patch.dict(os.environ, ENV)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.server = load_server(ENV)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.server.app), base_url="https://backend.example.invalid")

    async def asyncTearDown(self):
        await self.client.aclose()
        self.server.client.close()

    async def preflight(self, origin, method="GET", headers="authorization"):
        return await self.client.options("/api/auth/me", headers={"Origin": origin,
            "Access-Control-Request-Method": method, "Access-Control-Request-Headers": headers})

    async def test_allowed_origin_and_bearer_preflight(self):
        for method in ("GET", "POST", "PATCH", "DELETE"):
            response = await self.preflight(FRONTEND, method, "authorization,content-type")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["access-control-allow-origin"], FRONTEND)
            self.assertIn("Origin", response.headers["vary"])
            self.assertIn(method, response.headers["access-control-allow-methods"])
            self.assertIn("authorization", response.headers["access-control-allow-headers"])
            self.assertNotIn("access-control-allow-credentials", response.headers)

    async def test_foreign_origins_receive_no_cors_permission(self):
        for origin in ("https://untrusted.example.invalid", "https://xras-1.onrender.com.evil.example.invalid",
                       "https://sub.xras-1.onrender.com", "https://xras-1.onrender.com:444", "null", "http://xras-1.onrender.com"):
            with self.subTest(origin=origin):
                response = await self.preflight(origin)
                self.assertEqual(response.status_code, 400)
                self.assertNotIn("access-control-allow-origin", response.headers)
                self.assertNotIn("access-control-allow-credentials", response.headers)
                response = await self.client.get("/api/health/live", headers={"Origin": origin})
                self.assertEqual(response.status_code, 200)  # CORS is not an API firewall.
                self.assertNotIn("access-control-allow-origin", response.headers)

    async def test_allowed_origin_is_not_authentication(self):
        for path in ("/api/auth/me", "/api/customers", "/api/branches", "/api/devices", "/api/tracks", "/api/playlists"):
            response = await self.client.get(path, headers={"Origin": FRONTEND})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["access-control-allow-origin"], FRONTEND)
            self.assertNotIn("access-control-allow-credentials", response.headers)

    async def test_invalid_bearer_is_rejected_without_database_access(self):
        response = await self.client.get("/api/auth/me", headers={"Origin": FRONTEND, "Authorization": "Bearer invalid-synthetic-token"})
        self.assertEqual(response.status_code, 401)

    async def test_native_requests_need_no_origin(self):
        response = await self.client.get("/api/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("access-control-allow-origin", response.headers)
        response = await self.client.get("/api/player/config")
        self.assertEqual(response.status_code, 401)

    async def test_device_and_range_headers_and_pagination_exposure(self):
        response = await self.preflight(FRONTEND, headers="x-device-key,range")
        self.assertEqual(response.status_code, 200)
        response = await self.client.get("/api/health/live", headers={"Origin": FRONTEND})
        for header in ("X-Total-Count", "X-Has-More", "X-Next-Offset"):
            self.assertIn(header, response.headers["access-control-expose-headers"])

    async def test_development_preflight(self):
        module = load_server({**ENV, "XRAS_ENV": "development", "CORS_ORIGINS": ""})
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=module.app), base_url="http://test") as client:
                for origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
                    response = await client.options("/api/auth/me", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                                                          "Access-Control-Request-Headers": "authorization,content-type"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["access-control-allow-origin"], origin)
        finally:
            module.client.close()
