#ifndef AppVersion
  #define AppVersion "2.1.104-beta"
#endif
#ifndef Payload
  #define Payload "..\windows-final\dist\InvestmentsCompanion"
#endif
#ifndef Marker
  #define Marker "current-version.txt"
#endif
#define ProductName "Investments Companion"
#define AppExe "InvestmentsCompanion.exe"
#define VersionDir "App\" + AppVersion

[Setup]
AppId={{F4F1CF5A-4CFC-4A97-94A8-E2751E4C6B41}
AppName={#ProductName}
AppVersion={#AppVersion}
AppPublisher=JARVIS Investments
DefaultDirName={autopf}\{#ProductName}
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#VersionDir}\{#AppExe},0
SetupIconFile=..\invest_portfolio\assets\investments.ico
OutputDir=release
OutputBaseFilename=Investments-Companion-{#AppVersion}-Setup-x64-2026-12-07
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AllowCancelDuringInstall=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "autostart"; Description: "Запускать Investments Companion при входе в Windows"; Flags: unchecked

[Dirs]
Name: "{app}\Update"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}\{#VersionDir}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Marker}"; DestDir: "{app}"; DestName: "current-version.txt"; Flags: ignoreversion

[Icons]
Name: "{commondesktop}\{#ProductName}"; Filename: "{app}\{#VersionDir}\{#AppExe}"; WorkingDir: "{app}\{#VersionDir}"; IconFilename: "{app}\{#VersionDir}\{#AppExe}"; IconIndex: 0
Name: "{commonprograms}\{#ProductName}"; Filename: "{app}\{#VersionDir}\{#AppExe}"; WorkingDir: "{app}\{#VersionDir}"; IconFilename: "{app}\{#VersionDir}\{#AppExe}"; IconIndex: 0
Name: "{commonstartup}\{#ProductName}"; Filename: "{app}\{#VersionDir}\{#AppExe}"; WorkingDir: "{app}\{#VersionDir}"; IconFilename: "{app}\{#VersionDir}\{#AppExe}"; IconIndex: 0; Tasks: autostart

[InstallDelete]
Type: files; Name: "{commonstartup}\{#ProductName}.lnk"; Tasks: not autostart

[Run]
Filename: "{app}\{#VersionDir}\{#AppExe}"; Description: "Открыть Investments Companion"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallDelete]
Type: files; Name: "{app}\Open Companion.cmd"
Type: files; Name: "{app}\setup.lock"
Type: files; Name: "{app}\current-version.pending"
Type: files; Name: "{app}\current-version.txt"
Type: filesandordirs; Name: "{app}\App"
Type: dirifempty; Name: "{app}\Update"


