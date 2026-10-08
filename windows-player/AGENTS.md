# XRAS Windows Player compatibility baseline

- Minimum OS target is Windows 7 SP1; also preserve Windows 10/11 behavior.
- Keep all Player runtime and standard-library usage compatible with Python 3.8.
- Check Microsoft minimum-client documentation before introducing a Windows API;
  provide a Windows 7 alternative when a newer API is required.
- Python 3.8.10 is the reproducible legacy installer reference, not a secure,
  maintained production-runtime recommendation. See WINDOWS-COMPATIBILITY.md.
- Do not downgrade current Windows 10/11 Python installations to Python 3.8.
- Never disable HTTPS certificate/hostname verification or lower TLS below 1.2.
- Never store device credentials in plaintext or log device/TLS session secrets.
- Preserve Stage 1/2/3, the storefront UI, and real Exit cleanup.
- Run the complete unittest suite on Windows after runtime changes. Syntax checks
  alone are not evidence that Windows 7 works. Record OS/Python and test limits.
