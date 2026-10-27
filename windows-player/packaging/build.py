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
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from release import VERSION
sys.path.insert(0, str(Path(__file__).resolve().parent))
from distribution import legacy_evidence, payload_files, source_digest, signed_file

SOURCES = ("bootstrap.py", "player.py", "ui.py", "desktop.py", "playback.py",
    "announcements.py", "emergency.py", "speech.py", "delivery_journal.py",
    "errors.py", "compatibility.py", "release.py", "updates.py", "frozen_smoke.py", "program.py", "preparation.py", "mci_worker.py")


def validate_profile(profile, python=None, windows=None, packager=None):
    python = python or sys.version_info[:3]
    windows = windows or tuple(sys.getwindowsversion()[:2])
    if profile == "legacy":
        raise RuntimeError("PyInstaller is not an approved Windows 7 build method; import the Nuitka Commercial legacy build")
    packager = packager or importlib.metadata.version("pyinstaller")
    if windows < (10, 0) or python[:2] < (3, 12) or packager != "6.22.3":
        raise RuntimeError("Modern build requires Windows 10/11, Python >=3.12 and PyInstaller 6.22.3")


def check_build_runtime():
    """Test the actual interpreter's Tk data, not just importable extension DLLs."""
    program = (
        "import json,ssl,tkinter; root=tkinter.Tk(); root.withdraw(); "
        "print(json.dumps({'tcl':root.tk.call('info','patchlevel'),"
        "'tk':root.tk.call('package','require','Tk'),'openssl':ssl.OPENSSL_VERSION,"
        "'tcl_library':root.tk.call('info','library'),'tk_library':root.tk.eval('set tk_library')})); "
        "root.destroy()"
    )
    result = subprocess.run([sys.executable, "-I", "-c", program],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError("Build host Tk/Tcl initialization failed. Check the full Python Tcl/Tk "
                           "installation and Windows user/sandbox access before packaging. "
                           "No installer was built.")
    inventory = json.loads(result.stdout)
    # Official Tcl/Tk 9 Windows DLLs can carry their script libraries in zipfs.
    # Bind this exception to the exact DLLs used by the initialized build runtime.
    if all(str(inventory[name]).startswith('//zipfs:/') for name in ('tcl_library', 'tk_library')):
        inventory['embedded_libraries'] = {
            name: hashlib.sha256((Path(sys.base_prefix) / 'DLLs' / name).read_bytes()).hexdigest()
            for name in ('tcl90.dll', 'tcl9tk90.dll')}
    return inventory


def check_modern_bundle(app, inventory=None):
    internal = app / "_internal"
    required = ["_tkinter.pyd", "_ssl.pyd"]
    embedded = (inventory or {}).get('embedded_libraries')
    if embedded:
        if set(embedded) != {'tcl90.dll', 'tcl9tk90.dll'}:
            raise RuntimeError('Unexpected embedded Tcl/Tk runtime')
        for name, expected in embedded.items():
            path = internal / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise RuntimeError('Embedded Tcl/Tk DLL mismatch: ' + name)
    else:
        required += ["_tcl_data/init.tcl", "_tk_data/tk.tcl"]
    for name in required:
        if not (internal / name).is_file():
            raise RuntimeError("Frozen runtime is incomplete: " + name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, choices=("modern", "legacy"))
    parser.add_argument("--iscc", type=Path)
    parser.add_argument("--production", action="store_true", help="Stable installer identity; production packaging requires signing")
    parser.add_argument("--build-id", default=datetime.now(timezone.utc).strftime("build-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--legacy-build", type=Path, help="Vendor legacy standalone payload and legacy-build.json")
    parser.add_argument("--prepare-legacy", action="store_true", help="Prepare private allowlisted input for the vendor build")
    parser.add_argument("--architecture", choices=("x86", "x64"))
    parser.add_argument("--signtool", type=Path)
    parser.add_argument("--signer-thumbprint")
    parser.add_argument("--timestamp-url")
    args = parser.parse_args()
    if os.name != "nt": parser.error("Windows build host required")
    arch = "x64" if struct.calcsize("P") == 8 else "x86"
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.build_id): parser.error("Invalid build id")
    if args.prepare_legacy:
        if args.profile != "legacy" or args.legacy_build:
            parser.error("Legacy source preparation cannot import an artifact")
        arch = args.architecture or arch
        target = ROOT.parent / ".cache" / "player-legacy-input" / VERSION / (arch + "-" + args.build_id)
        if target.exists(): parser.error("Legacy build input already exists")
        target.mkdir(parents=True)
        for name in SOURCES:
            content = (ROOT / name).read_bytes()
            if name == "release.py" and not args.production: content += b"\nTEST_BUILD = True\n"
            (target / name).write_bytes(content)
        (target / "build-input.json").write_text(json.dumps({"schema": 1, "version": VERSION,
            "architecture": arch, "test_build": not args.production, "target_windows": "7sp1",
            "source_sha256": source_digest(ROOT, SOURCES, not args.production), "sources": SOURCES,
            "entrypoint": "bootstrap.py", "required_builder": "nuitka-commercial-legacy"}, indent=2), encoding="utf-8")
        print("PREPARED private vendor input; not a distributable Player: " + str(target).encode("ascii", "backslashreplace").decode("ascii"))
        return
    evidence = None
    runtime_inventory = None
    if args.profile == "legacy":
        if not args.legacy_build: parser.error("Nuitka Commercial legacy build access/output is required; no Win7 compatibility is assumed")
        evidence, legacy_app = legacy_evidence(args.legacy_build, VERSION,
            source_digest(ROOT, SOURCES, not args.production), not args.production)
        arch = evidence["architecture"]
        if args.architecture and args.architecture != arch: parser.error("Legacy architecture mismatch")
    else:
        if args.legacy_build: parser.error("Legacy output cannot be labeled modern")
        validate_profile(args.profile)
        if args.architecture and args.architecture != arch: parser.error("Modern architecture must match the build Python")
        runtime_inventory = check_build_runtime()
    signing = (args.signtool, args.signer_thumbprint, args.timestamp_url)
    if any(signing) and not all(signing): parser.error("SignTool, publisher thumbprint and HTTPS timestamp URL are required together")
    if args.production and (not all(signing) or not args.iscc):
        parser.error("Production installer requires signing; use a TEST build when no certificate is available")
    if all(signing):
        timestamp = urlsplit(args.timestamp_url)
        if (not re.fullmatch(r"[a-fA-F0-9]{40}", args.signer_thumbprint) or not args.signtool.is_file()
                or timestamp.scheme != "https" or not timestamp.hostname or timestamp.username
                or timestamp.password or timestamp.query or timestamp.fragment
                or not re.fullmatch(r"https://[A-Za-z0-9./:_-]+", args.timestamp_url)):
            parser.error("Invalid signing configuration")
    target = ROOT.parent / "dist" / "player" / (args.profile + "-" + arch) / VERSION / args.build_id
    if target.exists(): parser.error("Output already exists; choose a new version or archive the existing artifact manually")
    target.mkdir(parents=True)
    environment = {name: value for name, value in os.environ.items() if name.upper() in (
        "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATH")}
    environment["PYINSTALLER_CONFIG_DIR"] = str(ROOT.parent / ".cache" / "package8-pyinstaller")
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(prefix="xras-player-build-") as directory:
        stage = Path(directory)
        for name in SOURCES:
            content = (ROOT / name).read_bytes()
            if name == "release.py" and not args.production:
                content += b"\nTEST_BUILD = True\n"
            digest.update(name.encode() + b"\0" + content)
            (stage / name).write_bytes(content)
        numbers = tuple(int(part) for part in VERSION.split(".")) + (0,)
        (stage / "version.txt").write_text("VSVersionInfo(ffi=FixedFileInfo(filevers=%r, prodvers=%r, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)), kids=[StringFileInfo([StringTable('040904B0', [StringStruct('CompanyName','XRAS'), StringStruct('FileDescription','XRAS Windows Player'), StringStruct('FileVersion','%s'), StringStruct('ProductName','XRAS Player'), StringStruct('ProductVersion','%s')])]), VarFileInfo([VarStruct('Translation',[1033,1200])])])" % (numbers, numbers, VERSION, VERSION), encoding="utf-8")
        if evidence:
            shutil.copytree(legacy_app, target / "XRASPlayer")
        else:
            subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
                "--noupx", "--name", "XRASPlayer", "--version-file", str(stage / "version.txt"),
                "--distpath", str(target), "--workpath", str(stage / "work"), "--specpath", str(stage),
                "--paths", str(stage), str(stage / "bootstrap.py")], cwd=stage, env=environment, check=True)
    app = target / "XRASPlayer"
    payload_files(app)
    if not evidence:
        check_modern_bundle(app, runtime_inventory)
    sign_command = None
    if all(signing):
        sign_command = [str(args.signtool.resolve()), "sign", "/sha1", args.signer_thumbprint,
                        "/fd", "SHA256", "/tr", args.timestamp_url, "/td", "SHA256"]
        subprocess.run(sign_command + [str(app / "XRASPlayer.exe")], check=True)
        signed_file(app / "XRASPlayer.exe", args.signer_thumbprint)
    files = {"XRASPlayer/" + name: sha for name, sha in payload_files(app).items()}
    metadata = {"version": VERSION, "profile": args.profile, "architecture": arch,
        "python": evidence["python"] if evidence else platform.python_version(), "host": platform.platform(),
        "builder": "nuitka-commercial-legacy" if evidence else "pyinstaller",
        "pyinstaller": None if evidence else importlib.metadata.version("pyinstaller"),
        "source_sha256": digest.hexdigest(), "files": files, "signed": False,
        "test_build": not args.production, "created_at": datetime.now(timezone.utc).isoformat()}
    metadata["target_windows"] = "7sp1" if evidence else "10/11"
    metadata["device_acceptance"] = "pending"
    if runtime_inventory:
        metadata["runtime_inventory"] = runtime_inventory
    if evidence: metadata["container_digest"] = evidence["container_digest"]
    if args.iscc:
        compiler = args.iscc.resolve()
        if not compiler.is_file(): parser.error("Inno compiler unavailable")
        command = [str(compiler), "/Q", "/DAppVersion=" + VERSION, "/DProfile=" + args.profile,
            "/DArchitecture=" + arch, "/DPayload=" + str(app), "/DOutputDir=" + str(target)]
        if not args.production: command.append("/DTestBuild=1")
        if sign_command:
            inno_sign = subprocess.list2cmdline(sign_command).replace('"', '$q')
            command.extend(["/DSigningEnabled=1", "/Sxras=" + inno_sign + " $f"])
        subprocess.run(command + [str(ROOT / "packaging" / "XRASPlayer.iss")], check=True)
        installer = next(target.glob("XRASPlayer-Setup-*.exe"))
        metadata["installer"] = installer.name
        metadata["installer_sha256"] = hashlib.sha256(installer.read_bytes()).hexdigest()
        if sign_command:
            signed_file(installer, args.signer_thumbprint)
            metadata["signed"] = True
            metadata["signer_thumbprint"] = args.signer_thumbprint.upper()
    (target / "build-manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print("BUILD COMPLETE (device acceptance pending): " + str(target).encode("ascii", "backslashreplace").decode("ascii"), flush=True)


if __name__ == "__main__": main()
