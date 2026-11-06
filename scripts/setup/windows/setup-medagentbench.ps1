[CmdletBinding()]
param([string]$Distro = 'Ubuntu')

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path

function Find-DockerDesktop {
    foreach ($base in @($env:ProgramFiles, (Join-Path $env:LOCALAPPDATA 'Programs'))) {
        $path = Join-Path $base 'Docker\Docker\Docker Desktop.exe'
        if (Test-Path -LiteralPath $path) { return $path }
    }
    $perUser = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'
    if (Test-Path -LiteralPath $perUser) { return $perUser }
}

function Test-WslDocker {
    $platform = & wsl.exe --distribution $Distro --exec bash -c 'docker info --format "{{.OSType}}" 2>/dev/null && docker compose version >/dev/null 2>&1'
    return ($LASTEXITCODE -eq 0 -and $platform -eq 'linux')
}

& wsl.exe --distribution $Distro --exec bash -c 'test -x /usr/bin/apt-get'
if ($LASTEXITCODE -ne 0) {
    throw "Open your Ubuntu WSL distribution once to finish initial setup, then rerun. Use -Distro if its name differs."
}

if (-not (Test-WslDocker)) {
    $desktop = Find-DockerDesktop
    if (-not $desktop) {
        if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
            throw 'Windows Package Manager is required. Install or update App Installer from Microsoft Store and rerun.'
        }
        $answer = Read-Host 'Install Docker Desktop using winget now? [y/N]'
        if ($answer -notmatch '^(y|yes)$') { throw 'Docker installation was declined.' }
        & winget.exe install --id Docker.DockerDesktop --exact --interactive
        if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop installation did not complete.' }
        $desktop = Find-DockerDesktop
        if (-not $desktop) {
            Write-Host 'Open Docker Desktop from the Start menu after installation finishes.'
        }
    }
    if ($desktop -and -not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
        Start-Process -FilePath $desktop
    }
    while (-not (Test-WslDocker)) {
        Write-Host "Finish Docker Desktop setup in Linux container mode. Enable $Distro under Settings > Resources > WSL Integration."
        $answer = Read-Host 'Press Enter to check again, or type q to exit'
        if ($answer -eq 'q') { exit 1 }
    }
}

& wsl.exe --distribution $Distro --cd $repo --exec bash scripts/setup/windows/setup-medagentbench-wsl.sh
exit $LASTEXITCODE
