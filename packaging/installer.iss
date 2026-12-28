; Inno Setup 安装脚本：编译时用 ISCC /DBranch=main|lite /DAppVersion=x.y.z 传入参数。
#ifndef Branch
  #define Branch "lite"
#endif
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#if Branch == "main"
  #define MyAppId "{{8F3C2A6E-7A1B-4E5C-9D2F-1C4B6A8E0F11}"
  #define MyAppName "QQ消息提醒 - main"
#else
  #define MyAppId "{{5D7E9B21-3C4A-4F6D-8E10-2A9B7C5D3E22}"
  #define MyAppName "QQ消息提醒 - lite"
#endif

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
DefaultDirName={localappdata}\Programs\QQAlert-{#Branch}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=QQ消息提醒-{#Branch}-Setup-{#AppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\QQAlert.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion={#AppVersion}.0

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce
Name: "autostart"; Description: "开机自启动（登录 Windows 后自动运行）"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
Source: "..\dist\QQAlert\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\QQAlert.exe"; WorkingDir: "{app}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\QQAlert.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\QQAlert.exe"; WorkingDir: "{app}"; Tasks: autostart

[Run]
Filename: "{app}\QQAlert.exe"; Description: "立即运行 {#MyAppName}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{userstartup}\{#MyAppName}.lnk"
