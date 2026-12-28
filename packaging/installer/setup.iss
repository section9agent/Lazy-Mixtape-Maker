; The Windows installer, made with Inno Setup (see .github/workflows/build.yml):
;   ISCC /DVersion=7.7 /DOutput=LazyMixtapeMaker-Windows-Setup packaging\installer\setup.iss
; It installs for the current user only, without an administrator, in a folder that the app's own updater can write to.
; Settings, visuals and projects are never in the app's folder: they're in %APPDATA%\LazyMixtapeMaker and wherever they were saved.
#ifndef Version
  #define Version "0.0"
#endif
#ifndef Output
  #define Output "LazyMixtapeMaker-Windows-Setup"
#endif
#define App "Lazy Mixtape Maker"
#define Exe "LazyMixtapeMaker.exe"
#define Page "https://github.com/section9agent/Lazy-Mixtape-Maker"

[Setup]
; (the same for the normal and the Stems version: installing one replaces the other)
AppId={{6E1B0E57-7C0B-4C55-9C0E-5A9A1D6F2B71}
AppName={#App}
AppVersion={#Version}
AppVerName={#App} {#Version}
AppPublisher=Section 9
AppPublisherURL={#Page}
AppSupportURL={#Page}/issues
AppUpdatesURL={#Page}/releases
UninstallDisplayName={#App}
UninstallDisplayIcon={app}\{#Exe}
DefaultDirName={localappdata}\Programs\{#App}
DefaultGroupName={#App}
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=LazyMixtapeMaker.Running
CloseApplications=yes
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
OutputDir=..\..\artifacts-to-upload
OutputBaseFilename={#Output}
SetupIconFile=..\icon.ico
WizardStyle=modern dark
WizardImageFile=side.png
WizardSmallImageFile=top.png
VersionInfoDescription={#App} installer

[Messages]
WelcomeLabel1=Welcome to [name]
WelcomeLabel2=This installs [name/ver] on your computer.%n%nIf you've used it before, your settings, visuals and projects are kept, and the app finds them by itself.
FinishedLabel=[name] is installed. It's in your Start menu, and double-clicking a mix opens it too.%n%nIf you have an older copy that you unzipped yourself, you can delete its folder.

[Tasks]
Name: desktopicon; Description: "Put a shortcut on the desktop"

[InstallDelete]
; What an older version had and this one doesn't. (Only in a folder that is the app's.)
Type: filesandordirs; Name: "{app}\_internal"; Check: IsOurs
Type: filesandordirs; Name: "{app}\_internal.lmm-new"
Type: filesandordirs; Name: "{app}\_internal.lmm-old"

[Files]
Source: "..\..\dist\LazyMixtapeMaker\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#App}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#App}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Exe}"; Parameters: "--register-files"; StatusMsg: "Setting up the file icons..."
Filename: "{app}\{#Exe}"; Description: "Start {#App}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\{#Exe}"; Parameters: "--unregister-files"; RunOnceId: "files"; Flags: skipifdoesntexist

[UninstallDelete]
; (the app's updater replaces these, so they aren't all in the installer's own list)
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#Exe}"
Type: dirifempty; Name: "{app}"

[Code]
function IsOurs: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\{#Exe}'));
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and not UninstallSilent and DirExists(ExpandConstant('{userappdata}\LazyMixtapeMaker')) then
    if MsgBox('Delete your settings and visuals too?' + #13#10#13#10 +
              'That''s everything the app keeps for itself: your settings, the shaders and MilkDrop presets you added, downloaded models, ' +
              'and the stems of older or unsaved mixes. Choose No if you might install it again.' + #13#10#13#10 +
              'Your saved projects, songs and exports are never deleted.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{userappdata}\LazyMixtapeMaker'), True, True, True);
      RegDeleteKeyIncludingSubkeys(HKCU, 'Software\LazyMixtapeMaker');
    end;
end;
