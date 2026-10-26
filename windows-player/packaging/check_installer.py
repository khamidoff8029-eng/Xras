"""Native test installer acceptance; only the dedicated TEST identity is allowed."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
import time
from contextlib import contextmanager
import winreg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import SingleInstance

STARTUP = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "XRASWindowsPlayer.Package8.Test"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\XRASPlayer.Package8.Test_is1"


@contextmanager
def owned_directory():
    root = Path(tempfile.mkdtemp(prefix="xras-package8-install-")).resolve()
    if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith("xras-package8-install-"):
        raise RuntimeError("Unexpected recursive cleanup target")
    try: yield root
    finally:
        # Inno's uninstaller may finish its cloned process shortly after its
        # parent returns. Retry only cleanup of this exact owned directory.
        deadline = time.monotonic() + 15
        while root.exists():
            try: shutil.rmtree(root)
            except PermissionError:
                if time.monotonic() >= deadline: raise
                time.sleep(0.1)


def registered():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP) as key:
            return winreg.QueryValueEx(key, NAME)[0]
    except FileNotFoundError: return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    metadata = json.loads((build / "build-manifest.json").read_text(encoding="utf-8"))
    if not metadata.get("test_build"): parser.error("Only test installer identity may be installed by this runner")
    installer = build / metadata["installer"]
    import hashlib
    if hashlib.sha256(installer.read_bytes()).hexdigest() != metadata["installer_sha256"]:
        parser.error("Test artifact hash mismatch")
    if registered() is not None: parser.error("Existing test startup entry; refusing to overwrite")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL): pass
    except FileNotFoundError: pass
    else: parser.error("Existing test installation; refusing to overwrite")
    results = {}
    def run(command):
        environment = {name: value for name, value in os.environ.items() if name.upper() in (
            "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATH")}
        environment["LOCALAPPDATA"] = str(root)
        system = os.environ.get("SystemRoot", "C:/Windows")
        environment["PATH"] = system + ";" + system + "/System32"
        return subprocess.run(command, timeout=60, env=environment, creationflags=subprocess.CREATE_NO_WINDOW).returncode
    with owned_directory() as directory:
        root = Path(directory).resolve()
        if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith("xras-package8-install-"):
            raise RuntimeError("Unexpected cleanup target")
        app = root / "Player Install"
        arguments = [str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS",
            "/TASKS=autostart", "/DIR=" + str(app), "/LOG=" + str(root / "install.log")]
        def owned_uninstaller():
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL) as key:
                    value = winreg.QueryValueEx(key, "UninstallString")[0]
            except FileNotFoundError: return None
            candidate = Path(value.strip('"')).resolve()
            import re
            if candidate.parent != app.resolve() or not re.fullmatch(r"unins\d+\.exe", candidate.name):
                raise RuntimeError("Unexpected TEST uninstaller path")
            return candidate
        failed = None
        try:
            mutex = SingleInstance(name=r"Local\XRASWindowsPlayer.Package8.Test")
            try:
                if not mutex.primary: raise RuntimeError("A Player is running; test cannot take the application mutex")
                if run(arguments) == 0: raise AssertionError("Running application installation was not blocked")
                results["running_player_blocks_install"] = "PASS"
            finally: mutex.close()
            install_code = run(arguments)
            results["install_exit_code"] = install_code
            if install_code:
                raise AssertionError("Install failed (exit %d); see install.log" % install_code)
            executable = app / "XRASPlayer.exe"
            uninstaller = owned_uninstaller()
            if not executable.is_file() or uninstaller is None or not uninstaller.is_file(): raise AssertionError("Missing installed files")
            results["install"] = "PASS"
            if registered() != '"' + str(executable) + '" --background': raise AssertionError("Wrong startup command")
            results["autostart_registry"] = "PASS"
            reports = []
            for attempt in (1, 2):
                output = root / ("smoke-%d.json" % attempt)
                if run([str(executable), "--self-test", str(output)]): raise AssertionError("Frozen smoke failed")
                reports.append(json.loads(output.read_text(encoding="utf-8")))
            results["frozen_launch_and_process_restart"] = reports
            before = (root / "synthetic-settings.json").read_bytes()
            if run(arguments): raise AssertionError("Repair/reinstall failed")
            if (root / "synthetic-settings.json").read_bytes() != before: raise AssertionError("Repair lost device data")
            results["repair_reinstall"] = "PASS"
            uninstaller = owned_uninstaller()
            if run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]): raise AssertionError("Uninstall failed")
            if executable.exists() or registered() is not None: raise AssertionError("Uninstall left application/startup")
            if not (root / "synthetic-settings.json").exists(): raise AssertionError("Uninstall removed saved data")
            results["uninstall_and_data_retention"] = "PASS"
            if run(arguments): raise AssertionError("Reinstall after uninstall failed")
            if run([str(executable), "--self-test", str(root / "smoke-3.json")]): raise AssertionError("Reinstalled launch failed")
            results["reinstall_after_uninstall"] = "PASS"
        except Exception as exc:
            failed = exc
            results["failure"] = str(exc)
        finally:
            uninstaller = owned_uninstaller()
            if uninstaller is not None and uninstaller.exists():
                code = run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=" + str(root / "uninstall.log")])
                results["cleanup_uninstall_exit"] = code
                if code: failed = failed or RuntimeError("Owned test uninstall cleanup failed")
            if registered() is not None:
                results["cleanup_registry"] = "FAIL"
                failed = failed or RuntimeError("Owned test startup registry cleanup failed")
                # Roll back only the exact value created by this owned test.
                if registered() == '"' + str(app / "XRASPlayer.exe") + '" --background':
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP, 0, winreg.KEY_SET_VALUE) as key:
                        winreg.DeleteValue(key, NAME)
            for artifact in root.glob("*.json"):
                if artifact.name.startswith("smoke-"): shutil.copy2(artifact, build / artifact.name)
            for artifact in root.glob("*.log"): shutil.copy2(artifact, build / artifact.name)
        (build / "installer-test-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        if failed: raise failed
    print("PASS owned TEST installation/reinstall/restart/uninstall; registry/files cleaned", flush=True)


if __name__ == "__main__": main()
