# Start the local Dev Workspace on Windows. Default ports: backend 8000, Vite 5173.
#
#   powershell -ExecutionPolicy Bypass -File scripts\dev_workspace.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\dev_workspace.ps1 -Production
#
# Add -OpenBrowser to launch the default browser once the UI is reachable. The
# start.cmd / start-prod.cmd wrappers in the repository root use it.
#
# Stop both services with Ctrl+C in this window. This is the Windows counterpart of
# scripts/dev_workspace.py; it does not change the application code.

param([switch]$Production, [switch]$OpenBrowser)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

function Test-Port($port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        return $client.ConnectAsync('127.0.0.1', $port).Wait(300) -and $client.Connected
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Resolve-Npm() {
    $command = Get-Command npm -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    # Portable Node kept outside the repository, e.g. %LOCALAPPDATA%\node24\node-v24.x-win-x64
    $local = Join-Path $env:LOCALAPPDATA 'node24'
    if (-not (Test-Path $local)) { return $null }
    $folder = Get-ChildItem $local -Directory -Filter 'node-*-win-x64' |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $folder) { return $null }
    $npm = Join-Path $folder.FullName 'npm.cmd'
    if (-not (Test-Path $npm)) { return $null }
    $env:Path = "$($folder.FullName);$env:Path"
    return $npm
}

$python = Join-Path $root 'app\backend\.venv\Scripts\python.exe'
$npm = Resolve-Npm
$children = @()

try {
    if (-not (Test-Path $python)) {
        throw 'Backend environment missing: expected app\backend\.venv. See app/README.md.'
    }
    foreach ($tool in 'ffmpeg', 'ffprobe') {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
            throw "$tool is missing from PATH. See app/README.md."
        }
    }
    if (-not $Production -and -not $npm) {
        throw 'Node.js not found. Install Node 24 or keep a portable copy in %LOCALAPPDATA%\node24.'
    }
    if ($Production -and -not (Test-Path (Join-Path $root 'app\frontend\dist\index.html'))) {
        throw 'Build the frontend first: npm run build --prefix app/frontend'
    }
    $ports = if ($Production) { @(8000) } else { @(8000, 5173) }
    foreach ($port in $ports) {
        if (Test-Port $port) {
            throw "Port $port is already in use. Stop the existing service first."
        }
    }

    Set-Location $root
    $children += Start-Process -FilePath $python -WorkingDirectory $root -NoNewWindow -PassThru `
        -ArgumentList @('-m', 'uvicorn', 'devworkspace.main:app', '--app-dir', 'app/backend',
            '--host', '127.0.0.1', '--port', '8000')

    $ready = $false
    for ($attempt = 0; $attempt -lt 100; $attempt++) {
        if ($children[0].HasExited) { throw 'Backend stopped. Check the error above.' }
        try {
            $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8000/api/health'
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch {
            Start-Sleep -Milliseconds 100
        }
    }
    if (-not $ready) { throw 'Backend did not become ready.' }

    if (-not $Production) {
        $children += Start-Process -FilePath $npm -WorkingDirectory $root -NoNewWindow -PassThru `
            -ArgumentList @('run', 'dev', '--prefix', 'app/frontend', '--', '--port', '5173', '--strictPort')
    }

    $url = if ($Production) { 'http://127.0.0.1:8000' } else { 'http://127.0.0.1:5173' }
    Write-Host "Open $url  (Ctrl+C stops both services)" -ForegroundColor Green

    if ($OpenBrowser) {
        if (-not $Production) {
            for ($attempt = 0; $attempt -lt 300; $attempt++) {
                if (Test-Port 5173) { break }
                Start-Sleep -Milliseconds 100
            }
        }
        Start-Process $url
    }

    while ($true) {
        foreach ($child in $children) {
            if ($child.HasExited) { throw 'A service stopped. Check the error above.' }
        }
        Start-Sleep -Milliseconds 500
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    foreach ($child in $children) {
        if (-not $child.HasExited) { & taskkill.exe /PID $child.Id /T /F | Out-Null }
    }
}
