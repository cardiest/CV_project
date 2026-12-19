# Run from any directory. Keep the relay address and token outside Git.
[CmdletBinding()]
param([switch]$VerifyOnly, [switch]$Secondary)

$ErrorActionPreference = 'Stop'
$client = Join-Path $env:LOCALAPPDATA 'Programs\frp\frpc.exe'
$suffix = if ($Secondary) { '-secondary' } else { '' }
$variable = if ($Secondary) { 'FRP_SECONDARY_SERVER' } else { 'FRP_SERVER' }
$config = Join-Path $PSScriptRoot "frpc$suffix.toml"
$originalServer = [Environment]::GetEnvironmentVariable($variable)

Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $server = $originalServer
    if (-not $server) {
        $server = (Get-Content -Raw -LiteralPath "data/frp$suffix.server").Trim()
    }
    if (-not $server -or [Uri]::CheckHostName($server) -eq 'Unknown') {
        throw "Set $variable or data/frp$suffix.server to the relay hostname or IP."
    }
    [Environment]::SetEnvironmentVariable($variable, $server)
    if (-not (Test-Path -LiteralPath $client -PathType Leaf)) {
        throw "Install frpc at $client first."
    }
    if ((Get-Item -LiteralPath "data/frp$suffix.token").Length -eq 0) {
        throw 'Missing frp tunnel token.'
    }
    if ($Secondary -and -not (Test-Path -LiteralPath 'data/frp-secondary.crt' -PathType Leaf)) {
        throw 'Missing relay certificate data/frp-secondary.crt.'
    }
    & $client verify -c $config
    if ($LASTEXITCODE -ne 0) { throw 'Invalid frpc configuration.' }
    if ($VerifyOnly) { return }

    & $client -c $config
    if ($LASTEXITCODE -ne 0) { throw "frpc exited with code $LASTEXITCODE." }
} finally {
    [Environment]::SetEnvironmentVariable($variable, $originalServer)
    Pop-Location
}
