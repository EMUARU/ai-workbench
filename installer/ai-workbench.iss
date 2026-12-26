; The Windows installer (ADR 0033, docs/setup.md). Built by scripts/build_installer.py.
; For the current user only, without administrator rights. It brings Python and our program;
; the setup page it opens does the rest.

#define Name "AI Workbench"
#define Page Name + " 設定"
#define Marker "ai-workbench.txt"

[Setup]
AppId={{5B0C7C0E-6B0B-4A59-9C0D-0B6E6D6C3A51}
AppName={#Name}
AppVersion={#Version}
AppPublisher=ai-workbench
AppPublisherURL=https://github.com/EMUARU/ai-workbench
DefaultDirName={localappdata}\AIWorkbench
PrivilegesRequired=lowest
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; the folder is only asked for when the usual one cannot be used
DisableDirPage=no
DisableProgramGroupPage=yes
DisableReadyMemo=yes
WizardStyle=modern
SetupIconFile={#Stage}\app.ico
UninstallDisplayIcon={app}\app\app.ico
OutputBaseFilename=AI-Workbench-{#Version}
Compression=lzma2
SolidCompression=yes
CloseApplications=no

[Messages]
SetupAppTitle=安裝 {#Name}
SetupWindowTitle=安裝 %1
UninstallAppFullTitle=移除 %1
ButtonNext=下一步
ButtonInstall=安裝
ButtonCancel=取消
ButtonFinish=完成
ButtonYes=是(&Y)
ButtonNo=否(&N)
WizardReady=準備好了
ReadyLabel1=要把 [name] 裝到這台電腦。
ReadyLabel2b=按「安裝」。只會裝在你自己的帳號裡，不用系統管理員。
WizardSelectDir=選安裝資料夾
SelectDirDesc=平常用的資料夾不能用，請另外選一個。
SelectDirLabel3=要把 [name] 裝到哪裡？
SelectDirBrowseLabel=按「下一步」繼續；要換資料夾就按「瀏覽」。例如 C:\AIWorkbench。
ButtonBrowse=瀏覽(&R)…
ButtonBack=上一步
WizardPreparing=準備中
PreparingDesc=正在準備安裝 [name]。
WizardInstalling=安裝中
InstallingLabel=請稍等一下。
FinishedHeadingLabel=裝好了
FinishedLabel=接下來在設定頁選功能、登入你自己的帳號，大約 5 分鐘。
FinishedLabelNoIcons=接下來在設定頁選功能、登入你自己的帳號，大約 5 分鐘。
ClickFinish=
StatusExtractFiles=複製檔案中…
StatusCreateIcons=建立捷徑中…
StatusRunProgram=快好了…
StatusUninstalling=正在移除 %1…
ExitSetupTitle=還沒裝完
ExitSetupMessage=還沒裝完。現在離開的話，之後要再執行一次安裝檔。%n%n要離開嗎？
ConfirmUninstall=要移除 %1 嗎？
UninstallStatusLabel=正在移除 %1。
UninstalledAll=%1 已經移除。

[Files]
Source: "{#Stage}\python\*"; DestDir: "{app}\app\python"; Flags: recursesubdirs ignoreversion
Source: "{#Stage}\app.ico"; DestDir: "{app}\app"; Flags: ignoreversion
; says that this folder is ours, also after an uninstall that kept the settings
Source: "{#Stage}\{#Marker}"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall

[InstallDelete]
; an older version's files that the new one no longer has
Type: filesandordirs; Name: "{app}\app\python\Lib\site-packages"
; it was a link to a fixed address
Type: files; Name: "{autoprograms}\{#Name}.url"

[Icons]
Name: "{autoprograms}\{#Page}"; Filename: "{app}\app\python\pythonw.exe"; Parameters: "-m ai_workbench.setup --root ""{app}"" wizard"; WorkingDir: "{app}"; IconFilename: "{app}\app\app.ico"
Name: "{autoprograms}\{#Name}"; Filename: "{app}\app\python\pythonw.exe"; Parameters: "-m ai_workbench.setup --root ""{app}"" open"; WorkingDir: "{app}"; IconFilename: "{app}\app\app.ico"

[Run]
Filename: "{app}\app\python\pythonw.exe"; Parameters: "-m ai_workbench.setup --root ""{app}"" wizard"; WorkingDir: "{app}"; Description: "打開設定頁"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\app\python\python.exe"; Parameters: "-m ai_workbench.setup --root ""{app}"" remove"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "remove"

[UninstallDelete]
; programs only: settings, records and memory are in data, state and workspaces
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\logs"

[Code]
{ '' or why this folder cannot be used; the same rule as ai_workbench/setup/layout.py }
function Trouble(Dir: String): String;
var
  I: Integer;
  Found: TFindRec;
begin
  Result := '';
  for I := 1 to Length(Dir) do
    if Pos(Dir[I], '%"!^&<>|$`') > 0 then
    begin
      Result := '資料夾的名稱不能有 ' + Dir[I] + '，請選別的，例如 C:\AIWorkbench。';
      exit;
    end;
  if FileExists(Dir + '\{#Marker}') then
    exit;  { ours }
  if FindFirst(Dir + '\*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        Result := '這個資料夾裡已經有別的東西，請選一個空的或新的。';
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpSelectDir) and (Trouble(WizardDirValue) = '');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Why: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Why := Trouble(WizardDirValue);
    Result := Why = '';
    if not Result then
      SuppressibleMsgBox(Why, mbError, MB_OK, IDOK);
  end;
end;

{ Asks everything of ours to stop. False only when something is still running (3): with any
  other answer the old version is broken, and installing again is what repairs it. }
function Stopped: Boolean;
var
  Python: String;
  Code: Integer;
begin
  Python := ExpandConstant('{app}\app\python\python.exe');
  Result := True;
  if FileExists(Python) then
    if Exec(Python, '-m ai_workbench.setup --root "' + ExpandConstant('{app}') + '" stop',
            '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := Code <> 3;
end;

function InitializeUninstall: Boolean;
begin
  Result := Stopped;
  if not Result then
    SuppressibleMsgBox('設定頁還在安裝，或登入的視窗還開著。做完或關掉後，再移除一次。',
                       mbError, MB_OK, IDOK);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := Trouble(ExpandConstant('{app}'));
  if Result = '' then
    if not Stopped then
      Result := '設定頁還在安裝，或登入的視窗還開著。做完或關掉後，再執行一次安裝檔。';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('你的設定、紀錄和記憶還留在這台電腦，下次安裝會接著用。' + #13#10#13#10 +
              '要一起刪掉嗎？刪掉就救不回來。', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      { by name: never a whole folder that somebody chose }
      DelTree(ExpandConstant('{app}\data'), True, True, True);
      DelTree(ExpandConstant('{app}\state'), True, True, True);
      DelTree(ExpandConstant('{app}\workspaces'), True, True, True);
      DeleteFile(ExpandConstant('{app}\{#Marker}'));
      RemoveDir(ExpandConstant('{app}'));
      DelTree(ExpandConstant('{%USERPROFILE}\.openclaw-ai-workbench'), True, True, True);
    end;
end;
