; ISCC /DAppVersion=1.3.0 scripts\FarmMods.iss
; The staging directory is prepared from an explicit file list by the release script.
#ifndef AppVersion
  #error Specify /DAppVersion=x.y.z
#endif
#ifndef StageDir
  #define StageDir "..\local\installer-stage"
#endif
#ifndef ChineseMessages
  #if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
    #define ChineseMessages "compiler:Languages\ChineseSimplified.isl"
  #endif
#endif

[Setup]
AppName=FarmMods
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName=FarmMods
VersionInfoProductVersion={#AppVersion}.0
VersionInfoProductTextVersion={#AppVersion}
AppPublisher=coding-eggs
AppPublisherURL=https://github.com/coding-eggs/stardew-manager
AppUpdatesURL=https://github.com/coding-eggs/stardew-manager/releases
SetupIconFile=..\resources\FarmMods.ico
UninstallDisplayIcon={app}\FarmMods.exe,0
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10
DefaultGroupName=FarmMods
AllowNoIcons=yes
DisableProgramGroupPage=yes
DisableDirPage=auto
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
RestartApplications=no
UsePreviousTasks=yes
#ifdef TestRoot
  ; A separate build can exercise installation, upgrade and uninstall without
  ; registering an app or modifying the user's actual Windows integrations.
  #define TestId ExtractFileName(TestRoot)
  #define RegPrefix "Software\FarmModsTest\" + TestId + "\"
  #define DesktopDir TestRoot + "\Desktop"
  #define StartDir TestRoot + "\Programs"
AppId=FarmMods.Test.{#TestId}
AppVerName=FarmMods TEST {#AppVersion}
VersionInfoDescription=FarmMods ISOLATED TEST {#TestId}
DefaultDirName={#TestRoot}\App
OutputDir={#TestRoot}
OutputBaseFilename=FarmMods-Setup-Test
CreateUninstallRegKey=no
CloseApplications=no
ChangesEnvironment=no
ChangesAssociations=no
#else
  #define RegPrefix ""
  #define DesktopDir "{userdesktop}"
  #define StartDir "{userprograms}"
AppId=CodingEggs.FarmMods
DefaultDirName={localappdata}\Programs\FarmMods
OutputDir=..\local\release
OutputBaseFilename=FarmMods-Setup
ChangesEnvironment=yes
ChangesAssociations=yes
#endif

[Languages]
#ifdef ChineseMessages
Name: "zh"; MessagesFile: "{#ChineseMessages}"
#else
Name: "en"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式"
Name: "startmenu"; Description: "创建开始菜单快捷方式"; GroupDescription: "快捷方式"
Name: "addpath"; Description: "将 sdv 添加到当前用户的 PATH，新开终端后生效"; GroupDescription: "当前用户"
Name: "completion"; Description: "启用 sdv 的 PowerShell 5.1 和 7 补全（更新当前用户启动脚本）"; GroupDescription: "当前用户"
Name: "fileassoc"; Description: "用 FarmMods 打开 .fmpack 文件，保留已有默认应用"; GroupDescription: "当前用户"
Name: "autostart"; Description: "登录 Windows 时启动 FarmMods"; GroupDescription: "当前用户"; Flags: unchecked checkedonce
Name: "importportable"; Description: "从便携版导入数据，保留原目录"; GroupDescription: "已有数据"; Flags: unchecked checkedonce

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{#DesktopDir}\FarmMods"; Filename: "{app}\FarmMods.exe"; IconFilename: "{app}\FarmMods.exe"; IconIndex: 0; WorkingDir: "{app}"; Tasks: desktopicon; Check: (not WizardNoIcons) and (not IsAppUpdate)
Name: "{#StartDir}\FarmMods"; Filename: "{app}\FarmMods.exe"; IconFilename: "{app}\FarmMods.exe"; IconIndex: 0; WorkingDir: "{app}"; Tasks: startmenu; Check: (not WizardNoIcons) and (not IsAppUpdate)

[Run]
Filename: "{app}\FarmMods.exe"; Description: "启动 FarmMods"; Flags: postinstall skipifsilent nowait unchecked; Check: CanLaunch
#ifdef TestRoot
Filename: "{app}\bin\sdv.exe"; Parameters: "--version"; Flags: runhidden waituntilterminated; Check: IsAppUpdate
#else
Filename: "{app}\FarmMods.exe"; WorkingDir: "{app}"; Flags: nowait; Check: IsAppUpdate
#endif

[Code]
const
  EnvironmentKey = '{#RegPrefix}Environment';
  InstallerKey = '{#RegPrefix}Software\FarmMods\Installer';
  RunKey = '{#RegPrefix}Software\Microsoft\Windows\CurrentVersion\Run';
  ExtKey = '{#RegPrefix}Software\Classes\.fmpack';
  ChoiceKey = '{#RegPrefix}Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.fmpack\UserChoice';
  PackId = 'FarmMods.ResourcePack';
  PackKey = '{#RegPrefix}Software\Classes\FarmMods.ResourcePack';
  PackName = 'FarmMods 模组资源包';

var
  ImportPage: TInputDirWizardPage;
  ImportFailed, TasksShown: Boolean;

function IsAppUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:FARMMODSUPDATE|}') <> '');
end;

function AppCommand: String;
begin
  Result := ExpandConstant('"{app}\FarmMods.exe"');
end;

function MatchesValue(Key, Name, Expected: String): Boolean;
var
  Current: String;
begin
  Result := RegQueryStringValue(HKCU, Key, Name, Current) and (Current = Expected);
end;

procedure DeleteMatchingValue(Key, Name, Expected: String);
begin
  if MatchesValue(Key, Name, Expected) then
    RegDeleteValue(HKCU, Key, Name);
end;

procedure Warn(Detail: String);
begin
  Log(Detail);
  SuppressibleMsgBox(Detail, mbError, MB_OK, IDOK);
end;

{ Compare expanded path components without expanding or rewriting the stored value. }
function ExpandEnv(Source, Buffer: String; Count: Cardinal): Cardinal;
  external 'ExpandEnvironmentStringsW@kernel32.dll stdcall';

function NormalPath(Value: String): String;
var
  Expanded: String;
  Count: Cardinal;
begin
  if Pos('%', Value) > 0 then begin
    SetLength(Expanded, 32768);
    Count := ExpandEnv(Value, Expanded, Length(Expanded));
    if (Count > 0) and (Count <= 32768) then
      Value := Copy(Expanded, 1, Count - 1);
  end;
  StringChangeEx(Value, '/', '\', True);
  Result := RemoveBackslashUnlessRoot(RemoveQuotes(Trim(Value)));
end;

function HasPath(Value, Folder: String): Boolean;
var
  P: Integer;
begin
  Result := True;
  Value := Value + ';';
  while Value <> '' do begin
    P := Pos(';', Value);
    if CompareText(NormalPath(Copy(Value, 1, P - 1)), Folder) = 0 then
      Exit;
    Delete(Value, 1, P);
  end;
  Result := False;
end;

function ReadPath(var Value: String): Boolean;
begin
  Value := '';
  Result := not RegValueExists(HKCU, EnvironmentKey, 'Path') or
            RegQueryStringValue(HKCU, EnvironmentKey, 'Path', Value);
end;

procedure RemoveOwnedPath;
var
  Value, Folder: String;
  P: Integer;
begin
  Folder := ExpandConstant('{app}\bin');
  if not MatchesValue(InstallerKey, 'AddedPath', Folder) then Exit;
  if not ReadPath(Value) then Exit;
  { Only remove one literal component added by this installer. }
  P := Pos(';' + Folder + ';', ';' + Value + ';');
  if P > 0 then begin
    if P > 1 then P := P - 1;
    Delete(Value, P, Length(Folder) + 1);
    if (Value = '') and MatchesValue(InstallerKey, 'CreatedPath', Folder) then begin
      if not RegDeleteValue(HKCU, EnvironmentKey, 'Path') then Exit;
    end else if not RegWriteStringValue(HKCU, EnvironmentKey, 'Path', Value) then Exit;
  end;
  DeleteMatchingValue(InstallerKey, 'CreatedPath', Folder);
  DeleteMatchingValue(InstallerKey, 'AddedPath', Folder);
  RegDeleteKeyIfEmpty(HKCU, InstallerKey);
end;

function AddUserPath: Boolean;
var
  Value, Folder: String;
  NewValue: Boolean;
begin
  Result := False;
  Folder := ExpandConstant('{app}\bin');
  if not ReadPath(Value) then Exit;
  if HasPath(Value, Folder) then begin
    Result := True;
    Exit;
  end;
  if Value <> '' then Value := Value + ';';
  Value := Value + Folder;
  if Length(Value) >= 32767 then Exit;
  NewValue := not RegValueExists(HKCU, EnvironmentKey, 'Path');
  if not RegWriteStringValue(HKCU, InstallerKey, 'AddedPath', Folder) then Exit;
  if NewValue then begin
    RegWriteStringValue(HKCU, InstallerKey, 'CreatedPath', Folder);
    Result := RegWriteExpandStringValue(HKCU, EnvironmentKey, 'Path', Value);
  end else
    { RegWriteStringValue preserves existing REG_EXPAND_SZ, including raw %variables%. }
    Result := RegWriteStringValue(HKCU, EnvironmentKey, 'Path', Value);
  if not Result then begin
    RegDeleteValue(HKCU, InstallerKey, 'AddedPath');
    RegDeleteValue(HKCU, InstallerKey, 'CreatedPath');
  end;
end;

procedure RemoveAssociation;
begin
  if not MatchesValue(PackKey + '\shell\open\command', '', AppCommand + ' "%1"') then Exit;
  DeleteMatchingValue(ExtKey, '', PackId);
  DeleteMatchingValue(ExtKey + '\OpenWithProgids', PackId, '');
  RegDeleteKeyIfEmpty(HKCU, ExtKey + '\OpenWithProgids');
  RegDeleteKeyIfEmpty(HKCU, ExtKey);
  DeleteMatchingValue(PackKey + '\shell\open\command', '', AppCommand + ' "%1"');
  RegDeleteKeyIfEmpty(HKCU, PackKey + '\shell\open\command');
  RegDeleteKeyIfEmpty(HKCU, PackKey + '\shell\open');
  RegDeleteKeyIfEmpty(HKCU, PackKey + '\shell');
  DeleteMatchingValue(PackKey + '\DefaultIcon', '', AppCommand + ',0');
  RegDeleteKeyIfEmpty(HKCU, PackKey + '\DefaultIcon');
  DeleteMatchingValue(PackKey, '', PackName);
  RegDeleteKeyIfEmpty(HKCU, PackKey);
end;

procedure AddAssociation;
begin
  if RegValueExists(HKCU, PackKey + '\shell\open\command', '') and
     not MatchesValue(PackKey + '\shell\open\command', '', AppCommand + ' "%1"') then begin
    Warn('另一份 FarmMods 已注册资源包打开方式，本次保留原设置。');
    Exit;
  end;
  if not (RegWriteStringValue(HKCU, PackKey, '', PackName) and
          RegWriteStringValue(HKCU, PackKey + '\DefaultIcon', '', AppCommand + ',0') and
          RegWriteStringValue(HKCU, PackKey + '\shell\open\command', '', AppCommand + ' "%1"') and
          RegWriteStringValue(HKCU, ExtKey + '\OpenWithProgids', PackId, '')) then begin
    Warn('未能注册 .fmpack 文件。可以将资源包拖到 FarmMods 图标上打开。');
    Exit;
  end;
  { Windows UserChoice takes priority. Never change it or shadow a machine default. }
  if RegKeyExists(HKCU, ChoiceKey) or RegValueExists(HKCU, ExtKey, '') then Exit;
#ifndef TestRoot
  if RegValueExists(HKCR, '.fmpack', '') then Exit;
#endif
  RegWriteStringValue(HKCU, ExtKey, '', PackId);
end;

procedure InitializeWizard;
begin
  { TNewCheckListBox right-aligns the theme glyph in its check column.
    Leave enough room for a 200% glyph even when the cached width was 100%. }
  WizardForm.TasksList.Offset := ScaleX(12);
  WizardForm.RunList.Offset := ScaleX(12);
  ImportPage := CreateInputDirPage(wpSelectTasks, '从便携版导入', '选择旧版 FarmMods 文件夹',
    '请选择包含 local 文件夹的便携版根目录。导入前请退出游戏和旧版管理器。' +
    '仓库较大时，请预留足够空间并耐心等待。', False, '');
  ImportPage.Add('便携版根目录');
  ImportPage.Values[0] := ExpandConstant('{param:PORTABLE|}');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpSelectTasks) and not TasksShown then begin
    TasksShown := True;
    if MatchesValue(RunKey, 'FarmMods', AppCommand) and
       (ExpandConstant('{param:TASKS|unset}') = 'unset') and
       (ExpandConstant('{param:MERGETASKS|unset}') = 'unset') then
      WizardSelectTasks('autostart');
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = ImportPage.ID) and not WizardIsTaskSelected('importportable');
end;

function ReadyToReplace(Path: String): Boolean;
var
  Stream: TFileStream;
begin
  try
    Stream := TFileStream.Create(Path, fmOpenReadWrite or fmShareExclusive);
    Stream.Free;
    Result := True;
  except
    Result := False;
  end;
end;

function CheckAppUpdate(Folder: String): String;
var
  Marker: AnsiString;
  Attempt: Integer;
begin
  Result := '原安装记录已变化，请重新打开 FarmMods 检查更新。';
  if not LoadStringFromFile(Folder + '\farmmods.install', Marker) then Exit;
  if Trim(String(Marker)) <> ExpandConstant('{param:FARMMODSUPDATE|}') then Exit;
  Result := '程序仍被占用，请关闭其他 FarmMods 和 sdv 窗口后重试。';
  for Attempt := 1 to 100 do begin
    if ReadyToReplace(Folder + '\FarmMods.exe') and
       ReadyToReplace(Folder + '\bin\sdv.exe') then begin
      Result := '';
      Exit;
    end;
    Sleep(150);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Folder, Source, DataDir: String;
begin
  Result := '';
  Folder := ExpandConstant('{app}');
  DataDir := ExpandConstant('{localappdata}\FarmMods\');
  if Pos(Uppercase(DataDir), Uppercase(AddBackslash(ExpandFileName(Folder)))) = 1 then
    Result := '安装目录不能位于 FarmMods 用户数据目录内，请选择其他位置。'
  else if DirExists(Folder + '\local') or
      (FileExists(Folder + '\FarmMods.exe') and not FileExists(Folder + '\farmmods.install')) then
    Result := '该目录已有其他版本或便携版数据，请选择独立的安装目录。'
  else if IsAppUpdate then
    Result := CheckAppUpdate(Folder)
  else if WizardIsTaskSelected('addpath') and (Pos(';', Folder) > 0) then
    Result := '要将 sdv 添加到 PATH，请使用不含分号的安装目录。'
  else if WizardIsTaskSelected('importportable') then begin
    Source := RemoveBackslashUnlessRoot(Trim(ImportPage.Values[0]));
    if (Source = '') or (Pos('"', Source) > 0) or
       not DirExists(AddBackslash(Source) + 'local') then
      Result := '请选择包含 local 文件夹的旧版 FarmMods 根目录。';
  end;
end;

procedure ImportPortable;
var
  Code: Integer;
  Params: String;
begin
  WizardForm.StatusLabel.Caption := '正在导入便携版数据，请等待复制完成…';
  Params := 'migrate-portable "' + RemoveBackslashUnlessRoot(Trim(ImportPage.Values[0])) + '"';
  if not Exec(ExpandConstant('{app}\bin\sdv.exe'), Params, ExpandConstant('{app}'),
              SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then begin
    ImportFailed := True;
    Warn('FarmMods 已安装，但便携版数据导入失败。请检查可用空间并确认目标数据目录为空。' + #13#10 +
         '在新终端运行 sdv ' + Params + ' 可查看具体原因。');
  end;
end;

function CanLaunch: Boolean;
begin
  Result := not ImportFailed;
end;

procedure ConfigureCompletion(Enable: Boolean);
var
  Params, Detail: String;
  Code: Integer;
begin
  if Enable then begin
    Params := 'completion powershell --install';
    Detail := '未能启用 PowerShell 补全。可在终端运行 sdv completion powershell --install 查看原因。';
  end else begin
    if not FileExists(ExpandConstant('{app}\resources\sdv-completion.ps1')) then Exit;
    Params := 'completion powershell --uninstall';
    Detail := '未能移除 PowerShell 补全。请检查当前用户启动脚本中的 FarmMods sdv 标记。';
  end;
#ifdef TestRoot
  Params := Params + ' --documents "{#TestRoot}\Documents"';
#endif
  if not Exec(ExpandConstant('{app}\bin\sdv.exe'), Params, ExpandConstant('{app}'),
              SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then Warn(Detail);
end;

function GetCustomSetupExitCode: Integer;
begin
  if ImportFailed then Result := 12 else Result := 0;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep <> ssPostInstall) or IsAppUpdate then Exit;
  if WizardIsTaskSelected('addpath') then begin
    if not AddUserPath then Warn('无法设置用户 PATH。仍可从安装目录的 bin 文件夹运行 sdv.exe。');
  end else RemoveOwnedPath;
  if WizardIsTaskSelected('fileassoc') then AddAssociation else RemoveAssociation;
  if WizardIsTaskSelected('autostart') then begin
    if RegValueExists(HKCU, RunKey, 'FarmMods') then begin
      if not MatchesValue(RunKey, 'FarmMods', AppCommand) then
        Warn('已有其他同名启动项，本次保留原设置。');
    end else if not RegWriteStringValue(HKCU, RunKey, 'FarmMods', AppCommand) then
      Warn('无法设置开机启动，请在 FarmMods 设置中重试。');
  end else if TasksShown or (ExpandConstant('{param:TASKS|unset}') <> 'unset') then
    DeleteMatchingValue(RunKey, 'FarmMods', AppCommand);
  if WizardIsTaskSelected('importportable') then ImportPortable;
  ConfigureCompletion(WizardIsTaskSelected('completion'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then Exit;
  ConfigureCompletion(False);
  RemoveOwnedPath;
  RemoveAssociation;
  DeleteMatchingValue(RunKey, 'FarmMods', AppCommand);
end;
