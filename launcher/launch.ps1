# Squishy Studio Windows Launcher (docs/PROTOCOL.md Section 5)
# Finds the project root relative to its own location; holds no absolute paths.
# Environment overrides (documented in docs/worklog/neon-m1.md):
#   SQUISHY_WSL_DISTRO            - Optional WSL distribution name (default: system default)
#   SQUISHY_SERVER_CMD            - Optional command override instead of WSL + scripts/run_server.sh
#   SQUISHY_NO_BROWSER=1          - Do not open the default browser (automated testing)
#   SQUISHY_HEADLESS_LAUNCHER=1   - Run without WinForms UI window (automated testing)
#   SQUISHY_TEST_STOP_AFTER_READY=1 - Exit cleanly after verifying ready
#   SQUISHY_LAUNCHER_TEST_SECONDS - Optional max runtime in seconds for automated tests

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$LauncherDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $LauncherDir "..")).Path
$RunsDir = Join-Path $ProjectRoot "runs"
$ServerJsonPath = Join-Path $RunsDir "server.json"
$LogPath = Join-Path $RunsDir "launcher.log"

if (-not (Test-Path $RunsDir)) {
    New-Item -ItemType Directory -Force -Path $RunsDir | Out-Null
}

function Write-Log {
    param([string]$Message)
    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    Add-Content -Path $LogPath -Value "[$ts] $Message" -Encoding UTF8
}

