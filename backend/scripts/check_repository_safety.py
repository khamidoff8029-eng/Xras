"""Read-only Git candidate check. Prints paths/categories, never secret values.

Default: tracked + non-ignored untracked working files. --staged: index bytes.
Known credentials are read locally from dotenv files, never sent to subprocesses.
This is an extra check, not a complete secret detector or an installed Git hook.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def forbidden_path(name):
    path = Path(name)
    parts = [part.lower() for part in path.parts]
    base = path.name.lower()
    return (base == '.env' or base.startswith('.env.') or '.env.' in base
            or base.endswith('.env') or re.search(r'\.log(?:\..*)?$', base) is not None
            or base.endswith(('.pfx', '.p12', '.key'))
            or any(part in ('.cache', '.venv', 'venv', 'node_modules', 'scratch') for part in parts))


def inspect_bytes(data, credentials):
    findings = []
    if any(value in data for value in credentials):
        findings.append('known-local-credential')
    if re.search(rb'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----', data):
        findings.append('private-key')
    return findings


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, stderr=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--staged', action='store_true')
    args = parser.parse_args()
    try:
        credentials = []
        for path in (ROOT / '.env', ROOT / 'backend/.env', ROOT / 'frontend/.env'):
            if not path.is_file():
                continue
            for key, value in dotenv_values(path, interpolate=False).items():
                if value and re.search(r'SECRET|PASSWORD|TOKEN|KEY', key, re.I) and len(value.encode()) >= 8:
                    credentials.append(value.encode())
        command = ('diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z') if args.staged else (
            'ls-files', '--cached', '--others', '--exclude-standard', '-z')
        paths = sorted(set(git(*command).decode('utf-8').split('\0')) - {''})
        findings = []
        checked = 0
        for name in paths:
            categories = ['private-or-local-file'] if forbidden_path(name) else []
            path = ROOT / name
            if args.staged:
                data = git('show', ':' + name)
            elif path.is_file():
                data = path.read_bytes()
            else:
                continue
            checked += 1
            categories.extend(inspect_bytes(data, credentials))
            if categories:
                findings.append({'path': name, 'categories': categories})
        print(json.dumps({'checked': checked, 'findings': findings}, ensure_ascii=True))
        return bool(findings)
    except Exception:
        # Dotenv/Git/IO failures can contain private paths or config; fail closed.
        print('Repository safety check failed; no secret details emitted.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
