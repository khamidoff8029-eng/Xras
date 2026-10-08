"""Public release checks and manual installer verification; never executes updates."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from errors import PlayerError
from release import VERSION, UPDATE_PROTOCOL, runtime_architecture, runtime_channel


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", value):
        raise PlayerError("Güncelleme sürümü geçersiz.")
    return tuple(int(part) for part in value.split("."))


def select_release(document, current=VERSION, channel=None, architecture=None):
    channel, architecture = channel or runtime_channel(), architecture or runtime_architecture()
    if not isinstance(document, dict) or document.get("protocol") != UPDATE_PROTOCOL or not isinstance(document.get("releases"), list):
        raise PlayerError("Güncelleme bilgisi doğrulanamadı.")
    releases = []
    for item in document["releases"]:
        if not isinstance(item, dict): raise PlayerError("Güncelleme kaydı geçersiz.")
        if item.get("channel") != channel or item.get("architecture") != architecture: continue
        version = version_tuple(item.get("version"))
        url = urlsplit(item.get("url", ""))
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
            raise PlayerError("Güncelleme HTTPS adresi geçersiz.")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", item.get("sha256", "")) or not re.fullmatch(r"[a-fA-F0-9]{40}", item.get("signer_thumbprint", "")):
            raise PlayerError("Güncelleme hash veya imza kimliği eksik.")
        if version > version_tuple(current): releases.append(item)
    return max(releases, key=lambda value: version_tuple(value["version"])) if releases else None


SIGNATURE_PROGRAM = r'''
$ErrorActionPreference = 'Stop'
try {
  $path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()))
  $signature = Get-AuthenticodeSignature -LiteralPath $path
  $thumbprint = ''
  if ($signature.SignerCertificate) { $thumbprint = $signature.SignerCertificate.Thumbprint }
  [Console]::Out.WriteLine($signature.Status.ToString())
  [Console]::Out.WriteLine($thumbprint)
} catch { exit 4 }
'''


def read_signature(path):
    if os.name != "nt": raise PlayerError("Windows imza doğrulaması gerekli.")
    executable = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    environment = {key: value for key, value in os.environ.items() if key.upper() in (
        "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATH")}
    try:
        result = subprocess.run([str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(SIGNATURE_PROGRAM.encode("utf-16le")).decode("ascii")],
            input=base64.b64encode(str(Path(path).resolve()).encode("utf-8")), capture_output=True,
            timeout=30, env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode: raise ValueError()
        lines = result.stdout.decode("utf-8-sig").splitlines()
        if len(lines) != 2: raise ValueError()
        return {"status": lines[0].strip(), "thumbprint": lines[1].strip()}
    except Exception:
        raise PlayerError("Güncelleme Windows imzası doğrulanamadı.") from None


def verify_installer(path, release, signature_reader=read_signature):
    # Caller obtains metadata from the authenticated HTTPS backend. A JSON file
    # delivered with an untrusted installer is not an independent trust source.
    validated = select_release({"protocol": UPDATE_PROTOCOL, "releases": [release]}, current="0.0.0")
    if validated is None: raise PlayerError("Güncelleme hedefi bu Player ile uyumlu değil.")
    path = Path(path)
    if path.suffix.lower() != ".exe" or not path.is_file(): raise PlayerError("Kurulum EXE dosyası gerekli.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""): digest.update(chunk)
    if not hmac.compare_digest(digest.hexdigest(), release["sha256"].lower()):
        raise PlayerError("Kurulum dosyası hash doğrulamasını geçemedi.")
    signature = signature_reader(path)
    if signature.get("status") != "Valid" or not hmac.compare_digest(
            signature.get("thumbprint", "").upper(), release["signer_thumbprint"].upper()):
        raise PlayerError("Kurulum imzası veya yayıncı kimliği doğrulanamadı.")
    return True
