"""Clean npm install/build using an explicit source allowlist; never copies dotenv."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def stage():
    output = Path(tempfile.mkdtemp(prefix="xras-package2-clean-"))
    for directory in ("src", "public", "scripts", "plugins"):
        if (ROOT / directory).is_dir():
            shutil.copytree(ROOT / directory, output / directory,
                            ignore=shutil.ignore_patterns("*.env", ".env*", "__pycache__"))
    for name in ("package.json", "package-lock.json", ".npmrc", ".node-version", "craco.config.js",
                 "tailwind.config.js", "postcss.config.js", "jsconfig.json"):
        if (ROOT / name).is_file(): shutil.copy2(ROOT / name, output / name)
    return output


if __name__ == "__main__":
    output = stage()
    print(f"Clean test directory: {output}", flush=True)
    environment = dict(os.environ, REACT_APP_BACKEND_URL="https://backend.example.invalid", CI="true")
    try:
        git = ["git", "-c", "safe.directory=" + ROOT.parent.as_posix()]
        environment["XRAS_SOURCE_COMMIT"] = subprocess.check_output(git + ["rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        environment["XRAS_SOURCE_DIRTY"] = "true" if subprocess.check_output(git + ["status", "--porcelain"], cwd=ROOT, text=True).strip() else "false"
    except subprocess.CalledProcessError: pass
    subprocess.run(["npm.cmd", "ci", "--no-audit", "--no-fund", "--cache", str(ROOT.parent / ".cache/npm")],
                   cwd=output, env=environment, check=True)
    subprocess.run(["npm.cmd", "ls", "--all", "--cache", str(ROOT.parent / ".cache/npm")], cwd=output, env=environment,
                   check=True, stdout=subprocess.DEVNULL)
    print("PASS clean dependency graph", flush=True)
    subprocess.run(["npm.cmd", "run", "build"], cwd=output, env=environment, check=True)
    print("PASS clean production build", flush=True)
