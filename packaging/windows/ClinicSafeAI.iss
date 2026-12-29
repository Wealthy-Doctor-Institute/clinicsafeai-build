; Windows installer for ClinicSafeAI (spec R1.1, R1.4, R1.5; decision D-34).
;
; One file, no choices: double-click, ClinicSafeAI is installed for the signed-in user (no
; administrator rights), a desktop and Start-menu shortcut are made, and the app starts.
; Silent install for clinic IT (R1.4):  ClinicSafeAI-Setup-<version>.exe /VERYSILENT /SUPPRESSMSGBOXES
;
; Built by scripts/build_installer.py from dist\ClinicSafeAI (the PyInstaller app with its checked
; models folder next to ClinicSafeAI.exe). Do not run ISCC by hand: the script passes the defines.
;   /DAppVersion=1.2.0  /DSourceDir=<dist\ClinicSafeAI>  /DOutputDir=<dist\installer>  [/DSpan=1]
;
; The vault (%LOCALAPPDATA%\ClinicSafeAI) is a different folder from the program
; (%LOCALAPPDATA%\Programs\ClinicSafeAI), so updating or removing the program never touches it.
; Unsigned until decision D-4: SmartScreen asks once ("More info", then "Run anyway").

#ifndef AppVersion
  #error AppVersion is required (scripts/build_installer.py passes it)
#endif
#ifndef SourceDir
  #error SourceDir is required (scripts/build_installer.py passes it)
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist\installer"
#endif

[Setup]
AppId={{6E0B9C1A-4F3D-4E8B-9A57-2C8D1F0B7A31}
AppName=ClinicSafeAI
AppVersion={#AppVersion}
AppVerName=ClinicSafeAI {#AppVersion}
AppPublisher=Wealthy Doctor Institute
DefaultDirName={localappdata}\Programs\ClinicSafeAI
PrivilegesRequired=lowest
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=no
AllowNoIcons=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\..\app\launcher\assets\icon.ico
UninstallDisplayIcon={app}\ClinicSafeAI.exe
UninstallDisplayName=ClinicSafeAI
; An update over the open app: its engine is a second program without a window, which Windows ends only by force, and the
; window asks "Quit?" first. With "yes" Setup went on with files in use. Setup still asks before it closes anything.
CloseApplications=force
RestartApplications=no
OutputDir={#OutputDir}
OutputBaseFilename=ClinicSafeAI-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
#ifdef Span
; Keep every .bin below the release workflow's 2,000,000,000 byte limit.
DiskSpanning=yes
DiskSliceSize=1900000000
#endif

[Messages]
ConfirmUninstall=Remove %1 from this computer?%n%nThe names it saved stay on this computer, encrypted, and are there again if you install it later.%n%nIf this computer is the clinic's server, the server goes on working.
FinishedLabel=ClinicSafeAI is installed. It starts now; the first start takes up to a minute while it gets ready. Later, open it from the ClinicSafeAI icon on your desktop.

[InstallDelete]
; An update replaces the program and the models completely; the vault is elsewhere and stays.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\models"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\ClinicSafeAI"; Filename: "{app}\ClinicSafeAI.exe"; WorkingDir: "{app}"
; For one computer of the clinic (D-62, docs/install/SERVER.md): asks first, then for administrator rights.
Name: "{autoprograms}\ClinicSafeAI clinic server"; Filename: "{app}\ClinicSafeAI.exe"; Parameters: "--clinic-server install"; WorkingDir: "{app}"; Comment: "Make this computer the clinic's server"
Name: "{autodesktop}\ClinicSafeAI"; Filename: "{app}\ClinicSafeAI.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\ClinicSafeAI.exe"; Description: "Start ClinicSafeAI"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
