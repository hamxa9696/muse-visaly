<# :
@echo off & title Fix and Start Visaly & set "VISALY_FIX_DIR=%~dp0" & set "VISALY_FIX_FILE=%~f0" & "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "iex (Get-Content -LiteralPath $env:VISALY_FIX_FILE -Raw)" & exit /b
#>
# Fix and Start Visaly — one double-click, no commands to type.
#
# What it does, in order, saying each step in plain words:
#   1. Updates Visaly (git pull). If that fails, it stops and
#      changes nothing else.
#   2. Runs the extension checks and says if all is good.
#   3. Puts the old start files in this folder away
#      (renames them to .old — never deletes anything).
#   4. Makes the desktop "Visaly" button start Visaly, then reads
#      the button back to prove it points at the official launcher
#      (an old button pointing at a hand-made start file is fixed).
#   5. Starts Visaly once through that official launcher and waits
#      until Visaly answers on its number (VISALY_PORT, normally
#      8765). If it does
#      not answer, this says so and puts the start report's last
#      lines in the help report. It never says Done falsely.
#   6. Saves a help report: Visaly-fix-log.txt on your Desktop.
#
# Safe to run again. It never deletes files, never closes programs,
# and never changes your Chrome profiles.

$ErrorActionPreference = 'Continue'
# One run at a time: a second double-click must not start a second
# PowerShell that opens Chrome again.
$script:Mutex = New-Object System.Threading.Mutex($false, 'VisalyFixAndStart')
if (-not $script:Mutex.WaitOne(0)) {
    Write-Host 'Fix and Start Visaly is already running. Look at that window.'
    Start-Sleep -Seconds 3
    exit 1
}
$script:Failed = $false
$script:LogLines = New-Object System.Collections.Generic.List[string]

function Say([string]$line) {
    Write-Host $line
    $script:LogLines.Add($line)
}
function Fail([string]$line) {
    Say "PROBLEM: $line"
    $script:Failed = $true
}
function Save-Log([string]$folder) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $target = $null
    if ($desktop -and (Test-Path -LiteralPath $desktop)) {
        $target = Join-Path $desktop 'Visaly-fix-log.txt'
    } elseif ($folder) {
        $target = Join-Path $folder 'Visaly-fix-log.txt'
    }
    if ($target) {
        try {
            Set-Content -LiteralPath $target -Value $script:LogLines -Encoding UTF8
            Write-Host "Report saved: $target"
        } catch {
            Write-Host "Could not save the report file."
        }
    }
}
function Finish([string]$folder, [int]$code) {
    Say ''
    if ($code -eq 0) {
        Say 'Done - now follow Step 1 on screen.'
    } else {
        Say 'Not finished. Send the help report file (Visaly-fix-log.txt) for help.'
    }
    Save-Log $folder
    if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
        Read-Host 'Press Enter to close this window' | Out-Null
    }
    exit $code
}

Say 'Fix and Start Visaly'
Say '===================='
Say ''

# --- find the Visaly folder (this file's folder, or the usual places)
$here = $env:VISALY_FIX_DIR
$candidates = @()
if ($here) { $candidates += $here.TrimEnd('\') }
$candidates += (Join-Path $HOME 'Visaly')
$root = $null
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path -LiteralPath (Join-Path $candidate 'install.ps1'))) {
        $root = $candidate
        break
    }
}
if (-not $root) {
    Fail 'I could not find the Visaly folder. Put this file in the Visaly folder and double-click it again.'
    Finish $null 2
}
Say "Visaly folder: $root"
Set-Location -LiteralPath $root

# --- 1. update
Say ''
Say 'Step 1 of 6: Updating Visaly...'
$git = Get-Command git -ErrorAction SilentlyContinue
if (-not $git) {
    Fail 'Git is not on this computer, so Visaly cannot update itself. Nothing was changed.'
    Finish $root 2
}
$pull = & git pull --ff-only 2>&1 | Out-String
Say $pull.Trim()
if ($LASTEXITCODE -ne 0) {
    Fail 'The update did not work (no internet, or local changes conflict). Nothing else was changed.'
    Finish $root 2
}
Say 'Update done.'

# --- find Python (the one Visaly itself uses first)
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $found = Get-Command py -ErrorAction SilentlyContinue
    if ($found) { $python = 'py' } else { $python = 'python' }
}

