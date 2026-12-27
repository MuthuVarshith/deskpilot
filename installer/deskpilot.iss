; The installer for Windows, made by tools/build_installer.py. Described in docs/INSTALLER.md.
; It passes Version, and App: the folder with everything to install.

[Setup]
AppId=DeskPilot
AppName=DeskPilot
AppVersion={#Version}
AppVerName=DeskPilot {#Version}
VersionInfoVersion={#Version}
; Only for the user who runs it, so no administrator is needed.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\DeskPilot
DisableDirPage=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; The program holds this name while it runs. Installing and removing then ask to quit it first.
AppMutex=DeskPilotRunning
CloseApplications=no
OutputBaseFilename=DeskPilot-Setup-{#Version}
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
SetupIconFile=..\src\deskpilot\shell\deskpilot.ico
UninstallDisplayIcon={app}\src\deskpilot\shell\deskpilot.ico

[Messages]
ConfirmUninstall=Remove %1 from this computer?%n%nYour own data stays: the folder AppData\Local\DeskPilot, the files DeskPilot made for you, and the key in Windows Credential Manager.

; The user's data is in %LOCALAPPDATA%\DeskPilot and is never touched. Both lists name only
; folders of the program itself, so a file from an older version does not stay behind.
[InstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\desktop"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\desktop"

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\DeskPilot\DeskPilot"; Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m deskpilot"; WorkingDir: "{app}"; IconFilename: "{app}\src\deskpilot\shell\deskpilot.ico"
Name: "{userprograms}\DeskPilot\Set up DeskPilot"; Filename: "{app}\python\python.exe"; Parameters: "-X utf8 -m deskpilot.setup"; WorkingDir: "{app}"; IconFilename: "{app}\src\deskpilot\shell\deskpilot.ico"
Name: "{userprograms}\DeskPilot\Uninstall DeskPilot"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\python\python.exe"; Parameters: "-X utf8 -m deskpilot.setup"; WorkingDir: "{app}"; Description: "Set up the AI model now"; Flags: postinstall skipifsilent
Filename: "{app}\python\pythonw.exe"; Parameters: "-X utf8 -m deskpilot"; WorkingDir: "{app}"; Description: "Start DeskPilot"; Flags: postinstall nowait skipifsilent
