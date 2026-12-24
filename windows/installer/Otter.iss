; Compiled by build.ps1, which passes AppVersion and Stage.
; Installs for the current user only. Only the virtual display driver needs an administrator.
[Setup]
AppId={{7B0C5B0E-6C1B-4F0E-9B53-0D3C2F6A9E41}
AppName=Otter
AppVersion={#AppVersion}
AppPublisher=rokpolar
AppPublisherURL=https://github.com/rokpolar/otter
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Otter
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=Otter-{#AppVersion}-windows-x64-setup
SetupIconFile=..\Otter\Assets\Otter.ico
UninstallDisplayIcon={app}\Otter.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; StopOtter below does this. Restart Manager would not give Otter time to put the display back.
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
en.DisplayDriver=Install the virtual display driver (needed for Extend; Windows asks for an administrator)
en.DisplayDriverMissing=The virtual display driver was not installed. Mirroring works without it. To use Extend, run this setup again.
en.DisplayDriverLeft=The virtual display driver was not removed. To remove it, uninstall "Virtual Display Driver" in Device Manager.
ko.DisplayDriver=가상 디스플레이 드라이버 설치(화면 확장에 필요, Windows가 관리자 승인을 묻습니다)
ko.DisplayDriverMissing=가상 디스플레이 드라이버를 설치하지 못했습니다. 미러링은 그대로 쓸 수 있습니다. 화면 확장을 쓰려면 설치 파일을 다시 실행하십시오.
ko.DisplayDriverLeft=가상 디스플레이 드라이버를 제거하지 못했습니다. 제거하려면 장치 관리자에서 "Virtual Display Driver"를 제거하십시오.
ja.DisplayDriver=仮想ディスプレイドライバーをインストールする(画面の拡張に必要。管理者の許可を求められます)
ja.DisplayDriverMissing=仮想ディスプレイドライバーをインストールできませんでした。ミラーリングはそのまま使えます。拡張を使うには、このセットアップをもう一度実行してください。
ja.DisplayDriverLeft=仮想ディスプレイドライバーを削除できませんでした。デバイス マネージャーで "Virtual Display Driver" を削除してください。
de.DisplayDriver=Treiber für virtuellen Bildschirm installieren (für Erweitern nötig; Windows fragt nach einem Administrator)
de.DisplayDriverMissing=Der Treiber für den virtuellen Bildschirm wurde nicht installiert. Spiegeln funktioniert auch ohne ihn. Führe dieses Setup erneut aus, um Erweitern zu nutzen.
de.DisplayDriverLeft=Der Treiber für den virtuellen Bildschirm wurde nicht entfernt. Entferne "Virtual Display Driver" im Geräte-Manager.
es.DisplayDriver=Instalar el controlador de pantalla virtual (necesario para Extender; Windows pedirá un administrador)
es.DisplayDriverMissing=No se instaló el controlador de pantalla virtual. Duplicar funciona sin él. Para usar Extender, vuelve a ejecutar este instalador.
es.DisplayDriverLeft=No se quitó el controlador de pantalla virtual. Para quitarlo, desinstala "Virtual Display Driver" en el Administrador de dispositivos.
fr.DisplayDriver=Installer le pilote d'écran virtuel (nécessaire pour Étendre ; Windows demande un administrateur)
fr.DisplayDriverMissing=Le pilote d'écran virtuel n'a pas été installé. La recopie fonctionne sans lui. Pour utiliser Étendre, relancez cette installation.
fr.DisplayDriverLeft=Le pilote d'écran virtuel n'a pas été supprimé. Pour le supprimer, désinstallez « Virtual Display Driver » dans le Gestionnaire de périphériques.
it.DisplayDriver=Installa il driver dello schermo virtuale (necessario per Estendi; Windows chiede un amministratore)
it.DisplayDriverMissing=Il driver dello schermo virtuale non è stato installato. La duplicazione funziona anche senza. Per usare Estendi, esegui di nuovo questa installazione.
it.DisplayDriverLeft=Il driver dello schermo virtuale non è stato rimosso. Per rimuoverlo, disinstalla "Virtual Display Driver" in Gestione dispositivi.
pt.DisplayDriver=Instalar o driver de tela virtual (necessário para Estender; o Windows pede um administrador)
pt.DisplayDriverMissing=O driver de tela virtual não foi instalado. O espelhamento funciona sem ele. Para usar Estender, execute este instalador novamente.
pt.DisplayDriverLeft=O driver de tela virtual não foi removido. Para removê-lo, desinstale "Virtual Display Driver" no Gerenciador de Dispositivos.
ru.DisplayDriver=Установить драйвер виртуального экрана (нужен для расширения; Windows запросит права администратора)
ru.DisplayDriverMissing=Драйвер виртуального экрана не установлен. Повтор экрана работает и без него. Чтобы использовать расширение, запустите эту установку ещё раз.
ru.DisplayDriverLeft=Драйвер виртуального экрана не удалён. Чтобы удалить его, удалите "Virtual Display Driver" в диспетчере устройств.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"
Name: "displaydriver"; Description: "{cm:DisplayDriver}"; Check: NeedsDisplayDriver

[InstallDelete]
; Files an older version had must not stay importable.
Type: filesandordirs; Name: "{app}\SidecarRuntime"
Type: filesandordirs; Name: "{app}\Runtime"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\Otter"; Filename: "{app}\Otter.exe"
Name: "{autodesktop}\Otter"; Filename: "{app}\Otter.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Otter.exe"; Description: "{cm:LaunchProgram,Otter}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Python writes __pycache__ here. Settings and saved tablets are elsewhere and are kept.
Type: filesandordirs; Name: "{app}\SidecarRuntime"
Type: filesandordirs; Name: "{app}\Runtime"

[Code]
// Also true for a driver the user installed. Readable without an administrator.
function HasDisplayDriver: Boolean;
var
  Devices: TArrayOfString;
  HardwareId: String;
  I: Integer;
begin
  Result := False;
  if RegGetSubkeyNames(HKLM64, 'SYSTEM\CurrentControlSet\Enum\ROOT\DISPLAY', Devices) then
    for I := 0 to GetArrayLength(Devices) - 1 do
      if RegQueryMultiStringValue(HKLM64, 'SYSTEM\CurrentControlSet\Enum\ROOT\DISPLAY\' + Devices[I], 'HardwareID', HardwareId)
        and (Pos('root\mttvdd', Lowercase(HardwareId)) > 0) then
        Result := True;
end;

function NeedsDisplayDriver: Boolean;
begin
  Result := not HasDisplayDriver;
end;

// This is the only step that asks for an administrator.
function RunDisplayDriver(Action: String): Boolean;
var
  ResultCode: Integer;
begin
  Result := ShellExec('runas', ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\Runtime\display\virtual-display.ps1') + '" ' + Action,
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
  Log('Virtual display driver ' + Action + ': ' + IntToStr(ResultCode));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('displaydriver') then
    if RunDisplayDriver('install') then
      // Windows turns the new monitor on. Otter turns it on itself, only while a tablet uses it.
      Exec(ExpandConstant('{app}\Runtime\python\python.exe'),
        '"' + ExpandConstant('{app}\SidecarRuntime\sidecar_launcher.py') + '" --turn-off-new-monitor',
        '', SW_HIDE, ewWaitUntilTerminated, ResultCode)
    else
      SuppressibleMsgBox(CustomMessage('DisplayDriverMissing'), mbInformation, MB_OK, IDOK);
end;

// Closes only this installation's programs. Otter gets the time it needs to restore the display;
// the adb server would otherwise keep its own files locked.
procedure StopOtter;
var
  Folder, Script: String;
  ResultCode: Integer;
begin
  Folder := ExpandConstant('{app}') + '\';
  if not DirExists(Folder) then
    Exit;
  StringChangeEx(Folder, '''', '''''', True);
  Script :=
    '$env:PSModulePath = $PSHOME + ''\Modules'';' + // As in virtual-display.ps1.
    '$f = ''' + Folder + ''';' +
    'function Get-Own { Get-Process Otter, python, ffmpeg, adb -ErrorAction SilentlyContinue |' +
    ' Where-Object { $_.Path -and $_.Path.StartsWith($f, [StringComparison]::OrdinalIgnoreCase) } };' +
    '$o = @(Get-Own | Where-Object Name -eq Otter);' +
    '$o | ForEach-Object { [void]$_.CloseMainWindow() };' +
    'if ($o) { $o | Wait-Process -Timeout 25 -ErrorAction SilentlyContinue };' +
    'Get-Own | Stop-Process -Force -ErrorAction SilentlyContinue;' +
    'Start-Sleep -Milliseconds 500';
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "' + Script + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopOtter;
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  StopOtter;
  if RegValueExists(HKLM64, 'SOFTWARE\Otter', 'VirtualDisplayDriver') then
    if not RunDisplayDriver('remove') then
      SuppressibleMsgBox(CustomMessage('DisplayDriverLeft'), mbInformation, MB_OK, IDOK);
end;
