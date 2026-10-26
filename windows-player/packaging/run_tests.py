"""Run every Player test and preserve raw output and the real process exit code.

Native UI/media/DPAPI/TTS tests require the ordinary Windows user's access.
Sandbox failures remain failures; this runner never retries, skips or elevates.
"""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"]
    with (args.output / "unittest.log").open("wb") as stream:
        result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
    (args.output / "result.json").write_text(json.dumps({
        "python": platform.python_version(), "platform": platform.platform(),
        "command": command, "exit_code": result.returncode,
        "scope": "host only; no legacy Windows certification"}, indent=2), encoding="utf-8")
    print("Player unittest exit code: %d" % result.returncode)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
