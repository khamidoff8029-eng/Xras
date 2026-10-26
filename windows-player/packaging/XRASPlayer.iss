; Compile with packaging/build.py. Payload is an allowlisted frozen onedir.
#ifndef AppVersion
  #error AppVersion required
#endif
#ifdef TestBuild
  #define Identity "XRASPlayer.Package8.Test"
  #define DisplayName "XRAS Player (Test)"
  #define StartupName "XRASWindowsPlayer.Package8.Test"
#else
  #define Identity "XRASPlayer"
  #define DisplayName "XRAS Player"
  #define StartupName "XRASWindowsPlayer"
#endif

[Setup]
AppId={#Identity}
AppName={#DisplayName}
AppVersion={#AppVersion}
AppPublisher=XRAS
DefaultDirName={localappdata}\Programs\{#DisplayName}
DefaultGroupName={#DisplayName}
PrivilegesRequired=lowest
#if Profile == "legacy" || Profile == "universal"
MinVersion=6.1sp1
#else
MinVersion=10.0
#endif
#if Profile == "universal"
ArchitecturesAllowed=x86compatible and not arm64
ArchitecturesInstallIn64BitMode=x64compatible
#else
#if Architecture == "x64"
ArchitecturesAllowed=x64compatible and not arm64
ArchitecturesInstallIn64BitMode=x64compatible
#else
ArchitecturesAllowed=x86compatible and not arm64
#endif
#endif
OutputDir={#OutputDir}
OutputBaseFilename=XRASPlayer-Setup-{#AppVersion}-{#Profile}-{#Architecture}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\XRASPlayer.exe
#ifdef TestBuild
AppMutex=Local\XRASWindowsPlayer.Package8.Test
#else
AppMutex=Local\XRASWindowsPlayer.Stage3
#endif
CloseApplications=no
RestartApplications=no
DisableProgramGroupPage=yes
SetupLogging=yes
#ifdef SigningEnabled
SignTool=xras
SignedUninstaller=yes
#endif

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Windows oturum açılışında XRAS Player'ı başlat"
Name: "desktopicon"; Description: "Masaüstü kısayolu oluştur"; Flags: unchecked

[Files]
#if Profile == "universal"
Source: "{#LegacyX86}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: SelectPayload(False, False)
Source: "{#LegacyX64}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: SelectPayload(False, True)
Source: "{#ModernX86}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: SelectPayload(True, False)
Source: "{#ModernX64}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: SelectPayload(True, True)
#else
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
Name: "{userprograms}\{#DisplayName}"; Filename: "{app}\XRASPlayer.exe"
Name: "{userdesktop}\{#DisplayName}"; Filename: "{app}\XRASPlayer.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#StartupName}"; ValueData: """{app}\XRASPlayer.exe"" --background"; Tasks: autostart

[Run]
Filename: "{app}\XRASPlayer.exe"; Description: "XRAS Player'ı aç ve cihazı eşleştir"; Flags: nowait postinstall skipifsilent

[Code]
#if Profile == "universal"
function SelectPayload(Modern, X64: Boolean): Boolean;
var
  Version: TWindowsVersion;
begin
  GetWindowsVersionEx(Version);
  Result := (Modern = (Version.Major >= 10)) and (X64 = IsWin64);
end;
#endif
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ExistingCommand, ExpectedCommand: String;
begin
  if CurUninstallStep = usUninstall then begin
    ExpectedCommand := '"' + ExpandConstant('{app}\XRASPlayer.exe') + '" --background';
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#StartupName}', ExistingCommand) then
      if ExistingCommand = ExpectedCommand then
        RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#StartupName}');
  end;
end;
// No UninstallDelete: preserve DPAPI settings and ACK journal for reinstall.
