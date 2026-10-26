"""Experimental, unsigned, TEST-only PyInstaller 5 build. Never a release import."""
import argparse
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import SOURCES, check_build_runtime
from distribution import digest, payload_files, source_digest
from release import VERSION


def audit_payload(app, architecture):
    import pefile
    binaries, blockers = {}, []
    for path in sorted(app.rglob('*')):
        if path.suffix.lower() not in ('.exe', '.dll', '.pyd'): continue
        pe = pefile.PE(str(path))
        arch = {0x14c: 'x86', 0x8664: 'x64'}.get(pe.FILE_HEADER.Machine, 'unsupported')
        os_version = (pe.OPTIONAL_HEADER.MajorOperatingSystemVersion, pe.OPTIONAL_HEADER.MinorOperatingSystemVersion)
        subsystem = (pe.OPTIONAL_HEADER.MajorSubsystemVersion, pe.OPTIONAL_HEADER.MinorSubsystemVersion)
        imports = {}
        for entry in list(getattr(pe, 'DIRECTORY_ENTRY_IMPORT', [])) + list(getattr(pe, 'DIRECTORY_ENTRY_DELAY_IMPORT', [])):
            imports[entry.dll.decode('ascii')] = [item.name.decode('ascii') if item.name else '#%d' % item.ordinal for item in entry.imports]
        name = path.relative_to(app).as_posix()
        if arch != architecture or os_version > (6, 1) or subsystem > (6, 1):
            blockers.append(name + ': PE architecture/version exceeds candidate target')
        binaries[name] = {'architecture': arch, 'minimum_os_header': os_version,
                          'minimum_subsystem_header': subsystem, 'imports': imports,
                          'sha256': digest(path)}
        pe.close()
    return {'binaries': binaries, 'header_blockers': blockers,
            'windows7_api_resolution': 'pending real Windows 7; headers alone are insufficient',
            'ucrt_policy': 'OS prerequisite; no Windows 10 system DLLs copied'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-id', required=True)
    parser.add_argument('--iscc', type=Path, required=True)
    args = parser.parse_args()
    import re
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', args.build_id): parser.error('Invalid build id')
    if os.name != 'nt' or sys.version_info[:3] != (3, 8, 10):
        parser.error('Isolated official Python 3.8.10 required for this experiment')
    if importlib.metadata.version('pyinstaller') != '5.13.2': parser.error('PyInstaller 5.13.2 required')
    architecture = 'x64' if struct.calcsize('P') == 8 else 'x86'
    inventory = check_build_runtime()
    target = ROOT.parent / 'dist/player' / ('experimental-legacy-pyinstaller-' + architecture) / VERSION / args.build_id
    target.mkdir(parents=True, exist_ok=False)
    environment = {name: value for name, value in os.environ.items() if name.upper() in (
        'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'COMSPEC', 'PATH')}
    environment['PYINSTALLER_CONFIG_DIR'] = str(ROOT.parent / '.cache/free-legacy-pyinstaller-config' / architecture)
    with tempfile.TemporaryDirectory(prefix='xras-free-legacy-') as directory:
        stage = Path(directory)
        for name in SOURCES:
            content = (ROOT / name).read_bytes()
            if name == 'release.py': content += b'\nTEST_BUILD = True\n'
            (stage / name).write_bytes(content)
        subprocess.run([sys.executable, '-X', 'utf8', '-m', 'PyInstaller', '--noconfirm', '--onedir',
            '--windowed', '--noupx', '--name', 'XRASPlayer', '--distpath', str(target),
            '--workpath', str(stage / 'work'), '--specpath', str(stage), '--paths', str(stage),
            str(stage / 'bootstrap.py')], cwd=stage, env=environment, check=True)
    app = target / 'XRASPlayer'
    notices = app / 'licenses'
    notices.mkdir()
    shutil.copy2(Path(sys.base_prefix) / 'LICENSE.txt', notices / 'Python-and-bundled-components.txt')
    shutil.copy2(Path(sys.base_prefix) / 'tcl/tk8.6/license.terms', notices / 'TclTk-license.terms')
    package = importlib.metadata.distribution('pyinstaller')
    license_file = next(item for item in package.files if str(item).endswith('.dist-info/COPYING.txt'))
    shutil.copy2(package.locate_file(license_file), notices / 'PyInstaller-COPYING.txt')
    (app / 'EXPERIMENTAL-TEST.txt').write_text(
        'XRAS experimental TEST only. Windows 7 acceptance pending. Not for production.\n'
        'Python 3.8.10 and OpenSSL 1.1.1k are obsolete; no security maintenance approval.\n'
        'No customer credentials or media included. Keep offline for first tests.\n'
        'This product includes software developed by the OpenSSL Project for use in the OpenSSL Toolkit.\n'
        'This product includes cryptographic software written by Eric Young (eay@cryptsoft.com).\n'
        'See licenses/Python-and-bundled-components.txt and licenses/PyInstaller-COPYING.txt.\n', encoding='utf-8')
    payload_files(app)
    audit = audit_payload(app, architecture)
    (target / 'native-audit.json').write_text(json.dumps(audit, indent=2), encoding='utf-8')
    if audit['header_blockers']: raise RuntimeError('Native PE target blockers; inspect native-audit.json')
    # Reuse only the isolated TEST installer identity. No changes to the approved
    # commercial importer, universal component gate, or release catalog gate.
    subprocess.run([str(args.iscc.resolve()), '/Q', '/DAppVersion=' + VERSION, '/DProfile=legacy',
        '/DArchitecture=' + architecture, '/DTestBuild=1', '/DPayload=' + str(app), '/DOutputDir=' + str(target),
        '/FXRASPlayer-EXPERIMENTAL-Win7-TEST-' + architecture,
        str(ROOT / 'packaging/XRASPlayer.iss')], check=True)
    installer = next(target.glob('XRASPlayer-EXPERIMENTAL-*.exe'))
    metadata = {'version': VERSION, 'profile': 'legacy-experimental', 'architecture': architecture,
        'builder': 'pyinstaller-experimental', 'pyinstaller': '5.13.2', 'python': platform.python_version(),
        'host': platform.platform(), 'runtime_inventory': inventory, 'test_build': True, 'signed': False,
        'runtime_security_approved': False, 'windows7_device_acceptance': 'pending',
        'device_acceptance': 'pending', 'target_windows': '7sp1-candidate-not-verified',
        'source_sha256': source_digest(ROOT, SOURCES, True),
        'files': {'XRASPlayer/' + name: sha for name, sha in payload_files(app).items()},
        'installer': installer.name, 'installer_sha256': digest(installer)}
    (target / 'build-manifest.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print('EXPERIMENTAL TEST built; Windows 7 acceptance pending: ' + str(target).encode('ascii', 'backslashreplace').decode('ascii'))


if __name__ == '__main__':
    main()
