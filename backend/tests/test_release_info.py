import unittest
from unittest.mock import patch
from release_info import VERSION, release_identity
from tests.audit_support import server


class ReleaseIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_identity_matches_api_and_never_exposes_invalid_env(self):
        self.assertEqual(VERSION, "0.14.2")
        self.assertEqual(server.app.version, VERSION)
        for value, expected in (("a"*40, "a"*40), ("synthetic-private-value", None), ("", None)):
            with patch.dict("os.environ", {"RENDER_GIT_COMMIT": value}):
                self.assertEqual(release_identity(), {"version": VERSION, "git_commit": expected})
                self.assertEqual(await server.public_release(), release_identity())
                self.assertEqual((await server.root())["version"], VERSION)
