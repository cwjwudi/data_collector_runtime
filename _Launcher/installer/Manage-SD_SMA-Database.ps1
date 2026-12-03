param(
    [ValidateSet('Preflight', 'Initialize', 'Start', 'Stop', 'Remove')][string]$Action,
    [string]$ProgramRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$LegacyProgramRoot = '',
    [string]$ConfigPath = '',
    [string]$ErrorFile = ''
)
$ErrorActionPreference = 'Stop'
trap {
    if ($ErrorFile) {
        [IO.File]::WriteAllText($ErrorFile, $_.Exception.Message, [Text.UTF8Encoding]::new($false))
        exit 1
    }
    throw $_
}
if ($ErrorFile -and (Test-Path -LiteralPath $ErrorFile)) { Remove-Item -LiteralPath $ErrorFile }
$dataRoot = Join-Path $env:ProgramData 'SmartData'
$serviceExe = Join-Path $ProgramRoot '_Service\SD_SMA_DB.exe'
$launcher = Join-Path $ProgramRoot '_Launcher\SD_SMA_Launcher.exe'
$legacyData = Join-Path $dataRoot 'SD SMA'
$installedConfig = Join-Path $dataRoot 'runtime\launcher_config.json'
if (-not (Test-Path -LiteralPath $installedConfig)) {
    $legacyInstalledConfig = Join-Path $dataRoot 'config\launcher\launcher_config.json'
    if (Test-Path -LiteralPath $legacyInstalledConfig) {
        $installedConfig = $legacyInstalledConfig
    }
}
if ($Action -eq 'Preflight' -and -not (Test-Path -LiteralPath (Join-Path $dataRoot 'state\runtime-path-migration.json'))) {
    foreach ($candidate in @(
        (Join-Path $legacyData 'runtime\launcher_config.json'),
        (Join-Path $legacyData 'config\launcher\launcher_config.json')
    )) {
        if (Test-Path -LiteralPath $candidate) {
            $installedConfig = $candidate
            $dataRoot = $legacyData
            break
        }
    }
}
if (-not $ConfigPath) { $ConfigPath = $installedConfig }
$standardUpgrade = $false
if ($Action -eq 'Preflight' -and (Test-Path -LiteralPath $installedConfig)) {
    $existingJson = Get-Content -LiteralPath $installedConfig -Raw -Encoding UTF8
    if (-not $existingJson.TrimStart().StartsWith('{')) { throw 'Launcher configuration must be a JSON object.' }
    $existing = $existingJson | ConvertFrom-Json
    $standardUpgrade = -not $existing.managed_database.enabled
}
$launcherConfigJsonPath = Join-Path $dataRoot 'config\launcher\default.json'
$securityPath = Join-Path $dataRoot 'secrets\launcher_security.json'
$externalMode = $false
if (-not $standardUpgrade) {
    $bindingObj = $null
    if (Test-Path -LiteralPath $launcherConfigJsonPath) {
        try { $launcherCfg = Get-Content -LiteralPath $launcherConfigJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json }
        catch { throw 'Cannot read database selection. Original credentials were retained; repair config\launcher\default.json before retrying.' }
        if ($launcherCfg.PSObject.Properties.Name -contains 'database' -and $launcherCfg.database -and
            ($launcherCfg.database.PSObject.Properties.Name -contains 'database_binding')) {
            $bindingObj = $launcherCfg.database.database_binding
        }
    }
    if (-not $bindingObj -and (Test-Path -LiteralPath $securityPath)) {
        try { $security = Get-Content -LiteralPath $securityPath -Raw -Encoding UTF8 | ConvertFrom-Json }
        catch { throw 'Cannot read database selection. Original credentials were retained; repair launcher_security.json before retrying.' }
        if ($security.PSObject.Properties.Name -contains 'database_binding') {
            $bindingObj = $security.database_binding
        }
    }
    if ($bindingObj) {
        if ($bindingObj.mode -notin @('managed', 'external')) { throw 'Invalid database selection. Repair it in SD SMA management before retrying.' }
        $externalMode = $bindingObj.mode -eq 'external'
    }
}

