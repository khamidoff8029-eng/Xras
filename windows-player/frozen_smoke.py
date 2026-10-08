"""Owned-directory native smoke test for the bundled runtime, without live APIs."""
import json
from pathlib import Path
import platform
import sys
import tempfile
import uuid
import wave


def run(output):
    output = Path(output).resolve()
    if not output.parent.name.startswith("xras-package8-"):
        return 2
    output.parent.mkdir(parents=True, exist_ok=True)
    results = {}
    def check(name, action):
        try:
            action()
            results[name] = "PASS"
        except Exception as exc:
            results[name] = "FAIL:" + type(exc).__name__  # No secrets or paths.
    def require(condition):
        if not condition: raise AssertionError()
    check("frozen", lambda: require(getattr(sys, "frozen", False)))
    from compatibility import validate_runtime, secure_tls_context
    check("runtime", validate_runtime)
    check("tls", secure_tls_context)
    from player import Client, Settings
    settings = Settings(output.parent / "synthetic-settings.json")
    def dpapi_restart():
        if settings.path.exists():
            require(settings.load().key == "synthetic-package8-key")
        settings.save(Client("http://127.0.0.1:1", "synthetic-package8-key"))
        require(settings.load().key == "synthetic-package8-key")
        require(b"synthetic-package8-key" not in settings.path.read_bytes())
    check("dpapi_restart", dpapi_restart)
    from desktop import SingleInstance, startup_command
    check("frozen_autostart_command", lambda: require(startup_command().endswith("--background") and "pythonw" not in startup_command()))
    def mutex():
        name = "Local\\XRAS.Package8.Test." + uuid.uuid4().hex
        first, second = SingleInstance(name=name), None
        try:
            second = SingleInstance(name=name)
            require(first.primary and not second.primary and first.open_requested())
        finally:
            if second: second.close()
            first.close()
    check("mutex", mutex)
    def gui():
        import tkinter as tk
        root = tk.Tk()
        try:
            root.withdraw(); root.update()
        finally: root.destroy()
    check("tk", gui)
    from playback import WindowsAudio
    def audio():
        with tempfile.TemporaryDirectory(prefix="xras-package8-audio-") as directory:
            path = Path(directory) / "test.wav"
            with wave.open(str(path), "wb") as stream:
                stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(8000)
                stream.writeframes(b"\0\0" * 16000)
            engine = WindowsAudio()
            try:
                engine.start(path, 0)
                require(engine.playing())
            finally: engine.close()
    check("mci", audio)
    output.write_text(json.dumps({"host": platform.platform(), "python": platform.python_version(),
        "results": results}, indent=2), encoding="utf-8")
    return 0 if all(value == "PASS" for value in results.values()) else 1
