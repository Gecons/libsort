; Inno Setup script. Build:  ISCC /DMyAppVersion=1.0 installer\LibrarySorter.iss   (after PyInstaller has made dist\LibrarySorter)
#ifndef MyAppVersion
  #define MyAppVersion "1.0"
#endif
#define MyAppName "Library Sorter for Steam"

[Setup]
AppId={{B3F1C5E2-7A94-4D2B-9C61-5E0A8D3F7C14}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; per-user install: no administrator rights, no UAC prompt
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\installer-out
OutputBaseFilename=LibrarySorter-Setup-{#MyAppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\LibrarySorter.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; shown before installing: what the program connects to (PRIVACY.md at the repo root)
InfoBeforeFile=..\PRIVACY.md

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\LibrarySorter\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\LibrarySorter.exe"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\LibrarySorter.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LibrarySorter.exe"; Description: "Start {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
// Uninstall leaves the user's settings alone unless they say otherwise. Steam's own files and the backups
// in Steam's folder are never touched here (the program's Tools menu can delete those).
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\LibrarySorter');
    if DirExists(DataDir) and (not UninstallSilent()) then
      if MsgBox('Also delete your saved settings and data (including a saved API key)?' + #13#10 + DataDir + #13#10#13#10 +
                'Steam''s files and your backups are not touched.', mbConfirmation, MB_YESNO) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
