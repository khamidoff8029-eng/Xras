@echo off
cd /d "%~dp0"
rem Development launcher. End users should open launch.vbs.
set "XRAS_PY_SELECTOR=-3"
for /f "tokens=3" %%V in ('reg query "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion" /v CurrentVersion 2^>nul') do if "%%V"=="6.1" set "XRAS_PY_SELECTOR=-3.8"
py %XRAS_PY_SELECTOR% player.py --debug
if errorlevel 1 pause
