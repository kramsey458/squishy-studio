# Start, inspect or wait for a long job that must outlive the shell that
# started it. Run from Windows (PowerShell 5.1 or later).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 `
#       -Name sweep -Command "python scripts/bench_sweep.py --grid coarse"
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 -Name sweep -Status
#
# The command is a bash command line. It runs inside WSL from the project root
# with scripts/env.sh sourced. Files of a job live in runs/jobs/<name>/:
#   command.sh   the command        log.txt     its output
#   heartbeat    UTC time, every 15 s           exit_code   written at the end
#   job.json     start record       holder.log  the Windows-side holder
#
# Why this shape: WSL may stop a distribution when no wsl.exe session is
# attached, which kills nohup and "&" jobs. Here each job is the foreground
# command of its own wsl.exe process, and that process is a hidden background
# process on Windows. The holder keeps a keep-awake request while it runs.
# A job must be resumable: starting the same name again runs the command again,
# and the command itself skips finished work.
param(
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$Command,
    [string]$Distro = $(if ($env:SQUISHY_WSL_DISTRO) { $env:SQUISHY_WSL_DISTRO } else { 'Ubuntu' }),
    [switch]$Status,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
if ($Name -notmatch '^[A-Za-z0-9_.-]+$') { throw "job name may hold only letters, digits, '_', '.', '-'" }

$root = Split-Path -Parent $PSScriptRoot
$jobDir = Join-Path $root (Join-Path 'runs\jobs' $Name)
$jobFile = Join-Path $jobDir 'job.json'

function Get-JobState {
    $state = [ordered]@{ name = $Name; exists = (Test-Path $jobFile); running = $false }
    if (-not $state.exists) { return $state }
    $job = Get-Content $jobFile -Raw | ConvertFrom-Json
    $state.holder_pid = $job.holder_pid
    $state.started = $job.started
    $proc = Get-Process -Id $job.holder_pid -ErrorAction SilentlyContinue
    if ($proc -and $proc.ProcessName -like 'powershell*') { $state.running = $true }
    foreach ($item in 'heartbeat', 'exit_code', 'finished') {
        $path = Join-Path $jobDir $item
        if (Test-Path $path) { $state[$item] = (Get-Content $path -Raw).Trim() }
    }
    return $state
}

if ($Status) {
    $state = Get-JobState
    $state | ConvertTo-Json -Compress
    $log = Join-Path $jobDir 'log.txt'
    if (Test-Path $log) { Get-Content $log -Tail 12 }
    exit 0
}

if (-not $Command) { throw 'give -Command, or -Status' }

$state = Get-JobState
if ($state.running -and -not $Force) {
    throw "job $Name is already running (holder pid $($state.holder_pid)). Use -Status, or -Force to start a second one."
}

New-Item -ItemType Directory -Force -Path $jobDir | Out-Null
# LF line endings and no BOM: the file is run by bash.
$body = "#!/usr/bin/env bash`n$Command`n"
[System.IO.File]::WriteAllText((Join-Path $jobDir 'command.sh'), $body, (New-Object System.Text.UTF8Encoding($false)))
foreach ($item in 'exit_code', 'finished', 'holder_exit_code') {
    $path = Join-Path $jobDir $item
    if (Test-Path $path) { Remove-Item $path -Force -Confirm:$false }
}

$holder = Join-Path $PSScriptRoot 'job_holder.ps1'
$psArgs = @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', "`"$holder`"", '-Name', $Name, '-Distro', $Distro)
$proc = Start-Process -FilePath 'powershell.exe' -ArgumentList $psArgs -WindowStyle Hidden -PassThru

$record = [ordered]@{
    name       = $Name
    command    = $Command
    distro     = $Distro
    holder_pid = $proc.Id
    started    = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
}
[System.IO.File]::WriteAllText($jobFile, ($record | ConvertTo-Json), (New-Object System.Text.UTF8Encoding($false)))
Write-Output "started job $Name, holder pid $($proc.Id), log runs/jobs/$Name/log.txt"
