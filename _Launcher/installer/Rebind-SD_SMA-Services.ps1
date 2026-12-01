param([string]$LegacyProgramRoot, [switch]$Manual)
$ErrorActionPreference = 'Stop'
$programRoot = Split-Path -Parent $PSScriptRoot
foreach ($entry in @(@{Name='SD_SMA'; Wrapper='SD_SMA_Service'}, @{Name='SD_SMA_DB'; Wrapper='SD_SMA_DB'})) {
    $service = Get-CimInstance Win32_Service -Filter "Name='$($entry.Name)'"
    if (-not $service) { continue }
    $actual = $service.PathName.Trim('"')
    $expected = Join-Path $programRoot "_Service\$($entry.Wrapper).exe"
    if ($actual -eq $expected -and -not ($Manual -and $entry.Name -eq 'SD_SMA')) { continue }
    $legacy = Join-Path $LegacyProgramRoot "_Service\$($entry.Wrapper).exe"
    if ($service.State -ne 'Stopped' -or ($actual -ne $expected -and $actual -ne $legacy)) {
        throw "Cannot rebind active or unrelated service $($entry.Name)."
    }
    & $actual uninstall
    if ($LASTEXITCODE -ne 0) { throw "Could not remove old registration for $($entry.Name)." }
}