function Get-RegisteredServicePath($Registration, [string]$Name) {
    if (-not $Registration) { return }
    $actual = $Registration.PathName.Trim('"')
    $expected = Join-Path $ProgramRoot "_Service\$Name.exe"
    if ($actual -ne $expected -and (-not $LegacyProgramRoot -or
        $actual -ne (Join-Path $LegacyProgramRoot "_Service\$Name.exe"))) {
        throw "$Name belongs to another installation. Side-by-side installation is not supported."
    }
    return $actual
}

if ($Action -eq 'Preflight') {
    $launcherService = Get-CimInstance Win32_Service -Filter "Name='SD_SMA'"
    $launcherWrapper = Get-RegisteredServicePath $launcherService 'SD_SMA_Service'
    if ($launcherWrapper) {
        Stop-Service SD_SMA
        (Get-Service SD_SMA).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(230))
    }
    $ports = if ($existing.services -and $existing.management.port) {
        @($existing.management.port) + @($existing.services.port)
    } else { 8090,8091,8092,8093,8094 }
    $busy = @(Get-NetTCPConnection -State Listen -LocalPort $ports -ErrorAction SilentlyContinue)
    if ($busy.Count) { throw 'Stop the manually started Launcher using Ctrl+C and rerun the installer.' }
}
if ($externalMode -and ($Action -eq 'Start' -or ($Action -eq 'Initialize' -and
    -not (Test-Path -LiteralPath (Join-Path $dataRoot 'database\mariadb\my.ini'))))) { exit 0 }
$service = Get-CimInstance Win32_Service -Filter "Name='SD_SMA_DB'"
$databaseWrapper = Get-RegisteredServicePath $service 'SD_SMA_DB'
if ($Action -eq 'Stop' -or $Action -eq 'Remove' -or $Action -eq 'Preflight') {
    if ($service) {
        Stop-Service -Name SD_SMA_DB -ErrorAction Stop
        (Get-Service SD_SMA_DB).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(30))
    }
    if ($Action -eq 'Remove' -and $service) {
        & $databaseWrapper uninstall
        if ($LASTEXITCODE -ne 0) { throw 'Failed to remove SD_SMA_DB service; database files were retained.' }
    }
    if ($Action -ne 'Preflight') { exit 0 }
}

if ($Action -eq 'Preflight') {
    $manualDatabase = Get-CimInstance Win32_Process -Filter "Name='mariadbd.exe'" | Where-Object {
        ($_.ExecutablePath -and $LegacyProgramRoot -and $_.ExecutablePath.StartsWith($LegacyProgramRoot + '\', 'OrdinalIgnoreCase')) -or
        ($_.CommandLine -and $_.CommandLine.IndexOf($dataRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0)
    }
    if ($manualDatabase) { throw 'Stop the old standalone managed database before copying its files.' }
    if ($externalMode -and $dataRoot -ne $legacyData) { exit 0 }
    $config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($standardUpgrade -and -not $config.managed_database.enabled) {
        $config = Get-Content -LiteralPath (Join-Path $ProgramRoot '_Launcher\launcher_config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    if (-not $standardUpgrade -and (Test-Path -LiteralPath $installedConfig)) {
        $config = Get-Content -LiteralPath $installedConfig -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    $port = [int]$config.managed_database.port
    if (-not $port) { exit 0 }
    $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $port)
    $listener.ExclusiveAddressUse = $true
    try { $listener.Start() }
    catch { throw "Managed database port $port is occupied." }
    finally { $listener.Stop() }
    exit 0
}

$env:SD_SMA_DATA_ROOT = $dataRoot
$env:TEMP = Join-Path $env:SD_SMA_DATA_ROOT 'runtime\temp'
$env:TMP = $env:TEMP
if ($Action -eq 'Initialize') {
    if (-not $externalMode) {
        & $launcher --config $ConfigPath --initialize-database
        if ($LASTEXITCODE -ne 0) { throw 'Managed database initialization failed. Rerun the installer; existing data and credentials were retained.' }
    }
    if (-not $service) {
        & $serviceExe install
        if ($LASTEXITCODE -ne 0) { throw 'Failed to register SD_SMA_DB service.' }
    }
}
if ($externalMode) { exit 0 }
$status = Get-Service SD_SMA_DB -ErrorAction Stop
if ($status.Status -ne 'Running') { Start-Service SD_SMA_DB }
(Get-Service SD_SMA_DB).WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
& $launcher --config $ConfigPath --check-database
if ($LASTEXITCODE -ne 0) { throw 'SD_SMA_DB is running but database login failed. Check database initialization and credentials.' }
