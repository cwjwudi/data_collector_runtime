param([string]$ProgramRoot, [string]$DataRoot)
$ErrorActionPreference = 'Stop'
$path = Join-Path $DataRoot 'config\launcher\launcher_config.json'
$defaults = Get-Content -LiteralPath (Join-Path $ProgramRoot '_Launcher\launcher_config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not (Test-Path -LiteralPath $path)) {
    Copy-Item -LiteralPath (Join-Path $ProgramRoot '_Launcher\launcher_config.json') -Destination $path
    exit 0
}
$configJson = Get-Content -LiteralPath $path -Raw -Encoding UTF8
if (-not $configJson.TrimStart().StartsWith('{')) { throw 'Launcher configuration must be a JSON object.' }
$config = $configJson | ConvertFrom-Json
if ($config.managed_database.enabled) { exit 0 }
# Keep the original files for rollback without inspecting legacy database credentials.
$backup = Join-Path $DataRoot 'backups\standard-upgrade'
New-Item -ItemType Directory -Force -Path $backup | Out-Null
foreach ($source in @($path, (Join-Path $DataRoot 'secrets\launcher_security.json'))) {
    if (Test-Path -LiteralPath $source) {
        $target = Join-Path $backup (Split-Path -Leaf $source)
        if (-not (Test-Path -LiteralPath $target)) { Copy-Item -LiteralPath $source -Destination $target }
    }
}
$settings = $defaults.managed_database
$settings.enabled = $true
$settings | Add-Member -NotePropertyName configuration_required -NotePropertyValue $true -Force
$config | Add-Member -NotePropertyName managed_database -NotePropertyValue $settings -Force
$temporary = $path + '.tmp'
[IO.File]::WriteAllText($temporary, ($config | ConvertTo-Json -Depth 50), [Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $temporary -Destination $path -Force