# --- 2. the extension checks
Say ''
Say 'Step 2 of 6: Running the extension checks...'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = Join-Path $root 'src'
$checkOut = & $python -m unittest tests.test_place_extension 2>&1 | Out-String
$checkCode = $LASTEXITCODE
foreach ($line in ($checkOut -split "`r?`n")) {
    if ($line.Trim()) { $script:LogLines.Add($line) }
}
if ($checkOut -match 'Ran (\d+) tests') { $ran = $Matches[1] } else { $ran = '?' }
if ($checkCode -eq 0) {
    Say "PASS: checks all good ($ran of $ran)."
} else {
    Fail "Checks: something is wrong. Send the help report file for help."
}

# --- 3. retire the old hand-made launcher (rename only, never delete)
Say ''
Say 'Step 3 of 6: Tidying the old start files...'
foreach ($name in @('launch_desktop.pyw', 'visaly.ico')) {
    $old = Join-Path $root $name
    if (-not (Test-Path -LiteralPath $old)) {
        Say "  $name : not here. Nothing to do."
        continue
    }
    $tracked = & git ls-files -- $name 2>$null
    if ($tracked) {
        Say "  $name : part of Visaly, left alone."
        continue
    }
    $target = "$old.old"
    $n = 2
    while (Test-Path -LiteralPath $target) {
        $target = "$old.old$n"
        $n += 1
    }
    try {
        Rename-Item -LiteralPath $old -NewName (Split-Path -Leaf $target)
        Say "  $name : renamed to $(Split-Path -Leaf $target). Not deleted."
    } catch {
        Fail "Could not rename $name. Close anything using it and run this again."
    }
}

# --- 4. desktop shortcut -> official launcher
Say ''
Say 'Step 4 of 6: Making the desktop Visaly button work...'
try {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
    $launcher = Join-Path $root 'scripts\launch_desktop.pyw'
    if (-not (Test-Path -LiteralPath $launcher)) {
        Fail 'A Visaly file is missing. The update may not have finished.'
    } else {
        $shell = New-Object -ComObject WScript.Shell
        $shortcutPath = Join-Path $desktop 'Visaly.lnk'
        # What does the button point at now? An update alone does not
        # change it: it may still point at an old hand-made start
        # file in the Visaly folder root. That is fixed below.
        $oldIcon = $null
        if (Test-Path -LiteralPath $shortcutPath) {
            $before = $shell.CreateShortcut($shortcutPath)
            $oldIcon = $before.IconLocation
            Say "Desktop button before: $($before.TargetPath) $($before.Arguments)"
            $looksOurs = ($before.TargetPath -like "$root*") -or
                ($before.Arguments -like "*$root*") -or
                ($before.WorkingDirectory -eq $root)
            if (-not $looksOurs) {
                Fail 'The desktop Visaly button starts something else, so it was left alone. Move it, then run this again.'
                Finish $root 1
            }
            if ($before.Arguments -match 'launch_desktop\.pyw' -and
                $before.Arguments -notmatch 'scripts\\launch_desktop\.pyw') {
                Say 'The button pointed at the old start file. Fixing it now.'
            }
        } else {
            Say 'No desktop button yet. Making one now.'
        }
        $link = $shell.CreateShortcut($shortcutPath)
        if (Test-Path -LiteralPath $pythonw) {
            $link.TargetPath = $pythonw
        } else {
            $link.TargetPath = $python
        }
        $link.Arguments = '"' + $launcher + '"'
        $link.WorkingDirectory = $root
        $link.Description = 'Start Visaly'
        if ($oldIcon) { $link.IconLocation = $oldIcon }
        $link.Save()
        # Read it back and prove it: target, official launcher,
        # working folder. No proof, no PASS.
        $check = $shell.CreateShortcut($shortcutPath)
        Say "Desktop button now: $($check.TargetPath) $($check.Arguments)"
        Say "Desktop button folder: $($check.WorkingDirectory)"
        if ($check.Arguments -match 'scripts\\launch_desktop\.pyw' -and
            $check.WorkingDirectory -eq $root -and
            (Test-Path -LiteralPath $check.TargetPath)) {
            Say 'PASS: desktop button points at the official launcher.'
        } else {
            Fail 'The desktop button could not be proved right.'
        }
    }
} catch {
    Fail 'Could not fix the desktop Visaly button.'
}

