# Holder process of one detached job. Started hidden by run_detached.ps1.
# It runs the job as the FOREGROUND command of its own wsl.exe process, so the
# WSL distribution always has an attached session while the job runs.
# It holds a keep-awake request (SetThreadExecutionState) only while the job
# runs. The request ends with this process. No power setting is changed.
param(
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$Distro = 'Ubuntu'
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$jobDir = Join-Path $root (Join-Path 'runs\jobs' $Name)
$holderLog = Join-Path $jobDir 'holder.log'

function Write-HolderLog([string]$text) {
    $stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    Add-Content -Path $holderLog -Value "$stamp $text" -Encoding utf8
}

Add-Type -Namespace SquishyStudio -Name Power -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true)]
public static extern uint SetThreadExecutionState(uint esFlags);
'@

$ES_CONTINUOUS = [uint32]2147483648
$ES_SYSTEM_REQUIRED = [uint32]1

Write-HolderLog "holder pid $PID starts job $Name in distribution $Distro"
[void][SquishyStudio.Power]::SetThreadExecutionState($ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED)
$code = 96
try {
    & wsl.exe -d $Distro --cd $root -- bash scripts/job_entry.sh $Name
    $code = $LASTEXITCODE
}
finally {
    [void][SquishyStudio.Power]::SetThreadExecutionState($ES_CONTINUOUS)
    Write-HolderLog "wsl.exe returned $code"
    Set-Content -Path (Join-Path $jobDir 'holder_exit_code') -Value $code -Encoding ascii
}
exit $code
