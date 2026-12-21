#define AppName "TextRework AI"
#define AppVersion "6.3.0"
#define AppExe "TextReworkAI.exe"

[Setup]
AppId={{A1F88083-DB61-423B-85D4-1200FE96FB9C}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\TextRework AI
DefaultGroupName=TextRework AI
OutputDir=output
OutputBaseFilename=TextRework-AI-Setup
PrivilegesRequired=lowest
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
SetupLogging=yes

[Files]
Source: "dist\TextReworkAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительные ярлыки"; Flags: checkedonce

[Icons]
Name: "{autoprograms}\TextRework AI"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\TextRework AI"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить TextRework AI"; Flags: postinstall nowait skipifsilent
