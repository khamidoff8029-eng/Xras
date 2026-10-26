# XRAS Windows 7 / 10 / 11 compatibility audit

2026-10-23 experimental update: a free PyInstaller 5.13.2/Python 3.8.10 TEST
build has now been produced for x86/x64, separately from the approved importer.
This does not certify Windows 7 or runtime security maintenance. See
[free legacy TEST evidence](FREE-LEGACY-WIN7-TEST.md); older packaging statements
below describe the approved distribution gate, not a technical ban on experiments.

Audit date: 2026-10-07. Minimum design target: **Windows 7 SP1**, x86/x64.
Actual audit/test host: Windows 11 build 26200, CPython 3.12.10 x64,
OpenSSL 3.0.16. **No Windows 7 machine or Python 3.8 runtime was tested.**
API availability and Python 3.8 syntax validation are not a support certification.

## Runtime/security decision

The former Python 3.10+ requirement excludes Windows 7. Official CPython 3.9+
does not provide Windows 7 compatibility; Python 3.8 is the last official line.
The reproducible historical Windows installer reference is **CPython 3.8.10**
(32-bit or 64-bit, including Tcl/Tk and the classic Python Launcher).
Python 3.8.11–3.8.20 upstream security releases were source-only.
[Python Windows support](https://docs.python.org/3.10/using/windows.html),
[3.8.10 release](https://www.python.org/downloads/release/python-3810/).

This is a compatibility/test reference, **not a maintained production security
recommendation**. Python 3.8 reached EOL on 2024-10-07; OpenSSL 1.1.1 reached
EOL on 2023-09-11. Choosing TLS 1.2 does not fix vulnerabilities in an obsolete
interpreter/crypto library. A Windows 7 production rollout requires a vetted,
security-maintained Windows 7 runtime distribution/build with backported fixes,
maintained crypto and CA updates, verified signatures/provenance, and a repeatable
release process. No such distribution was selected or installed in this audit.
Merely compiling 3.8.20 or using an unofficial Python 3.9+ port is insufficient
evidence of security maintenance or Windows 7 support.
[Python lifecycle](https://peps.python.org/pep-0569/),
[OpenSSL lifecycle](https://openssl-corporation.org/blog/2023-06-15-1.1.1-EOL-Reminder.html).

Windows 10/11: retain a maintained Python line, do not downgrade to 3.8. Current
regression evidence is for 3.12.10; it is not a claim that this particular patch
release/OpenSSL build is the newest secure version. Runtime is stdlib-only:
**no pip dependencies**, no requests/certifi/pystray/Pillow required. Tcl/Tk and
OpenSSL are distribution components and must be inventoried with the runtime,
not independently replaced with arbitrary DLLs. Do not use backend requirements
for the Player. Standard-library unittest needs no pytest dependency.

## Component findings

| Component | Windows 7 audit finding / condition |
| --- | --- |
| Python source | Runtime files parse with Python 3.8 grammar. `Path.unlink(missing_ok=True)` needs 3.8; no 3.9+ typing, match syntax or modern-only stdlib use found. Syntax checks do not prove 3.8 runtime behavior. |
| Tkinter/UI | Standard Tk/ttk, Tcl/Tk 8.6 and clam elements; no WinUI, Qt or Tk 9 dependency. Canvas icons avoid emoji/font-icon dependencies. Segoe UI/Turkish text and long-label truncation require native validation. |
| launch.vbs / WScript | Uses WScript.Shell and FileSystemObject; Windows 7 registry version 6.1 selects `pyw -3.8`, other versions retain `pyw -3`. Missing registry/launcher fails visibly; no console fallback. Python Launcher must be installed. WSH can be disabled by policy; VBScript may be unavailable on newer Windows installations. `pythonw.exe player.py` is the manual windowless alternative. |
| Startup | Existing HKCU Run value, quoted absolute pythonw/script paths, current user only; no admin elevation, service or Win10 StartupTask API. Script does not persist a key in the command. Folder moves require re-registration. |
| Single instance | Session-local CreateMutexW/CreateEventW/WaitForSingleObject and handle cleanup. Existing primary receives an open-window event. Separate Windows sessions remain independent. Native x64/cross-process test passes on Windows 11; x86 remains untested. |
| Tray | Shell_NotifyIconW, full NOTIFYICONDATAW fields available by Windows 7, legacy callback messages, TaskbarCreated repair. WNDPROC uses pointer-sized types; x86 selects SetWindowLongW, x64 SetWindowLongPtrW. Direct user32/shell32 DLL loading avoids dependence on newer API-set DLL names. Explorer must exist. |
| DPAPI | CryptProtectData/CryptUnprotectData, current-user scope, UI-forbidden flag and LocalFree. No plaintext fallback. Existing settings format remains unchanged. Moving ciphertext to a different user/profile/machine is not a supported provisioning method. |
| HTTP/backend/heartbeat | urllib/json/sockets/threading available in 3.8. Config-before-save, immediate/periodic heartbeat, generation filtering and retry preserved. Local HTTP remains for development; public deployments must use HTTPS directly. |
| Playlist/authorized audio | Existing X-Device-Key header and same-origin constructed audio URLs retained. Redirects never forward credentials. Size limit, timeouts and retry remain. No backend/tenant change. |
| MP3/WAV | winmm MCI API predates Windows 7. `mpegvideo` device/codec and audio drivers are deployment prerequisites; N/KN editions or stripped images can lack media components. M4A/OGG/AAC remain codec-dependent; no codec download/fallback was silently added. |
| Pause/volume | Existing MCI pause/resume/setaudio; same-thread native command owner remains. Pause keeps heartbeat/auth checks, temporary audio and current track. Backend volume priority and local slider behavior are unchanged by this audit. |
| Temp/cache | tempfile under current user's TEMP, pathlib cleanup and per-track unlink are 3.8-compatible. Real Exit joins old/new workers and cleans directories. Antivirus/file locks, disk-full and an abnormal process kill can leave files; no persistent offline cache. |
| Unicode | Python source/settings JSON UTF-8; Win32 W APIs and wide MCI strings; device names/paths stay Unicode. Test Turkish Windows profile/install/TEMP paths. VBS execution uses Unicode string paths, but its user-visible error messages are ASCII to avoid legacy source-codepage corruption. |
| DPI | No Windows 8.1/10-only DPI API is used. Existing OS/Tk scaling remains; system-aware fallback, if later needed, is SetProcessDPIAware (Vista+) or a compatible manifest, not unconditional SetProcessDpiAwarenessContext/PerMonitorV2. Do not change awareness without layout tests; fixed pixel minima plus scaled fonts can still clip at unusual DPI. |
| Shutdown | Cooperative stop, immediate audio close, worker joins and mutex/tray cleanup work with 3.8 APIs. Socket timeouts are per operation/read, not a guaranteed total exit deadline; a slow peer/native driver can extend shutdown. Windows logoff/power-loss forced termination is not a guaranteed clean Exit. |

Primary API references:
[tray](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-shell_notifyiconw),
[tray structure](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/ns-shellapi-notifyicondataw),
[WNDPROC/x86/x64](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowlongptrw),
[mutex](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createmutexw),
[DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata),
[MCI](https://learn.microsoft.com/en-us/windows/win32/multimedia/mci),
[DPI baseline](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setprocessdpiaware).

## HTTPS/TLS and live Render readiness

Player urllib HTTPS uses **Python/OpenSSL**, not IE/WinHTTP/Schannel for TLS
negotiation. Schannel/WinHTTP TLS registry patches alone do not fix this client.
Python does import trusted roots from Windows stores; an old root store, wrong
clock, incomplete server intermediate chain, TLS-inspecting proxy, DNS/firewall
or obsolete OpenSSL can cause failures. SNI and hostname verification are required.
Browser success/failure is not a sufficient Player TLS test.
[Python ssl behavior](https://docs.python.org/3/library/ssl.html).

Added policy: TLS >=1.2, CERT_REQUIRED, hostname checking, strict X.509 validation,
ALPN http/1.1, default trusted CAs; no environment-driven TLS key logging.
Both JSON and audio use the same HTTPS opener. Certificate/TLS errors now explain
what to check without echoing raw exceptions. No verify=False, weak ciphers,
TLS 1.0/1.1, HTTPS-to-HTTP fallback or automatic certificate import was added.

Render manages certificates for onrender.com and custom domains and redirects
HTTP to HTTPS. **Enter the final HTTPS API hostname**: Player intentionally rejects
redirects to protect Device Key. Confirm complete chains and trusted roots on the
target Windows 7 installation; current issuer/root must be measured rather than
hard-coded because renewal may change it. A vetted, updateable CA bundle can be
considered later if Windows roots cannot be reliably maintained; no CA bundle or
certifi version was pinned/downloaded in this audit.
[Render TLS](https://render.com/docs/tls),
[Render TLS termination](https://render.com/docs/web-services).

`render.yaml` describes the frontend static service only; it does not identify
the actual live API domain. Live XRAS endpoint was not supplied during this audit.
Credential-free probe of **render.com** on the Windows 11 audit host passed TLS
1.2 with verified certificate (ECDHE-ECDSA-AES128-GCM-SHA256). This proves the
probe/policy on that host and domain, not XRAS/Windows 7 readiness.

On the actual Windows 7 box and each target domain:

```
py -3.8 check_https.py https://YOUR-PUBLIC-API-HOST
py -3.8 check_https.py https://YOUR-PUBLIC-API-HOST --tls12
```

This tool reads no saved settings, sends no HTTP request/Device Key, and reports
only public TLS/runtime metadata. It uses a direct socket; corporate proxy-only
networks may require a separate controlled proxy test. Follow with real Player
config/heartbeat/playlist/audio tests using securely provisioned credentials.
Required signoff: verified certificate chain/hostname, correct time, maintained
runtime/crypto/root lifecycle, TLS >=1.2, full API/audio flow and certificate
renewal regression on the actual Windows 7 machine.

## EXE/installer later (nothing built now)

Do not assume a new packager yields a Windows 7 binary. Match x86/x64 Python,
bootloader, dependent DLLs, Win7 imports and Visual C++/UCRT prerequisites; verify
SP1 and relevant Microsoft runtime/SHA-2 servicing prerequisites from official
signed packages. Do not copy random Windows 10 DLLs or API-set shims to Windows 7.
Include Tcl/Tk data, _tkinter, _ssl/OpenSSL, trust policy and runtime inventory.
Python embeddable ZIP alone does not provide the full Tkinter deployment.

Packaging update 2026-10-10: PyInstaller 4.x/5.x is rejected for Windows 7;
the upstream requirements do not officially support this target. The legacy
profile now prepares allowlisted input for Nuitka Commercial's documented
legacy container and validates imported output. Vendor build access, runtime
security approval and real Windows 7 SP1 acceptance are still required.
The modern profile remains separate. See packaging/README.md for commands.
[Nuitka legacy support](https://nuitka.net/doc/commercial/legacy-windows-support.html).
[PyInstaller 5.13.2 requirements](https://pyinstaller.org/en/v5.13.2/requirements.html).

Use windowless entrypoint, supportedOS/compatible DPI manifest and code-signing
appropriate for Win7 SHA-2 servicing. Frozen startup must launch the actual EXE,
not current `pythonw.exe + player.py`; desktop.startup_command has a tested
frozen branch, also normalized by the Nuitka entrypoint. Preserve per-user DPAPI storage outside Program Files
and credentials across upgrades. Start with an inspectable onedir artifact;
test clean offline Win7 SP1 images as well as Windows 10/11 before installer release.

## Test evidence and Windows 7 checklist

Automated suite uses standard-library unittest. Python 3.8 grammar, OS runtime
selection, TLS >=1.2, verification, safe TLS errors and no SSLKEYLOGFILE logging
are tested alongside Stage 1/2/3/UI regressions. Actual Python 3.8, Windows 7,
x86 and live XRAS TLS remain untested. Current result is recorded in the final
task report; run on each target with `py -3.8 -m unittest discover -s tests -v`.

1. Record Win7 SP1 edition/x86/x64, runtime provenance/patch version, Tcl/Tk and
   OpenSSL versions, roots, system time and required signed OS/runtime updates.
2. Use a Turkish Windows username/install/TEMP path; launch without a console,
   with another Python installed as well; missing 3.8 must fail rather than pick 3.9+.
3. Test first setup and DPAPI save/reopen auto-connect; wrong key shows 401;
   stopping/reconnecting to another device does not save stale old responses.
4. Probe the real public API TLS normally and at TLS 1.2; test revoked/untrusted,
   wrong-host and expired certificates in a controlled environment: no bypass.
5. Validate heartbeat, playlist, same-origin authorized MP3/WAV, sequential loop,
   pause/continue, local/backend volume, network outage and reconnection.
6. X hides both windows and preserves playback/heartbeat; tray double click/menu
   open/Exit, Explorer restart and repeated launch produce one Player per session.
7. Toggle startup, log off/on and confirm windowless single instance/auto-connect;
   disabled startup does not run. Do not confuse logoff cleanup with manual Exit.
8. Pause, download, network timeout and active playback Exit cases stop sound and
   heartbeat, terminate workers/command threads and remove temporary audio.
9. Test 100/125/150% DPI, low resolution, long Turkish labels, Settings masking,
   standard/limited users and N/KN media-feature differences if deployed.
10. Repeat the same checklist on Windows 10 and 11; run the full suite under the
    actual approved legacy runtime. Only then decide the exact support statement.
