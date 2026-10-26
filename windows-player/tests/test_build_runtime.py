"""Reject incomplete frozen runtimes before emitting a misleading Setup.exe."""
import importlib.util
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("runtime_build", Path(__file__).resolve().parents[1] / "packaging/build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class BuildRuntimeTests(unittest.TestCase):
    def test_tk_initialization_failure_stops_build(self):
        with patch.object(build.subprocess, "run", return_value=Mock(returncode=1)):
            with self.assertRaisesRegex(RuntimeError, "Tk/Tcl initialization failed"):
                build.check_build_runtime()

    def test_dlls_without_script_libraries_are_not_a_complete_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory)
            internal = app / "_internal"
            internal.mkdir()
            for name in ("_tkinter.pyd", "_ssl.pyd"):
                (internal / name).touch()
            with self.assertRaisesRegex(RuntimeError, "init.tcl"):
                build.check_modern_bundle(app)
            (internal / "_tcl_data").mkdir()
            (internal / "_tcl_data/init.tcl").touch()
            with self.assertRaisesRegex(RuntimeError, "tk.tcl"):
                build.check_modern_bundle(app)
            (internal / "_tk_data").mkdir()
            (internal / "_tk_data/tk.tcl").touch()
            build.check_modern_bundle(app)

    def test_embedded_tcltk_requires_exact_initialized_runtime_dlls(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory)
            internal = app / '_internal'
            internal.mkdir()
            for name in ('_tkinter.pyd', '_ssl.pyd'):
                (internal / name).touch()
            hashes = {}
            for name in ('tcl90.dll', 'tcl9tk90.dll'):
                data = b'synthetic-' + name.encode()
                (internal / name).write_bytes(data)
                hashes[name] = hashlib.sha256(data).hexdigest()
            inventory = {'embedded_libraries': hashes}
            build.check_modern_bundle(app, inventory)
            (internal / 'tcl90.dll').write_bytes(b'wrong-runtime')
            with self.assertRaisesRegex(RuntimeError, 'DLL mismatch'):
                build.check_modern_bundle(app, inventory)
