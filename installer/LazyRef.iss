[Setup]
AppId={{2F232A3B-E2AF-4011-91C8-C469D439F4FE}
AppName=LazyRef Hybrid
AppVersion={#AppVersion}
AppPublisher=LazyRef Hybrid
DefaultDirName={localappdata}\Programs\LazyRefHybrid
DefaultGroupName=LazyRef Hybrid
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
MinVersion=10.0.19045
SetupArchitecture=x64
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
SetupIconFile={#Payload}\LazyRef.ico
UninstallDisplayIcon={app}\LazyRef.ico
OutputDir={#OutputDir}
OutputBaseFilename=LazyRefHybrid-{#AppVersion}-Windows-x64-Setup
VersionInfoVersion={#AppVersion}

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\LazyRef Hybrid"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -X utf8 ""{app}\app.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\LazyRef.ico"
Name: "{group}\Third-party notices"; Filename: "{app}\THIRD_PARTY_NOTICES.txt"

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -X utf8 ""{app}\app.pyw"""; WorkingDir: "{app}"; Description: "Launch LazyRef Hybrid"; Flags: nowait postinstall skipifsilent
