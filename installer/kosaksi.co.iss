; kosaksi.co for Windows: the installer (Inno Setup 6). Built by .github/workflows/build.yml:
;   iscc /DAppVer=1.10.0 installer\kosaksi.co.iss   ->  installer\Output\kosaksi.co-Setup.exe
; Installs for you only, into your own AppData: no admin prompt, and kosaksi.co can update itself there.

#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
AppId={{6FBFABD3-15EB-5995-8F3A-B8023D2BE9F1}
AppName=kosaksi.co
AppVersion={#AppVer}
AppVerName=kosaksi.co {#AppVer}
AppPublisher=kosaksi.co
AppPublisherURL=https://github.com/shanealvin1904/kosaksi.co
AppSupportURL=https://github.com/shanealvin1904/kosaksi.co/issues
AppUpdatesURL=https://github.com/shanealvin1904/kosaksi.co/releases
VersionInfoVersion={#AppVer}
VersionInfoCompany=kosaksi.co
VersionInfoDescription=kosaksi.co installer
VersionInfoProductName=kosaksi.co
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\kosaksi.co
DisableDirPage=yes
DisableProgramGroupPage=yes
DefaultGroupName=kosaksi.co
UninstallDisplayName=kosaksi.co
UninstallDisplayIcon={app}\kosaksi.co.exe
SetupIconFile=..\assets\icon.ico
OutputBaseFilename=kosaksi.co-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Add a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\kosaksi.co.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\kosaksi.co"; Filename: "{app}\kosaksi.co.exe"
Name: "{userdesktop}\kosaksi.co"; Filename: "{app}\kosaksi.co.exe"; Tasks: desktopicon

[Registry]
; nothing is written here at install; on uninstall the "start with Windows" entry (if you turned it on) goes too
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "kosaksi.co"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\kosaksi.co.exe"; Description: "Open kosaksi.co"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im kosaksi.co.exe"; Flags: runhidden; RunOnceId: "StopKosaksi"
