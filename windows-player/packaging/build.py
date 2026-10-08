"""Allowlisted, isolated frozen build. Never reads dotenv or copies user settings."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from release import VERSION

SOURCES = ("bootstrap.py", "player.py", "ui.py", "desktop.py", "playback.py",
    "announcements.py", "emergency.py", "speech.py", "delivery_journal.py",
    "errors.py", "compatibility.py", "release.py", "updates.py", "frozen_smoke.py")


def validate_profile(profile, python=None, windows=None, packager=None):
    python = python or sys.version_info[:3]
    windows = windows or tuple(sys.getwindowsversion()[:2])
    packager = packager or importlib.metadata.version("pyinstaller")
    if profile == "legacy":
        if tuple(python) != (3, 8, 10) or windows != (6, 1) or packager != "5.13.2":
            raise RuntimeError("Legacy candidate requires Windows 7 SP1, CPython 3.8.10 and PyInstaller 5.13.2")
    elif windows < (10, 0) or python[:2] < (3, 12) or packager != "6.22.3":
        raise RuntimeError("Modern build requires Windows 10/11, Python >=3.12 and PyInstaller 6.22.3")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, choices=("modern", "legacy"))
    parser.add_argument("--iscc", type=Path)
    parser.add_argument("--production", action="store_true", help="Build stable installer identity; signing is still required separately")
    parser.add_argument("--build-id", default=datetime.now(timezone.utc).strftime("build-%Y%m%dT%H%M%SZ"))
    args = parser.parse_args()
    if os.name != "nt": parser.error("Windows build host required")
    validate_profile(args.profile)
    if args.profile == "legacy" and sys.getwindowsversion().service_pack_major < 1:
        parser.error("Windows 7 SP1 required")
    arch = "x64" if struct.calcsize("P") == 8 else "x86"
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.build_id): parser.error("Invalid build id")
    target = ROOT.parent / "dist" / "package8" / (args.profile + "-" + arch) / VERSION / args.build_id
    if target.exists(): parser.error("Output already exists; choose a new version or archive the existing artifact manually")
    target.mkdir(parents=True)
    environment = {name: value for name, value in os.environ.items() if name.upper() in (
        "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATH")}
    environment["PYINSTALLER_CONFIG_DIR"] = str(ROOT.parent / ".cache" / "package8-pyinstaller")
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(prefix="xras-package8-build-") as directory:
        stage = Path(directory)
        for name in SOURCES:
            content = (ROOT / name).read_bytes()
            if name == "release.py" and not args.production:
                content += b"\nTEST_BUILD = True\n"
            digest.update(name.encode() + b"\0" + content)
            (stage / name).write_bytes(content)
        numbers = tuple(int(part) for part in VERSION.split(".")) + (0,)
        (stage / "version.txt").write_text("VSVersionInfo(ffi=FixedFileInfo(filevers=%r, prodvers=%r, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)), kids=[StringFileInfo([StringTable('040904B0', [StringStruct('CompanyName','XRAS'), StringStruct('FileDescription','XRAS Windows Player'), StringStruct('FileVersion','%s'), StringStruct('ProductName','XRAS Player'), StringStruct('ProductVersion','%s')])]), VarFileInfo([VarStruct('Translation',[1033,1200])])])" % (numbers, numbers, VERSION, VERSION), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
            "--noupx", "--name", "XRASPlayer", "--version-file", str(stage / "version.txt"),
            "--distpath", str(target), "--workpath", str(stage / "work"), "--specpath", str(stage),
            "--paths", str(stage), str(stage / "bootstrap.py")], cwd=stage, env=environment, check=True)
    app = target / "XRASPlayer"
    # User-facing payload must not contain Python source, dotenv, or settings.
    for path in app.rglob("*"):
        if path.is_file() and (path.suffix.lower() == ".py" or path.name.lower().startswith(".env") or path.name in ("settings.json", "state.bin")):
            raise RuntimeError("Forbidden file in payload: " + path.name)
    files = {p.relative_to(target).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in app.rglob("*") if p.is_file()}
    metadata = {"version": VERSION, "profile": args.profile, "architecture": arch,
        "python": platform.python_version(), "host": platform.platform(), "pyinstaller": importlib.metadata.version("pyinstaller"),
        "source_sha256": digest.hexdigest(), "files": files, "signed": False,
        "test_build": not args.production, "created_at": datetime.now(timezone.utc).isoformat()}
    if args.iscc:
        compiler = args.iscc.resolve()
        if not compiler.is_file(): parser.error("Inno compiler unavailable")
        command = [str(compiler), "/Q", "/DAppVersion=" + VERSION, "/DProfile=" + args.profile,
            "/DArchitecture=" + arch, "/DPayload=" + str(app), "/DOutputDir=" + str(target)]
        if not args.production: command.append("/DTestBuild=1")
        subprocess.run(command + [str(ROOT / "packaging" / "XRASPlayer.iss")], check=True)
        installer = next(target.glob("XRASPlayer-Setup-*.exe"))
        metadata["installer"] = installer.name
        metadata["installer_sha256"] = hashlib.sha256(installer.read_bytes()).hexdigest()
    (target / "build-manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print("PASS build: " + str(target).encode("ascii", "backslashreplace").decode("ascii"), flush=True)


if __name__ == "__main__": main()
