; NOVA Launcher - Inno Setup 6 script.
; Compile with build_setup.bat (adds a UTF-8 BOM so Cyrillic strings are read correctly).

#ifndef MyAppVersion
  #define MyAppVersion "1.0.2"
#endif
#define MyAppName "NOVA Launcher"
#define MyAppPublisher "NOVA Launcher"
#define MyAppExeName "NOVA Launcher.exe"

[Setup]
AppId={{B7C3E1A4-5D2F-4E8B-9A61-3F0C7D2E48A5}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Setup
DefaultDirName={autopf}\NOVA Launcher
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
MinVersion=10.0
OutputDir=dist
OutputBaseFilename=NOVALauncher-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
InfoBeforeFile=legal_notice.txt
AppMutex=NOVA_Minecraft_Launcher_SingleInstance
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=auto
LanguageDetectionMethod=uilanguage

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
russian.AsciiPath=Путь установки не должен содержать русские или другие не-латинские буквы.%nВыберите папку без кириллицы, например C:\NOVA Launcher.
english.AsciiPath=The install path must not contain non-Latin characters.%nChoose a path such as C:\NOVA Launcher.
russian.RemoveUserData=Удалить также настройки (config.json) и игровые файлы (.minecraft: миры, моды, версии)?%n%nНажмите «Нет», чтобы сохранить их.
english.RemoveUserData=Also remove settings (config.json) and game files (.minecraft: worlds, mods, versions)?%n%nChoose No to keep them.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; A running or stale copy must not leave old web/UI files behind: the whole
; bundled runtime is replaced, while config.json, logs and .minecraft stay.
Type: files; Name: "{app}\NOVA-Launcher.exe"
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\assets"

[Dirs]
; The launcher is portable: config.json, logs and .minecraft live next to the exe,
; so the installed folder must stay writable for the ordinary user account.
Name: "{app}"; Permissions: users-modify

[Files]
; The user's personal config, logs and temporary caches must never be shipped.
Source: "dist\NOVA Launcher\*"; DestDir: "{app}"; \
  Excludes: "\config.json,\config.json.*,\versions_cache.json,\skins_local.json,\launcher.log,\launcher.log.*,\bootstrap.log,\logs\*,\temp\*,\skins_cache\*,\.minecraft\*,*.log,*.tmp,*.part,__pycache__\*"; \
  Flags: ignoreversion recursesubdirs createallsubdirs
Source: "legal_notice.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\temp"
Type: filesandordirs; Name: "{app}\skins_cache"
Type: files; Name: "{app}\*.log"
Type: files; Name: "{app}\versions_cache.json"

[Code]
function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
begin
  // The old build may still be running and holding the single-instance mutex,
  // which makes the freshly installed exe silently exit and the user keeps
  // seeing the stale window.  Force-close it before anything is copied.
  Exec('taskkill.exe', '/f /im "{#MyAppExeName}"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(300);
  Result := True;
end;

function IsAscii(const S: String): Boolean;
var
  I: Integer;
begin
  Result := True;
  for I := 1 to Length(S) do
    if Ord(S[I]) > 127 then
    begin
      Result := False;
      Exit;
    end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
    if not IsAscii(WizardDirValue) then
    begin
      MsgBox(CustomMessage('AsciiPath'), mbError, MB_OK);
      Result := False;
    end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if not UninstallSilent then
      if MsgBox(CustomMessage('RemoveUserData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(ExpandConstant('{app}\.minecraft'), True, True, True);
        DeleteFile(ExpandConstant('{app}\config.json'));
        DeleteFile(ExpandConstant('{app}\skins_local.json'));
        DelTree(ExpandConstant('{app}'), True, True, True);
      end;
  end;
end;
