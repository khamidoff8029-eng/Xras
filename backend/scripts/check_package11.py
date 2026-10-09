"""Run isolated regressions with dotenv disabled and real-Mongo opt-ins removed."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for name in list(os.environ):
    if name.startswith("XRAS_TEST_"):
        os.environ.pop(name)
os.environ.update({"XRAS_ENV": "test", "MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "package11_isolated",
                   "JWT_SECRET": "synthetic-package11-signing-key-only", "EMERGENT_LLM_KEY": "synthetic-only"})
modules = [
    "test_package11_performance", "test_role_tenant", "test_audio_authorization", "test_player_active_scope",
    "test_patch_updates", "test_reference_integrity", "test_customer_deletion_atomicity",
    "test_package1_regressions", "test_package2_regressions", "test_package3_relationships",
    "test_package3_storage_performance", "test_package4_regressions", "test_package6_broadcast",
    "test_package7_controls", "test_package8_installation", "test_package9_network",
]
with patch.object(dotenv, "load_dotenv", return_value=False):
    suite = unittest.defaultTestLoader.loadTestsFromNames(["tests." + name for name in modules])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
sys.exit(not result.wasSuccessful())
