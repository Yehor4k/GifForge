[Setup]
AppName=GifForge
AppVersion={#AppVer}
DefaultDirName={localappdata}\Programs\GifForge
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=GifForge-Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\GifForge.exe

[Files]
Source: "dist\GifForge\*"; DestDir: "{app}"; Flags: recursesubdirs

[Run]
Filename: "{app}\GifForge.exe"; Flags: nowait; Check: WizardSilent

[Icons]
Name: "{autoprograms}\GifForge"; Filename: "{app}\GifForge.exe"; AppUserModelID: "GifForge"

[UninstallDelete]
Type: files; Name: "{app}\settings.json"
Type: filesandordirs; Name: "{app}\temp"
Type: dirifempty; Name: "{app}"
