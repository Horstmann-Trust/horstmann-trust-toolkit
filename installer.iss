; Horstmann Trust Toolkit installer — bundles StudbookQC, PedigreeGen and the
; launcher into one shared installation (single _internal payload).
;
; Build: iscc installer.iss   (after build_installer.bat merges the
; three onedir builds into dist_merged\HTToolkit)

#define AppName "Horstmann Trust Toolkit"
#define AppVersion "1.7.4"
#define AppPublisher "Horstmann Trust"

[Setup]
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppId={{7C9E1B2A-4F6D-4E8A-9B3C-2D5F8E1A6C07}
; install to per-user Program Files — no admin prompt needed
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
OutputDir=installer_output
OutputBaseFilename=HTToolkit-{#AppVersion}-setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; close running copies before overwriting + relaunch them after
CloseApplications=force
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "dist_merged\HTToolkit\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Horstmann Trust Toolkit"; Filename: "{app}\HTToolkit.exe"
Name: "{group}\Studbook QC"; Filename: "{app}\StudbookQC.exe"
Name: "{group}\Pedigree Genetics"; Filename: "{app}\PedigreeGen.exe"
Name: "{autodesktop}\Horstmann Trust Toolkit"; Filename: "{app}\HTToolkit.exe"; \
    Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; \
    GroupDescription: "Additional icons:"; Flags: unchecked

[Run]
Filename: "{app}\HTToolkit.exe"; Description: "Launch Horstmann Trust Toolkit"; \
    Flags: nowait postinstall skipifsilent shellexec
