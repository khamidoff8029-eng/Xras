"""Distribution evidence and publication gates. Never reads user settings."""
import hashlib
import json
from pathlib import Path
import re
import struct
from urllib.parse import urlsplit

from updates import read_signature, version_tuple


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def source_digest(root, sources, test_build):
    result = hashlib.sha256()
    for name in sources:
        content = (Path(root) / name).read_bytes()
        if name == "release.py" and test_build:
            content += b"\nTEST_BUILD = True\n"
        result.update(name.encode() + b"\0" + content)
    return result.hexdigest()


def public_url(value):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.fragment or any(c in value for c in ('"', '\n', '\r'))):
        raise ValueError("Public HTTPS URL required")
    return value


def payload_files(root):
    root = Path(root).resolve()
    forbidden = {"settings.json", "state.bin", "atlas-backup.yaml"}
    files = {}
    for path in root.rglob("*"):
        try:
            path.resolve().relative_to(root)
        except ValueError:
            raise ValueError("Payload links are not allowed")
        if path.is_symlink():
            raise ValueError("Payload links are not allowed")
        if not path.is_file():
            continue
        name = path.name.lower()
        if (path.suffix.lower() in (".py", ".pyw", ".pfx", ".p12", ".key", ".jks", ".log", ".c", ".cpp")
                or name.startswith(".env") or name.endswith(".env") or ".env." in name
                or name in forbidden or name in ("credentials.json", "token.json")
                or (name.startswith("deliveries-") and name.endswith(".bin"))
                or any(part.lower() in (".cache", ".git", "scratch") for part in path.relative_to(root).parts)):
            raise ValueError("Source or private data in payload: " + path.name)
        files[path.relative_to(root).as_posix()] = digest(path)
    if not files:
        raise ValueError("Empty payload")
    return files


def pe_target(path):
    with Path(path).open("rb") as stream:
        head = stream.read(64)
        if len(head) != 64 or head[:2] != b"MZ":
            raise ValueError("PE executable required")
        stream.seek(struct.unpack_from("<I", head, 60)[0])
        header = stream.read(96)
    if len(header) < 96 or header[:4] != b"PE\0\0":
        raise ValueError("Invalid PE executable")
    machine = struct.unpack_from("<H", header, 4)[0]
    if machine not in (0x14c, 0x8664):
        raise ValueError("Only x86/x64 is supported")
    return ("x86" if machine == 0x14c else "x64",
            struct.unpack_from("<HH", header, 24 + 48))


def legacy_evidence(build, version, expected_source_hash, test_build):
    """Operator evidence is not vendor authentication or a Win7 test PASS."""
    build = Path(build).resolve()
    evidence = json.loads((build / "legacy-build.json").read_text(encoding="utf-8"))
    if (evidence.get("schema") != 1 or evidence.get("builder") != "nuitka-commercial-legacy"
            or evidence.get("target_windows") != "7sp1" or evidence.get("version") != version
            or evidence.get("test_build") is not test_build
            or evidence.get("source_sha256") != expected_source_hash
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", evidence.get("container_digest", ""))
            or not re.fullmatch(r"3\.8\.\d+", evidence.get("python", ""))):
        raise ValueError("Matching vendor legacy build evidence is required")
    app = build / "XRASPlayer"
    files = payload_files(app)
    if files != evidence.get("files"):
        raise ValueError("Legacy payload hashes do not match build evidence")
    architecture, minimum = pe_target(app / "XRASPlayer.exe")
    if architecture != evidence.get("architecture") or minimum > (6, 1):
        raise ValueError("Legacy executable target mismatch")
    for name in files:
        if Path(name).suffix.lower() in (".exe", ".dll", ".pyd"):
            binary_architecture, binary_minimum = pe_target(app / name)
            if binary_architecture != architecture or binary_minimum > (6, 1):
                raise ValueError("Legacy native dependency target mismatch")
    # This header check cannot prove that every imported API supports Windows 7.
    return evidence, app


def signed_file(path, thumbprint, reader=read_signature):
    signature = reader(path)
    if (signature.get("status") != "Valid"
            or signature.get("thumbprint", "").upper() != thumbprint.upper()):
        raise ValueError("Valid Authenticode signature from the expected publisher required")
    return signature


def release_entry(build, url, acceptance, signature_reader=read_signature):
    """Export only signed, accepted production artifacts; no backend writes."""
    build = Path(build).resolve()
    metadata = json.loads((build / "build-manifest.json").read_text(encoding="utf-8"))
    if metadata.get("test_build") is not False or metadata.get("signed") is not True:
        raise ValueError("Unsigned/test artifacts cannot enter a release catalog")
    version_tuple(metadata.get("version"))
    if (metadata.get("architecture") not in ("x86", "x64")
            or not re.fullmatch(r"[a-f0-9]{64}", metadata.get("source_sha256", ""))):
        raise ValueError("Build identity missing")
    thumbprint = metadata.get("signer_thumbprint", "")
    if not re.fullmatch(r"[a-fA-F0-9]{40}", thumbprint):
        raise ValueError("Verified publisher identity missing")
    profile = metadata.get("profile")
    if profile not in ("legacy", "modern"):
        raise ValueError("Unknown distribution channel")
    systems = ("windows7_sp1",) if profile == "legacy" else ("windows10", "windows11")
    report = acceptance
    if (report.get("version") != metadata.get("version")
            or report.get("source_sha256") != metadata.get("source_sha256")
            or report.get("architecture") != metadata.get("architecture")
            or report.get("installer_sha256") != metadata.get("installer_sha256")
            or any(report.get("tested_systems", {}).get(os_name) is not True for os_name in systems)
            or report.get("runtime_security_approved") is not True):
        raise ValueError("Matching real-device acceptance and runtime approval required")
    name = metadata.get("installer", "")
    if not name or Path(name).name != name:
        raise ValueError("Installer must be a local basename")
    installer = build / name
    if digest(installer) != metadata.get("installer_sha256"):
        raise ValueError("Installer was changed after the manifest was created")
    signed_file(installer, thumbprint, signature_reader)
    signed_file(build / "XRASPlayer" / "XRASPlayer.exe", thumbprint, signature_reader)
    if pe_target(build / "XRASPlayer" / "XRASPlayer.exe")[0] != metadata.get("architecture"):
        raise ValueError("Executable architecture mismatch")
    files = payload_files(build / "XRASPlayer")
    expected = {"XRASPlayer/" + name: sha for name, sha in files.items()}
    if metadata.get("files") != expected:
        raise ValueError("Payload was changed after the manifest was created")
    return {"version": metadata["version"], "channel": profile,
            "architecture": metadata["architecture"], "url": public_url(url),
            "sha256": digest(installer), "signer_thumbprint": thumbprint}
