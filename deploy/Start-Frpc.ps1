# Run from any directory. Keep the relay address and token outside Git.
[CmdletBinding()]
param([switch]$VerifyOnly)

$ErrorActionPreference = 'Stop'
$client = Join-Path $env:LOCALAPPDATA 'Programs\frp\frpc.exe'
$config = Join-Path $PSScriptRoot 'frpc.toml'
$originalServer = $env:FRP_SERVER

Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    if (-not $env:FRP_SERVER) {
        $env:FRP_SERVER = (Get-Content -Raw -LiteralPath 'data/frp.server').Trim()
    }
    if (-not $env:FRP_SERVER -or [Uri]::CheckHostName($env:FRP_SERVER) -eq 'Unknown') {
        throw 'Set FRP_SERVER or data/frp.server to the relay hostname or IP.'
    }
    if (-not (Test-Path -LiteralPath $client -PathType Leaf)) {
        throw "Install frpc at $client first."
    }
    if ((Get-Item -LiteralPath 'data/frp.token').Length -eq 0) {
        throw 'Missing frp tunnel token.'
    }
    & $client verify -c $config
    if ($LASTEXITCODE -ne 0) { throw 'Invalid frpc configuration.' }
    if ($VerifyOnly) { return }

    & $client -c $config
    if ($LASTEXITCODE -ne 0) { throw "frpc exited with code $LASTEXITCODE." }
} finally {
    $env:FRP_SERVER = $originalServer
    Pop-Location
}
