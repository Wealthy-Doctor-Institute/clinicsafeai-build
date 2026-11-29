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
CloseApplications=yes
RestartApplications=no
OutputDir={#OutputDir}
OutputBaseFilename=ClinicSafeAI-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
#ifdef Span
; Only when the program and models do not fit in one 2 GB setup file: Setup.exe plus
; ClinicSafeAI-Setup-<version>-1.bin, kept in the same folder.
DiskSpanning=yes
DiskSliceSize=max
#endif

[Messages]
FinishedLabel=ClinicSafeAI is installed. It starts now; the first start takes up to a minute while it gets ready. Later, open it from the ClinicSafeAI icon on your desktop.

[InstallDelete]
; An update replaces the program and the models completely; the vault is elsewhere and stays.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\models"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\ClinicSafeAI"; Filename: "{app}\ClinicSafeAI.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\ClinicSafeAI"; Filename: "{app}\ClinicSafeAI.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\ClinicSafeAI.exe"; Description: "Start ClinicSafeAI"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
