#define AppName "Railway Crossing AI System"
#define AppVersion "1.4.4"
#define AppExeName "RailwayCrossingAI.exe"

[Setup]
AppId={{D7E4C1B2-9A31-4F6C-8B0E-2C5F7A91D310}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} v{#AppVersion}
AppPublisher=Railway Crossing AI
DefaultDirName={autopf}\RailwayCrossingAI
DefaultGroupName={#AppName}
OutputDir=..\dist\installer
OutputBaseFilename=RailwayCrossingAI-Setup-v{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
UninstallDisplayIcon={app}\{#AppExeName}
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Buat ikon di Desktop"; GroupDescription: "Ikon tambahan:"

[Files]
Source: "..\dist\RailwayCrossingAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Jalankan Railway Crossing AI System"; Flags: postinstall skipifsilent
