"""Assemble a TEST-only universal installer from four verified local builds."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import SOURCES
from distribution import digest, payload_files, pe_target, source_digest
from release import VERSION

COMPONENTS = {"LegacyX86": ("legacy", "x86"), "LegacyX64": ("legacy", "x64"),
              "ModernX86": ("modern", "x86"), "ModernX64": ("modern", "x64")}


def validate_component(directory, profile, architecture):
    directory = Path(directory).resolve()
    meta = json.loads((directory / "build-manifest.json").read_text(encoding="utf-8"))
    if (meta.get("test_build") is not True or meta.get("version") != VERSION
            or meta.get("profile") != profile or meta.get("architecture") != architecture
            or meta.get("source_sha256") != source_digest(ROOT, SOURCES, True)):
        raise ValueError("Current matching TEST build required: " + profile + "-" + architecture)
    app = directory / "XRASPlayer"
    files = payload_files(app)
    if meta.get("files") != {"XRASPlayer/" + n: h for n, h in files.items()}:
        raise ValueError("Component payload hash mismatch")
    if profile == "legacy" and (meta.get("builder") != "nuitka-commercial-legacy"
            or not meta.get("container_digest") or not meta.get("python", "").startswith("3.8.")):
        raise ValueError("Vendor legacy evidence required")
    for name in files:
        if Path(name).suffix.lower() in (".exe", ".dll", ".pyd"):
            arch, minimum = pe_target(app / name)
            if arch != architecture or (profile == "legacy" and minimum > (6, 1)):
                raise ValueError("Native component target mismatch")
    pe_target(app / "XRASPlayer.exe")
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in COMPONENTS:
        parser.add_argument("--" + name.lower(), type=Path, required=True)
    parser.add_argument("--iscc", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    components = {name: validate_component(getattr(args, name.lower()), *target)
                  for name, target in COMPONENTS.items()}
    if not args.iscc.is_file():
        parser.error("Inno Setup compiler required")
    args.output.mkdir(parents=True, exist_ok=False)
    command = [str(args.iscc.resolve()), "/Q", "/DAppVersion=" + VERSION,
               "/DProfile=universal", "/DArchitecture=universal", "/DTestBuild=1",
               "/DOutputDir=" + str(args.output.resolve())]
    command += ["/D" + name + "=" + str(app) for name, app in components.items()]
    subprocess.run(command + [str(ROOT / "packaging" / "XRASPlayer.iss")], check=True)
    installer = next(args.output.glob("XRASPlayer-Setup-*.exe"))
    (args.output / "universal-manifest.json").write_text(json.dumps({
        "version": VERSION, "test_build": True, "signed": False,
        "source_sha256": source_digest(ROOT, SOURCES, True),
        "installer": installer.name, "installer_sha256": digest(installer),
        "components": {name: payload_files(app) for name, app in components.items()},
        "device_acceptance": "pending"}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
