"""Run all backend tests on an owned, disposable loopback Mongo replica set.

Never reads dotenv or attaches to an existing Mongo service. The caller selects
only a mongod executable, not a server URI or existing data directory.
"""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from pymongo import MongoClient
from pymongo.errors import AutoReconnect, PyMongoError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mongod", required=True, help="Installed mongod executable")
    parser.add_argument("--frontend-build", default="", help="Clean frontend artifact for Package 9")
    args = parser.parse_args()
    binary = Path(args.mongod).resolve()
    if not binary.is_file():
        parser.error("mongod executable is unavailable")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    runtime = tempfile.TemporaryDirectory(prefix="xras-package6-")
    root = Path(runtime.name).resolve()
    # Verify the exact owned recursive cleanup target before any process starts.
    if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith("xras-package6-"):
        raise RuntimeError("Unexpected test runtime directory")
    process, mongo = None, None
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen([str(binary), "--dbpath", str(root), "--port", str(port),
            "--bind_ip", "127.0.0.1", "--replSet", "xrasPackage6", "--logpath", str(root / "mongod.log")],
            creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        mongo = MongoClient("mongodb://127.0.0.1:%d/?directConnection=true" % port,
                            serverSelectionTimeoutMS=500, connectTimeoutMS=500)
        deadline = time.monotonic() + 30
        while True:
            try:
                mongo.admin.command("ping")
                break
            except PyMongoError:
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Owned test mongod could not start") from None
                time.sleep(0.1)
        mongo.admin.command("replSetInitiate", {"_id": "xrasPackage6", "members": [
            {"_id": 0, "host": "127.0.0.1:%d" % port}]})
        while not mongo.admin.command("hello").get("isWritablePrimary"):
            if time.monotonic() >= deadline:
                raise RuntimeError("Owned test replica set did not elect a primary")
            time.sleep(0.1)
        hello = mongo.admin.command("hello")
        print("REAL MONGO version=%s replica=%s writable_primary=%s wire=%s sessions=%s" % (
            mongo.server_info()["version"], hello.get("setName"), hello.get("isWritablePrimary"),
            hello.get("maxWireVersion"), hello.get("logicalSessionTimeoutMinutes")), flush=True)
        uri = "mongodb://127.0.0.1:%d/?replicaSet=xrasPackage6" % port
        runner = Path(__file__).with_name("check_package3.py")
        command = [sys.executable, "-B", "-u", str(runner), "--local-mongo", uri]
        if args.frontend_build:
            command += ["--frontend-build", str(Path(args.frontend_build).resolve())]
        result = subprocess.run(command)
        remaining = [n for n in mongo.list_database_names() if n.startswith("xras_")]
        print("CLEANUP remaining_test_databases=%d" % len(remaining), flush=True)
        if remaining:
            raise RuntimeError("A test failed to clean up its disposable database")
        return result.returncode
    finally:
        if mongo:
            try:
                mongo.admin.command("shutdown", force=False)
            except PyMongoError:
                pass
            mongo.close()
        if process:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()  # This Popen handle belongs only to this runner.
                process.wait(timeout=10)
        runtime.cleanup()
        print("CLEANUP owned Mongo process stopped; temporary runtime removed", flush=True)


if __name__ == "__main__":
    sys.exit(main())
