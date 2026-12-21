#define AppName "TextRework AI"
#define AppVersion "6.4.0"
#define AppExe "TextReworkAI.exe"

[Setup]
AppId={{A8C90BF1-5F21-4DC2-B7B8-99B64C3362E5}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\TextRework AI Desktop 6.4
DefaultGroupName=TextRework AI Desktop
OutputDir=output
OutputBaseFilename=TextRework-AI-6.4-Setup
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
Name: "{autoprograms}\TextRework AI 6.4"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\TextRework AI 6.4"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить TextRework AI"; Flags: postinstall nowait skipifsilent
