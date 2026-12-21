#define AppName "TextRework AI"
#define AppVersion "8.0.0"
#define AppExe "TextReworkAI.exe"

[Setup]
AppId={{BFC2C487-53CB-4F66-8F44-250BD32AA7F1}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\TextRework AI Desktop 8.0
DefaultGroupName=TextRework AI Desktop
OutputDir=output
OutputBaseFilename=TextRework-AI-8.0-Setup
PrivilegesRequired=lowest
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
SetupLogging=yes
CloseApplications=yes
RestartApplications=no

[Files]
Source: "dist\TextReworkAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительные ярлыки"; Flags: checkedonce

[Icons]
Name: "{autoprograms}\TextRework AI 8.0"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\TextRework AI 8.0"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить TextRework AI"; Flags: postinstall nowait skipifsilent
