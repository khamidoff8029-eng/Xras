"""Extract official CPython into the build cache, never install system Python."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


def extract_msi(msi, runtime, sevenzip):
    """Read MSI destination tables, extract cabinets without installer service."""
    import _msi
    database = _msi.OpenDatabase(str(msi), 0)
    def rows(query):
        view = database.OpenView(query)
        view.Execute(None)
        result = []
        while True:
            record = view.Fetch()
            if record is None: break
            result.append(tuple(record.GetString(i) for i in range(1, record.GetFieldCount() + 1)))
        view.Close()
        return result
    directories = {key: (parent, name) for key, parent, name in rows('SELECT `Directory`, `Directory_Parent`, `DefaultDir` FROM `Directory`')}
    components = dict(rows('SELECT `Component`, `Directory_` FROM `Component`'))
    def destination(key):
        parent, name = directories[key]
        if not parent: return runtime
        name = name.split(':')[0].split('|')[-1]
        return destination(parent) / ('' if name == '.' else name)
    with tempfile.TemporaryDirectory(prefix='xras-msi-extract-') as temporary:
        subprocess.run([str(sevenzip), 'x', '-y', '-o' + temporary, str(msi)],
                       check=True, stdout=subprocess.DEVNULL, timeout=60)
        for cabinet in Path(temporary).glob('*.cab'):
            subprocess.run([str(sevenzip), 'x', '-y', '-o' + temporary, str(cabinet)],
                           check=True, stdout=subprocess.DEVNULL, timeout=60)
        for key, component, filename in rows('SELECT `File`, `Component_`, `FileName` FROM `File`'):
            target = (destination(components[component]) / filename.split('|')[-1]).resolve()
            target.relative_to(runtime.resolve())
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(temporary) / key, target)


def download(url, target):
    if not url.startswith("https://www.python.org/"):
        raise ValueError("Official Python download required")
    if not target.exists():
        with urlopen(url, timeout=60) as response, target.open("xb") as stream:
            if not response.url.startswith("https://www.python.org/"):
                raise ValueError("Unexpected download redirect")
            while True:
                data = response.read(1024 * 1024)
                if not data: break
                stream.write(data)
    # Verify the signed binary even when using a previously downloaded file.
    environment = os.environ.copy()
    environment['XRAS_VERIFY_FILE'] = str(target.resolve())
    program = "$s=Get-AuthenticodeSignature -LiteralPath $env:XRAS_VERIFY_FILE; if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notlike '*Python Software Foundation*'){exit 3}"
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", program],
                   env=environment, check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--architecture", choices=("x86", "x64"), required=True)
    parser.add_argument("--runtime-only", action="store_true", help="Extract signed EOL runtime without installing a packager")
    parser.add_argument("--sevenzip", type=Path, help="Extract MSI cabinets without Windows Installer service")
    args = parser.parse_args()
    if os.name != "nt": parser.error("Windows host required")
    base = ROOT / ".cache" / "free-legacy" / args.architecture
    base.mkdir(parents=True, exist_ok=True)
    layout, runtime = base / "layout", base / "runtime"
    layout.mkdir(exist_ok=True)
    name = "python-3.8.10" + ("-amd64" if args.architecture == "x64" else "") + ".exe"
    installer = base / name
    download("https://www.python.org/ftp/python/3.8.10/" + name, installer)
    # Fetch the official architecture-specific components directly. /layout can
    # wait on unrelated optional components; /a extracts without installing Python.
    runtime.mkdir(exist_ok=True)
    for component in ("core", "exe", "lib", "tcltk", "pip"):
        print('Preparing signed component: ' + component, flush=True)
        msi = layout / (component + ".msi")
        # Download helper also verifies publisher for cached MSI components.
        folder = "amd64" if args.architecture == "x64" else "win32"
        download("https://www.python.org/ftp/python/3.8.10/" + folder + "/" + component + ".msi", msi)
        if args.sevenzip:
            extract_msi(msi, runtime, args.sevenzip)
        else:
            subprocess.run(["msiexec.exe", "/a", str(msi), "/qn", "TARGETDIR=" + str(runtime)],
                           check=True, timeout=120)
    python = runtime / "python.exe"
    subprocess.run([str(python), "-I", "-c", "import ssl,tkinter; assert __import__('sys').version_info[:3]==(3,8,10)"], check=True)
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    subprocess.run([str(python), "-I", "-m", "venv", str(base / "build")], env=environment, check=True)
    build_python = base / "build" / "Scripts" / "python.exe"
    if not args.runtime_only:
        subprocess.run([str(build_python), "-I", "-X", "utf8", "-m", "pip", "install", "--progress-bar", "off", "--disable-pip-version-check",
                        "-r", str(ROOT / "windows-player" / "packaging" / "requirements-legacy.txt")], env=environment, check=True)
    (base / "runtime-origin.json").write_text(json.dumps({"python": "3.8.10", "architecture": args.architecture,
        "installer_sha256": hashlib.sha256(installer.read_bytes()).hexdigest(),
        "source": "python.org signed distribution", "security_maintained": False,
        "components_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in layout.glob('*.msi')},
        "windows7_device_acceptance": "pending"}, indent=2), encoding="utf-8")
    print("PREPARED isolated EOL test runtime: " + args.architecture, flush=True)


if __name__ == "__main__": main()
