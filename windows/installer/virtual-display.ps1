# Adds or removes the virtual monitor that Extend uses. Run as administrator by the setup EXE.
# 'remove' only touches a driver that 'install' added; one the user installed is left alone.
param([Parameter(Mandatory = $true)][ValidateSet('install', 'remove')][string]$Action)
$ErrorActionPreference = 'Stop'
# Setup started from PowerShell 7 passes on its module path, whose modules do not load here.
$env:PSModulePath = Join-Path $PSHOME 'Modules'

$hardwareId = 'Root\MttVDD'
$displayClass = '{4D36E968-E325-11CE-BFC1-08002BE10318}'
$nefcon = Join-Path $PSScriptRoot 'nefconc.exe'
$inf = Join-Path $PSScriptRoot 'MttVDD.inf'
$settings = Join-Path $PSScriptRoot 'vdd_settings.xml'
$installedSettings = 'C:\VirtualDisplayDriver\vdd_settings.xml' # The driver looks only here by default.
# Setup is a 32-bit program and starts a 32-bit PowerShell, whose HKLM:\SOFTWARE is another key than
# the one uninstall reads.
$machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
$marker = 'SOFTWARE\Otter'
$markerValue = 'VirtualDisplayDriver'
$rebootRequired = 3010

function Get-VirtualDisplay {
    Get-PnpDevice -Class Display -ErrorAction SilentlyContinue | Where-Object {
        $_.InstanceId -like 'ROOT\*' -and
        (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_HardwareIds).Data -contains $hardwareId
    }
}

function Invoke-Nefcon {
    & $nefcon @args | Out-Host
    if ($LASTEXITCODE -notin 0, $rebootRequired) { throw "nefconc $($args[0]) failed ($LASTEXITCODE)" }
}

function Install-Driver {
    if (Get-VirtualDisplay) { 'A virtual display driver is already installed.'; return }

    $signature = Get-AuthenticodeSignature (Join-Path $PSScriptRoot 'MttVDD.cat')
    if ($signature.Status -ne 'Valid') { throw "The driver's signature is $($signature.Status)" }

    if (!(Test-Path $installedSettings)) {
        New-Item -ItemType Directory -Force (Split-Path $installedSettings) | Out-Null
        Copy-Item $settings $installedSettings
    }
    $key = $machine.CreateSubKey($marker)
    $key.SetValue($markerValue, 1)
    $key.Close()

    # Windows asks once more about a publisher it does not know. The user has already agreed in
    # setup, so the publisher is trusted for this installation only.
    $store = New-Object Security.Cryptography.X509Certificates.X509Store 'TrustedPublisher', 'LocalMachine'
    $store.Open('ReadWrite')
    $certificate = $signature.SignerCertificate
    $added = !$store.Certificates.Contains($certificate)
    if ($added) { $store.Add($certificate) }
    try {
        Invoke-Nefcon --create-device-node --hardware-id $hardwareId --class-name Display --class-guid $displayClass --no-duplicates
        Invoke-Nefcon --install-driver --inf-path $inf
        for ($i = 0; $i -lt 30 -and (Get-VirtualDisplay).Status -ne 'OK'; $i++) { Start-Sleep -Milliseconds 500 }
        $status = (Get-VirtualDisplay).Status
        if ($status -ne 'OK') { throw "The virtual display's status is '$status'" }
    }
    catch {
        $failure = $_
        try { Remove-Driver } catch { "Cleanup failed: $_" }
        throw $failure
    }
    finally {
        if ($added) { $store.Remove($certificate) }
        $store.Close()
    }
}

function Remove-Driver {
    $key = $machine.OpenSubKey($marker)
    if (!$key) { return }
    $installed = $key.GetValue($markerValue)
    $key.Close()
    if ($installed -ne 1) { return }
    if (Get-VirtualDisplay) {
        Invoke-Nefcon --remove-device-node --hardware-id $hardwareId --class-guid $displayClass
    }
    Invoke-Nefcon --remove-driver-store-package --inf-name mttvdd.inf --class-guid $displayClass
    if ((Test-Path $installedSettings) -and (Get-FileHash $installedSettings).Hash -eq (Get-FileHash $settings).Hash) {
        Remove-Item $installedSettings
        $folder = Split-Path $installedSettings
        if (!(Get-ChildItem $folder -Force)) { Remove-Item $folder }
    }
    $machine.DeleteSubKey($marker)
}

$failed = $false
Start-Transcript (Join-Path ([IO.Path]::GetTempPath()) 'otter-virtual-display.log') | Out-Null
try { if ($Action -eq 'install') { Install-Driver } else { Remove-Driver } }
catch { $_ | Out-String; $failed = $true }
finally { Stop-Transcript | Out-Null }
exit [int]$failed
