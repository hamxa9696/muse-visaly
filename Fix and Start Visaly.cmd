<# :
@echo off & title Fix and Start Visaly & set "VISALY_FIX_DIR=%~dp0" & set "VISALY_FIX_FILE=%~f0" & "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "iex (Get-Content -LiteralPath $env:VISALY_FIX_FILE -Raw)" & exit /b
#>
# Fix and Start Visaly — one double-click, no commands to type.
#
# What it does, in order, saying each step in plain words:
#   1. Updates Visaly (git pull). If that fails, it stops and
#      changes nothing else.
#   2. Runs the 29 extension checks and says PASS or FAIL.
#   3. Retires the old hand-made launcher files in this folder
#      (renames them to .old — never deletes anything).
#   4. Points the desktop "Visaly" shortcut at the official launcher.
#   5. Starts Visaly once and opens it in your chosen Chrome profile.
#   6. Saves a plain report: Visaly-fix-log.txt on your Desktop.
#
# Safe to run again. It never deletes files, never closes programs,
# and never changes your Chrome profiles.

$ErrorActionPreference = 'Continue'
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
        Say 'Not finished. Send the report file (Visaly-fix-log.txt) for help.'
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
$candidates += (Join-Path $HOME 'Documents\ChatGPT\Visaly\muse-visaly')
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
    Fail 'Git is not installed, so Visaly cannot update itself. Nothing was changed.'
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

# --- 2. the 29 extension checks
Say ''
Say 'Step 2 of 6: Running the 29 extension checks...'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = Join-Path $root 'src'
$checkOut = & $python -m unittest tests.test_place_extension 2>&1 | Out-String
$checkCode = $LASTEXITCODE
foreach ($line in ($checkOut -split "`r?`n")) {
    if ($line.Trim()) { $script:LogLines.Add($line) }
}
if ($checkOut -match 'Ran (\d+) tests') { $ran = $Matches[1] } else { $ran = '?' }
if ($checkCode -eq 0) {
    Say "Checks: PASS ($ran of $ran)."
} else {
    Fail "Checks: FAIL (see the report file for details)."
}

# --- 3. retire the old hand-made launcher (rename only, never delete)
Say ''
Say 'Step 3 of 6: Retiring the old hand-made launcher...'
foreach ($name in @('launch_desktop.pyw', 'visaly.ico')) {
    $old = Join-Path $root $name
    if (-not (Test-Path -LiteralPath $old)) {
        Say "  $name : not there, nothing to do."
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
        Say "  $name : renamed to $(Split-Path -Leaf $target) (not deleted)."
    } catch {
        Fail "Could not rename $name. Close anything using it and run this again."
    }
}

# --- 4. desktop shortcut -> official launcher
Say ''
Say 'Step 4 of 6: Pointing the desktop shortcut at the official launcher...'
try {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
    $launcher = Join-Path $root 'scripts\launch_desktop.pyw'
    if (-not (Test-Path -LiteralPath $launcher)) {
        Fail 'The official launcher is missing. The update may not have finished.'
    } else {
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut((Join-Path $desktop 'Visaly.lnk'))
        if (Test-Path -LiteralPath $pythonw) {
            $link.TargetPath = $pythonw
        } else {
            $link.TargetPath = $python
        }
        $link.Arguments = '"' + $launcher + '"'
        $link.WorkingDirectory = $root
        $link.Description = 'Start Visaly'
        $link.Save()
        Say 'Desktop shortcut "Visaly" now uses the official launcher.'
    }
} catch {
    Fail 'Could not update the desktop shortcut.'
}

# --- 5. start Visaly once, open it once in the chosen Chrome profile
Say ''
Say 'Step 5 of 6: Starting Visaly...'
$launcher = Join-Path $root 'scripts\launch_desktop.pyw'
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
$starter = $python
if (Test-Path -LiteralPath $pythonw) { $starter = $pythonw }
try {
    Start-Process -FilePath $starter -ArgumentList ('"' + $launcher + '"') -WorkingDirectory $root
} catch {
    Fail 'Visaly could not be started.'
}
$answering = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $probe = New-Object System.Net.Sockets.TcpClient
        $probe.Connect('127.0.0.1', 8765)
        $probe.Close()
        $answering = $true
        break
    } catch {
        Start-Sleep -Milliseconds 500
    }
}
if ($answering) {
    Say 'Visaly is running and should now be open in your Chrome profile.'
} else {
    Fail 'Visaly did not start within 30 seconds.'
}

# --- 6. plain report: diagnostics + extension state
Say ''
Say 'Step 6 of 6: Writing the report...'
$diagCode = 'from ja import extension_place as e; s = e.status(); ' +
    'print(s.get("diagnostics", "")); ' +
    'print("Extension installed:", bool(s.get("installed"))); ' +
    'print("Extension paired:", bool(s.get("paired"))); ' +
    'print("Employer-site permission:", s.get("permission_state"))'
$diag = & $python -c $diagCode 2>&1 | Out-String
if ($LASTEXITCODE -eq 0 -and $diag.Trim()) {
    foreach ($line in ($diag.Trim() -split "`r?`n")) { Say $line }
} else {
    Fail 'Could not read the diagnostics.'
}

if ($script:Failed) { Finish $root 1 }
Finish $root 0
