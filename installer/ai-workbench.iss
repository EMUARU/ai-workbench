; The Windows installer (ADR 0033, docs/setup.md). Built by scripts/build_installer.py.
; For the current user only, without administrator rights. It brings Python and our program;
; the setup page it opens does the rest.

#define Name "AI Workbench"
#define Page Name + " 設定"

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
DisableDirPage=yes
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

[InstallDelete]
; an older version's files that the new one no longer has
Type: filesandordirs; Name: "{app}\app\python\Lib\site-packages"

[Icons]
Name: "{autoprograms}\{#Page}"; Filename: "{app}\app\python\pythonw.exe"; Parameters: "-m ai_workbench.setup --root ""{app}"" wizard"; WorkingDir: "{app}"; IconFilename: "{app}\app\app.ico"
Name: "{autoprograms}\{#Name}"; Filename: "http://localhost:8765/"; IconFilename: "{app}\app\app.ico"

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
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Python: String;
  Code: Integer;
begin
  Result := '';
  Python := ExpandConstant('{app}\app\python\python.exe');
  { an update: Windows cannot replace a program that is running }
  if FileExists(Python) then
    if not Exec(Python, '-m ai_workbench.setup --root "' + ExpandConstant('{app}') + '" stop',
                '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      Result := '舊的版本還在執行，關不掉。請重新開機後再執行一次安裝檔。';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('你的設定、紀錄和記憶還留在這台電腦，下次安裝會接著用。' + #13#10#13#10 +
              '要一起刪掉嗎？刪掉就救不回來。', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{app}'), True, True, True);
      DelTree(ExpandConstant('{%USERPROFILE}\.openclaw-ai-workbench'), True, True, True);
    end;
end;
