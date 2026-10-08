"""Offline Windows System.Speech, fixed PowerShell program, no text interpolation.

Uses Windows PowerShell/.NET System.Speech rather than WinRT (Win7 compatible).
Required installed language voice missing => error, never fallback or fake audio.
"""
import base64
import os
from pathlib import Path
import subprocess
import time
import wave
from errors import PlayerError

PROGRAM = r'''
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Speech
  $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
  try {
    $voices = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq $env:XRAS_TTS_LOCALE })
    if ($voices.Count -eq 0) { exit 3 }
    $synth.SelectVoice($voices[0].VoiceInfo.Name)
    $text = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()))
    $synth.SetOutputToWaveFile($env:XRAS_TTS_OUTPUT)
    $synth.Speak($text)
    $synth.SetOutputToNull()
  } finally { $synth.Dispose() }
} catch { exit 4 }
'''


def synthesize(text, path, locale, stop, timeout=30):
    if os.name != "nt": raise PlayerError("Yerel seslendirme Windows gerektirir.")
    if not isinstance(text, str) or not text.strip() or len(text) > 100 or locale not in ("tr-TR", "en-US"):
        raise PlayerError("Anons 1–100 karakter ve desteklenen dilde olmalı.")
    path = Path(path)
    executable = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not executable.is_file(): raise PlayerError("Windows PowerShell/System.Speech kullanılamıyor.")
    environment = {name: value for name, value in os.environ.items() if name.upper() in (
        "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATH")}
    environment.update(XRAS_TTS_OUTPUT=str(path.resolve()), XRAS_TTS_LOCALE=locale)
    process = None
    try:
        process = subprocess.Popen([str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(PROGRAM.encode("utf-16le")).decode("ascii")], stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
        process.stdin.write(base64.b64encode(text.encode("utf-8"))); process.stdin.close()
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if stop.wait(0.05) or time.monotonic() >= deadline:
                process.terminate(); process.wait(timeout=5)
                raise PlayerError("Seslendirme durduruldu veya zaman aşımına uğradı.")
        if process.returncode == 3: raise PlayerError("Seçilen dilin Windows sesi yüklü değil. Hak kullanılmadı.")
        if process.returncode != 0: raise PlayerError("Windows seslendirmesi başarısız. Hak kullanılmadı.")
        with wave.open(str(path), "rb") as audio:
            duration = audio.getnframes() / audio.getframerate()
            if not 0 < duration <= 60 or path.stat().st_size > 5 * 1024 * 1024:
                raise PlayerError("Üretilen ses geçersiz veya çok uzun.")
        return path
    except Exception as exc:
        path.unlink(missing_ok=True)
        if isinstance(exc, PlayerError): raise
        raise PlayerError("Windows seslendirmesi kullanılamıyor. Hak kullanılmadı.") from None
    finally:
        if process and process.poll() is None:
            process.terminate(); process.wait(timeout=5)