function Start-ServerProcess {
    param([string]$ProjectPath)

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.WorkingDirectory = $ProjectPath
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true

    $override = $env:SQUISHY_SERVER_CMD
    if ($override -and $override.Trim().Length -gt 0) {
        Write-Log "Starting server via SQUISHY_SERVER_CMD override"
        $psi.FileName = "cmd.exe"
        $psi.Arguments = "/c $override"
    } else {
        $distro = $env:SQUISHY_WSL_DISTRO
        $wslArgs = ""
        if ($distro -and $distro.Trim().Length -gt 0) {
            $wslArgs = "-d `"$distro`" "
        }
        $wslArgs += "--cd `"$ProjectPath`" -- bash scripts/run_server.sh"
        Write-Log "Starting server via wsl.exe"
        $psi.FileName = "wsl.exe"
        $psi.Arguments = $wslArgs
    }

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()
    return $proc
}

function Stop-ServerProcess {
    param($Proc)
    if ($null -eq $Proc) { return }
    try {
        if (-not $Proc.HasExited) {
            Start-Process -FilePath "taskkill.exe" -ArgumentList "/PID $($Proc.Id) /T /F" -WindowStyle Hidden -Wait -ErrorAction SilentlyContinue
        }
    } catch {
        try { $Proc.Kill() } catch {}
    }
}

function Read-ServerJson {
    if (-not (Test-Path $ServerJsonPath)) { return $null }
    try {
        $raw = Get-Content -Path $ServerJsonPath -Raw -Encoding UTF8
        if (-not $raw) { return $null }
        return ($raw | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Query-Healthz {
    param([int]$Port)
    $url = "http://127.0.0.1:$Port/healthz"
    try {
        $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -eq 200) {
            return ($resp.Content | ConvertFrom-Json)
        }
    } catch {
        return $null
    }
    return $null
}

function Open-GameBrowser {
    param([int]$Port)
    if ($env:SQUISHY_NO_BROWSER -eq "1") {
        Write-Log "Browser open suppressed (SQUISHY_NO_BROWSER=1): http://127.0.0.1:$Port/"
        return
    }
    $url = "http://127.0.0.1:$Port/"
    Write-Log "Opening default browser at $url"
    Start-Process $url
}

# Remove stale server.json before launch if its PID is dead
$existing = Read-ServerJson
if ($null -ne $existing) {
    $oldPid = 0
    try { $oldPid = [int]$existing.pid } catch {}
    $alive = $false
    if ($oldPid -gt 0) {
        $alive = $null -ne (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)
    }
    if (-not $alive) {
        Remove-Item -Path $ServerJsonPath -Force -ErrorAction SilentlyContinue
    }
}

$headless = ($env:SQUISHY_HEADLESS_LAUNCHER -eq "1")

$form = $null
$statusLabel = $null
$detailLabel = $null
$progressBar = $null
$openBtn = $null
$script:userQuit = $false
$script:currentPort = 0

if (-not $headless) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing

    $form = New-Object System.Windows.Forms.Form
    $form.Text = "Squishy Studio"
    $form.Size = New-Object System.Drawing.Size(420, 215)
    $form.StartPosition = "CenterScreen"
    $form.FormBorderStyle = "FixedDialog"
    $form.MaximizeBox = $false
    $form.BackColor = [System.Drawing.Color]::FromArgb(245, 247, 251)

    $titleLabel = New-Object System.Windows.Forms.Label
    $titleLabel.Text = "Squishy Studio"
    $titleLabel.Font = New-Object System.Drawing.Font("Segoe UI", 14, [System.Drawing.FontStyle]::Bold)
    $titleLabel.Location = New-Object System.Drawing.Point(20, 14)
    $titleLabel.Size = New-Object System.Drawing.Size(370, 28)
    $form.Controls.Add($titleLabel)

    $statusLabel = New-Object System.Windows.Forms.Label
    $statusLabel.Text = "Starting local physics server..."
    $statusLabel.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
    $statusLabel.Location = New-Object System.Drawing.Point(20, 48)
    $statusLabel.Size = New-Object System.Drawing.Size(370, 22)
    $form.Controls.Add($statusLabel)

    $progressBar = New-Object System.Windows.Forms.ProgressBar
    $progressBar.Location = New-Object System.Drawing.Point(20, 76)
    $progressBar.Size = New-Object System.Drawing.Size(366, 18)
    $progressBar.Minimum = 0
    $progressBar.Maximum = 100
    $progressBar.Value = 5
    $form.Controls.Add($progressBar)

    $detailLabel = New-Object System.Windows.Forms.Label
    $detailLabel.Text = "Waiting for HTTP endpoint..."
    $detailLabel.Font = New-Object System.Drawing.Font("Segoe UI", 8.5)
    $detailLabel.ForeColor = [System.Drawing.Color]::FromArgb(90, 105, 125)
    $detailLabel.Location = New-Object System.Drawing.Point(20, 100)
    $detailLabel.Size = New-Object System.Drawing.Size(370, 20)
    $form.Controls.Add($detailLabel)

    $openBtn = New-Object System.Windows.Forms.Button
    $openBtn.Text = "Open Game"
    $openBtn.Location = New-Object System.Drawing.Point(20, 132)
    $openBtn.Size = New-Object System.Drawing.Size(120, 32)
    $openBtn.Enabled = $false
    $openBtn.Add_Click({
        if ($script:currentPort -gt 0) {
            Open-GameBrowser -Port $script:currentPort
        }
    })
    $form.Controls.Add($openBtn)

    $quitBtn = New-Object System.Windows.Forms.Button
    $quitBtn.Text = "Stop Server & Quit"
    $quitBtn.Location = New-Object System.Drawing.Point(236, 132)
    $quitBtn.Size = New-Object System.Drawing.Size(150, 32)
    $quitBtn.Add_Click({
        $script:userQuit = $true
        $form.Close()
    })
    $form.Controls.Add($quitBtn)

    $form.Add_FormClosing({
        $script:userQuit = $true
    })

    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
}

function Update-Ui {
    param([string]$Status, [string]$Detail, [int]$Pct, [bool]$CanOpen)
    if ($null -eq $form) { return }
    $statusLabel.Text = $Status
    $detailLabel.Text = $Detail
    $clamped = [Math]::Max(0, [Math]::Min(100, $Pct))
    $progressBar.Value = $clamped
    $openBtn.Enabled = $CanOpen
    [System.Windows.Forms.Application]::DoEvents()
}

Write-Log "Launcher started from project root"
$serverProc = Start-ServerProcess -ProjectPath $ProjectRoot
$lastOpenedPort = 0
$browserOpened = $false
$restartCount = 0
$maxRestarts = 5
$readyReached = $false
$lastLoggedPhase = ""
$startedAt = Get-Date
$testDurationSec = 0
if ($env:SQUISHY_LAUNCHER_TEST_SECONDS) {
    try { $testDurationSec = [int]$env:SQUISHY_LAUNCHER_TEST_SECONDS } catch {}
}

try {
    while (-not $script:userQuit) {
        if ($null -ne $form) {
            [System.Windows.Forms.Application]::DoEvents()
            if ($form.IsDisposed -or (-not $form.Visible)) {
                $script:userQuit = $true
                break
            }
        }

        # Restart a dead server automatically (Section 5)
        if ($serverProc.HasExited) {
            $code = $serverProc.ExitCode
            Write-Log "Server exited unexpectedly with code $code"
            $restartCount++
            if ($restartCount -gt $maxRestarts) {
                Write-Log "Exceeded max restarts ($maxRestarts); stopping launcher"
                Update-Ui -Status "Server stopped repeatedly" -Detail "Check runs/launcher.log" -Pct 0 -CanOpen $false
                if ($headless) { exit 1 }
                Start-Sleep -Milliseconds 1500
                break
            }
            Update-Ui -Status "Server stopped - restarting ($restartCount/$maxRestarts)..." -Detail "Launching fresh server..." -Pct 10 -CanOpen $false
            Remove-Item -Path $ServerJsonPath -Force -ErrorAction SilentlyContinue
            Start-Sleep -Milliseconds 700
            $serverProc = Start-ServerProcess -ProjectPath $ProjectRoot
            $browserOpened = $false
            $readyReached = $false
            $lastLoggedPhase = ""
            continue
        }

        $info = Read-ServerJson
        if ($null -ne $info -and $info.port) {
            $port = [int]$info.port
            $health = Query-Healthz -Port $port
            if ($null -ne $health) {
                $script:currentPort = $port
                # Open browser as soon as HTTP is up (or if port changed after restart)
                if ((-not $browserOpened) -or ($port -ne $lastOpenedPort)) {
                    Open-GameBrowser -Port $port
                    $browserOpened = $true
                    $lastOpenedPort = $port
                }

                $phase = [string]$health.phase
                $prog = 0.0
                try { $prog = [double]$health.progress } catch {}
                $pct = [int][Math]::Round($prog * 100.0)
                $detail = ""
                try { $detail = [string]$health.detail } catch {}

                if ($phase -eq "loading") {
                    if ($lastLoggedPhase -ne "loading:$pct") {
                        Write-Log "Loading progress: $pct% ($detail)"
                        $lastLoggedPhase = "loading:$pct"
                    }
                    Update-Ui -Status "First-start compilation ($pct%)..." -Detail $detail -Pct ([Math]::Max(5, $pct)) -CanOpen $true
                } elseif ($phase -eq "ready") {
                    if (-not $readyReached) {
                        Write-Log "Server ready on 127.0.0.1:$port"
                        $readyReached = $true
                    }
                    Update-Ui -Status "Running on http://127.0.0.1:$port/" -Detail "Close this window to stop the server." -Pct 100 -CanOpen $true
                    if ($env:SQUISHY_TEST_STOP_AFTER_READY -eq "1") {
                        Write-Log "SQUISHY_TEST_STOP_AFTER_READY=1 reached; exiting cleanly"
                        break
                    }
                } else {
                    Update-Ui -Status "Server phase: $phase" -Detail $detail -Pct $pct -CanOpen $true
                }
            }
        }

        if ($testDurationSec -gt 0 -and ((Get-Date) - $startedAt).TotalSeconds -ge $testDurationSec) {
            Write-Log "SQUISHY_LAUNCHER_TEST_SECONDS reached; exiting cleanly"
            break
        }

        Start-Sleep -Milliseconds 150
    }
} finally {
    Write-Log "Launcher stopping server"
    Stop-ServerProcess -Proc $serverProc
    Remove-Item -Path $ServerJsonPath -Force -ErrorAction SilentlyContinue
    if ($null -ne $form -and (-not $form.IsDisposed)) {
        $form.Dispose()
    }
}
exit 0
