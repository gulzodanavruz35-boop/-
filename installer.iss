#define AppName "TextRework AI"
#define AppVersion "7.1.0"
#define AppExe "TextReworkAI.exe"

[Setup]
AppId={{8F958F47-FB4C-4795-B142-ED8A124FA580}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\TextRework AI Desktop 7.1
DefaultGroupName=TextRework AI Desktop
OutputDir=output
OutputBaseFilename=TextRework-AI-7.1-Setup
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
Name: "{autoprograms}\TextRework AI 7.1"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\TextRework AI 7.1"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить TextRework AI"; Flags: postinstall nowait skipifsilent
