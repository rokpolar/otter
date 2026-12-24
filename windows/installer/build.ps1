# Builds one setup EXE with everything Otter needs: the app, .NET, Python, FFmpeg, adb and the
# virtual display driver.
# Needs the .NET 8 SDK and any Python 3 with pip. The other downloads are pinned by SHA-256.
#   powershell -ExecutionPolicy Bypass -File windows/installer/build.ps1
param(
    [string]$Output = (Join-Path $PSScriptRoot '..\..\build\installer'),
    [string]$Cache = (Join-Path ([IO.Path]::GetTempPath()) 'otter-installer-cache')
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.IO.Compression.FileSystem

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Output = [IO.Path]::GetFullPath($Output)
$stage = Join-Path $repo 'build\installer-stage'
[xml]$props = Get-Content (Join-Path $repo 'windows\Directory.Build.props')
$version = ([string]$props.Project.PropertyGroup.Version).Trim()

function Get-Pinned([string]$Url, [string]$Hash) {
    $file = Join-Path $Cache ([IO.Path]::GetFileName($Url))
    if (!(Test-Path $file) -or (Get-FileHash $file -Algorithm SHA256).Hash -ne $Hash) {
        Invoke-WebRequest $Url -OutFile $file -UseBasicParsing
        if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $Hash) {
            Remove-Item $file
            throw "Checksum mismatch: $Url"
        }
    }
    $file
}

function Assert-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed ($LASTEXITCODE)" }
}

# Extracts only the named entries, without their folders.
function Expand-Entries([string]$Zip, [string[]]$Entries, [string]$Target) {
    New-Item -ItemType Directory -Force $Target | Out-Null
    $archive = [IO.Compression.ZipFile]::OpenRead($Zip)
    try {
        foreach ($name in $Entries) {
            $entry = $archive.GetEntry($name)
            if (!$entry) { throw "$name is missing from $Zip" }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $Target $entry.Name), $true)
        }
    }
    finally { $archive.Dispose() }
}

New-Item -ItemType Directory -Force $Cache, $Output | Out-Null
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }

$pythonZip = Get-Pinned 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip' '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
$adbZip = Get-Pinned 'https://dl.google.com/android/repository/platform-tools_r37.0.4-win.zip' '03970b47fa3fa4115287c1ed1a47226bbee4d7af467abf42b31ddcdbac02722a'
$ffmpegZip = Get-Pinned 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip' 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd'
$driverZip = Get-Pinned 'https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/download/26.12.3/VirtualDisplayDriver-x64.Driver.Only.zip' '9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066'
$nefconZip = Get-Pinned 'https://github.com/nefarius/nefcon/releases/download/v1.21.1/nefcon_v1.21.1.zip' '28292f4b1417484db6ad23c47ffc18ea99d3de3bdb3bbbe60c8ed11703a3780a'
$innoSetup = Get-Pinned 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe' 'a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c'

dotnet publish (Join-Path $repo 'windows\Otter\Otter.csproj') -c Release -r win-x64 --self-contained true -o $stage -nologo
Assert-Exit 'dotnet publish'

$runtime = Join-Path $stage 'Runtime'
$python = Join-Path $runtime 'python'
[IO.Compression.ZipFile]::ExtractToDirectory($pythonZip, $python)
# This file makes Python ignore any other Python on the PC, so it has to name every import folder.
[IO.File]::WriteAllLines((Join-Path $python 'python314._pth'), [string[]]@(
        'python314.zip', '.', 'Lib\site-packages', '..\..\SidecarRuntime'))
python -m pip install --disable-pip-version-check --no-deps --require-hashes --only-binary=:all: `
    --platform win_amd64 --python-version 3.14 --implementation cp --no-compile `
    --target (Join-Path $python 'Lib\site-packages') -r (Join-Path $PSScriptRoot 'requirements.txt')
Assert-Exit 'pip install'

Expand-Entries $adbZip @('platform-tools/adb.exe', 'platform-tools/AdbWinApi.dll', 'platform-tools/AdbWinUsbApi.dll',
    'platform-tools/NOTICE.txt') (Join-Path $runtime 'adb')
Expand-Entries $ffmpegZip @('ffmpeg-9.1-essentials_build/bin/ffmpeg.exe', 'ffmpeg-9.1-essentials_build/LICENSE',
    'ffmpeg-9.1-essentials_build/README.txt') (Join-Path $runtime 'ffmpeg')
$display = Join-Path $runtime 'display'
Expand-Entries $driverZip @('MttVDD.inf', 'MttVDD.cat', 'MttVDD.dll', 'vdd_settings.xml') $display
Expand-Entries $nefconZip @('x64/nefconc.exe') $display
Copy-Item (Join-Path $PSScriptRoot 'virtual-display.ps1') $display
$settings = Join-Path $display 'vdd_settings.xml'
& (Join-Path $python 'python.exe') (Join-Path $PSScriptRoot 'make_vdd_settings.py') $settings $settings
Assert-Exit 'Virtual display settings'
Copy-Item (Join-Path $repo 'LICENSE') (Join-Path $stage 'LICENSE.txt')
Copy-Item (Join-Path $PSScriptRoot 'THIRD-PARTY.txt') $stage

# Every bundled program has to start here before it is packed.
& (Join-Path $python 'python.exe') -c 'import otter_sidecar.cli, ssl, zeroconf'
Assert-Exit 'Bundled Python'
& (Join-Path $runtime 'adb\adb.exe') version
Assert-Exit 'Bundled adb'
$ffmpeg = Join-Path $runtime 'ffmpeg\ffmpeg.exe'
if (!((& $ffmpeg -hide_banner -encoders) -match 'libx264 ')) { throw 'Bundled FFmpeg has no libx264' }
if (!((& $ffmpeg -hide_banner -devices) -match 'gdigrab')) { throw 'Bundled FFmpeg has no gdigrab' }
Get-ChildItem $stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force

# Portable mode leaves nothing installed on the build PC.
$inno = Join-Path $Cache 'inno-6.7.4'
$iscc = Join-Path $inno 'ISCC.exe'
if (!(Test-Path $iscc)) {
    Start-Process $innoSetup -Wait -ArgumentList '/PORTABLE=1', '/CURRENTUSER', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=`"$inno`""
}
& $iscc /Qp "/DAppVersion=$version" "/DStage=$stage" "/O$Output" (Join-Path $PSScriptRoot 'Otter.iss')
Assert-Exit 'Inno Setup'
Get-Item (Join-Path $Output "Otter-$version-windows-x64-setup.exe")