# --- 5. start Visaly once, open it once in the chosen Chrome profile
Say ''
if ($script:Failed) {
    Say ''
    Say 'A step above failed, so Visaly was not started.'
    Finish $root 1
}
Say 'Step 5 of 6: Starting Visaly...'
$launcher = Join-Path $root 'scripts\launch_desktop.pyw'
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
$starter = $python
if (Test-Path -LiteralPath $pythonw) { $starter = $pythonw }
$port = 8765
if ($env:VISALY_PORT -match '^\d+$') {
    $candidatePort = [int]$env:VISALY_PORT
    if ($candidatePort -ge 1024 -and $candidatePort -le 65535) { $port = $candidatePort }
}
function Test-VisalyAnswering {
    # Bit 51: any HTTP answer is not proof. The identity answer must
    # name Visaly and the build this folder expects; an old server
    # from before the update has no identity and must not pass.
    try {
        $reply = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/filler/identity" -UseBasicParsing -TimeoutSec 2
        $identity = $reply.Content | ConvertFrom-Json
        $expected = (Get-Content -LiteralPath (Join-Path $root 'extension\build.json') -Raw | ConvertFrom-Json).build
        return ($identity.app -eq 'Visaly' -and $identity.extension_build -eq $expected)
    } catch {
        return $false
    }
}
# Restart an old own server first (never a foreign program), so the
# launcher below opens the new build, not the stale one.
$refreshOut = & $python -m ja.desktop_launch --refresh-server 2>&1 | Out-String
$refreshCode = $LASTEXITCODE
foreach ($line in ($refreshOut.Trim() -split "`r?`n")) { if ($line.Trim()) { Say $line.Trim() } }
if ($refreshCode -ne 0) {
    Fail 'The old Visaly still running could not be restarted. Close Visaly completely, then run this again.'
    Finish $root 1
}
$wasRunning = Test-VisalyAnswering
if ($wasRunning) {
    Say 'Visaly was already running on this build.'
}
# Proof, not a claim: the official launcher exits nonzero when the
# server or the window did not open.
$launchOut = & $python -m ja.desktop_launch 2>&1 | Out-String
$launchCode = $LASTEXITCODE
foreach ($line in ($launchOut.Trim() -split "`r?`n")) { if ($line.Trim()) { Say $line.Trim() } }
if ($launchCode -ne 0) {
    Fail 'Visaly did not open. The message above says why.'
}
$answering = $false
for ($i = 0; $i -lt 60; $i++) {
    if (Test-VisalyAnswering) {
        $answering = $true
        break
    }
    Start-Sleep -Milliseconds 500
}
if ($answering) {
    Say "PASS: Visaly server is answering at http://127.0.0.1:$port and proved this build."
    Say 'Visaly is running and its window opened (or was already opening).'
} else {
    Fail 'Visaly did not start within 30 seconds. No window was opened to a dead page.'
    $dataHome = if ($env:JA_DATA_HOME) { $env:JA_DATA_HOME } else { Join-Path $HOME 'job-apply-data' }
    $launcherLog = Join-Path $dataHome 'visaly-launcher.log'
    Say "Start report: $launcherLog"
    if (Test-Path -LiteralPath $launcherLog) {
        Say 'Last lines of the start report:'
        foreach ($line in @(Get-Content -LiteralPath $launcherLog -Tail 40)) {
            Say "  $line"
        }
    } else {
        Say 'No start report file was found.'
    }
}

# --- 6. help report (technical detail lives in the report file)
Say ''
Say 'Step 6 of 6: Writing the help report...'
$diagCode = 'from ja import extension_place as e; s = e.status(); ' +
    'print(s.get("diagnostics", "")); ' +
    'print("Visaly is in Chrome:", "yes" if s.get("installed") else "not yet"); ' +
    'print("Code worked:", "yes" if s.get("paired") else "not yet"); ' +
    'print("Allow on employer sites:", "yes" if s.get("permission_state") == "granted" else "not yet")'
$diag = & $python -c $diagCode 2>&1 | Out-String
if ($LASTEXITCODE -eq 0 -and $diag.Trim()) {
    foreach ($line in ($diag.Trim() -split "`r?`n")) { Say $line }
} else {
    Fail 'Could not read the help report.'
}

if ($script:Failed) { Finish $root 1 }
Finish $root 0
