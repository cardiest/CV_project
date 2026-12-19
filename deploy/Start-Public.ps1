# Start the public app in the background, or ask a running instance to drain.
[CmdletBinding(DefaultParameterSetName='Start')]
param(
    [Parameter(ParameterSetName='Start')][switch]$Build,
    [Parameter(ParameterSetName='Stop')][switch]$Stop
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'envs\anysplat\Scripts\python.exe'
$log = Join-Path $root 'data\relay'
$previous = $env:PUBLIC_BUILD
function Test-PublicListener {
    $ports = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
    return ($ports -contains 8417 -or $ports -contains 8443)
}

Push-Location -LiteralPath $root
try {
    if ($Stop) {
        if (-not (Test-PublicListener)) { return }
        & $python -m server.public --stop
        if ($LASTEXITCODE -ne 0) { throw 'Stop request failed.' }
        for ($i = 0; $i -lt 30; $i++) {
            if (-not (Test-PublicListener)) { return }
            Start-Sleep -Seconds 1
        }
        Write-Warning 'Shutdown requested. Wait for active jobs to drain before restarting.'
        return
    }

    if (Test-PublicListener) {
        throw 'A public service is already running or ports 8417/8443 are occupied.'
    }
    if ($Build -or -not (Test-Path -LiteralPath 'data/public-web/index.html')) {
        $env:PUBLIC_BUILD = '1'
        & npm.cmd run build --prefix web -- --outDir ../data/public-web
        if ($LASTEXITCODE -ne 0) { throw 'Public build failed.' }
    }
    $env:PUBLIC_BUILD = $previous
    $domain = (Get-Content -Raw -LiteralPath 'data/public.domain').Trim()
    [void][IO.Directory]::CreateDirectory($log)
    $service = Start-Process -FilePath $python -ArgumentList @('-u', '-m', 'server.public') `
        -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $log 'service.log') `
        -RedirectStandardError (Join-Path $log 'service.err.log')
    for ($i = 0; $i -lt 60; $i++) {
        if ($service.HasExited) { throw "Startup failed. Check $log\service.err.log" }
        $code = & curl.exe --noproxy '*' -s --max-time 4 -o NUL -w '%{http_code}' "https://$domain/"
        if ($LASTEXITCODE -eq 0 -and $code -eq '200') {
            Write-Output "Online at https://$domain/"
            return
        }
        Start-Sleep -Seconds 1
    }
    throw "Service started but HTTPS is unconfirmed. Check $log\caddy.log and $log\frpc*.log."
} finally {
    $env:PUBLIC_BUILD = $previous
    Pop-Location
}
