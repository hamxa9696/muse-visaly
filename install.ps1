# Visaly installer for Windows 10 and 11 (the same steps as install.sh).
# Double-click "Install Visaly.cmd" in this folder, or run:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1 [-Writer codex|claude|both|none] [-NoStart]
# It installs what is missing (Python with winget, the writer you pick), opens the writer's
# sign-in in its own window (you sign in there, in your browser; nothing here sees a password),
# then starts Visaly. Everything goes into this folder and your own user profile.
#   -Writer  which writer to install when none is ready. Not given: asked in a window; when
#            Claude Code or Codex runs this, the writer it runs on; otherwise skipped.
#   -NoStart do not start Visaly at the end.  JA_NO_AUTO_INSTALL=1: install no system software.
param([ValidateSet('', 'codex', 'claude', 'both', 'none')][string]$Writer = '', [switch]$NoStart)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

$root = $PSScriptRoot
$codexDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$claudeDir = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $HOME '.claude' }
$binDir = if ($env:JA_BIN_DIR) { $env:JA_BIN_DIR } else { Join-Path $HOME '.local\bin' }
$dataHome = if ($env:JA_DATA_HOME) { $env:JA_DATA_HOME } else { Join-Path $HOME 'job-apply-data' }
$marker = 'rem rolecraft-managed'

function Stop-Install([string]$message, [int]$code = 2) {
    Write-Host $message -ForegroundColor Red
    exit $code
}

# --- Python 3.11 or later: JA_PYTHON, else the py launcher, else python on PATH
function Find-Python {
    $tries = @()
    if ($env:JA_PYTHON) { $tries += , @($env:JA_PYTHON) }
    $tries += , @('py', '-3')
    # every python on PATH, not only the first (an older 3.10 earlier on PATH hid a newer one),
    # then the folders python.org's installer uses when PATH was not ticked
    foreach ($name in @('python', 'python3')) {
        foreach ($cmd in @(Get-Command $name -All -CommandType Application -ErrorAction SilentlyContinue)) {
            $tries += , @($cmd.Source)
        }
    }
    foreach ($base in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), $env:ProgramFiles)) {
        if (-not $base -or -not (Test-Path $base)) { continue }
        foreach ($dir in @(Get-ChildItem -LiteralPath $base -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending)) {
            $exe = Join-Path $dir.FullName 'python.exe'
            if (Test-Path $exe) { $tries += , @($exe) }
        }
    }
    foreach ($try in $tries) {
        $exe = $try[0]
        $rest = @($try | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            # no double quotes in the code: Windows PowerShell 5.1 strips them from a program's
            # arguments, which made this check a syntax error and every Python look missing
            $found = & $exe @rest -c 'import sys; print(sys.executable if sys.version_info >= (3, 11) else str())' 2>$null
        } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path $found.Trim())) { return $found.Trim() }
    }
    return $null
}

# the PATH as a new window would have it: after a winget or npm install in this same window
function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($machine, $user, $env:Path) | Where-Object { $_ }) -join ';'
}

# installs nothing when JA_NO_AUTO_INSTALL is set, in CI, or where winget is missing
function Install-WithWinget([string]$id, [string[]]$extra = @()) {
    if ($env:JA_NO_AUTO_INSTALL -or $env:CI) { return $false }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return $false }
    Write-Host "Installing $id with winget (Windows' own app installer)..."
    & winget install -e --id $id --silent --accept-package-agreements --accept-source-agreements @extra | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host "winget could not install $id (see above)." -ForegroundColor Yellow
        return $false
    }
    Update-SessionPath
    return $true
}

$python = Find-Python
if (-not $python -and (Install-WithWinget 'Python.Python.3.12' @('--scope', 'user'))) { $python = Find-Python }
if (-not $python) {
    Stop-Install ("Visaly requires Python 3.11 or later. Install it from https://www.python.org/downloads/ " +
        "(tick 'Add python.exe to PATH'), then run this installer again.") 1
}
Write-Host "Using Python: $python"

# --- what would be replaced must be ours (a junction to this skill folder, or our ja.cmd)
$targets = @()
$hasCodex = [bool](Get-Command codex -ErrorAction SilentlyContinue)
$hasClaude = [bool](Get-Command claude -ErrorAction SilentlyContinue)
if ($hasCodex -or (Test-Path $codexDir)) { $targets += (Join-Path $codexDir 'skills\rolecraft') }
if ($hasCodex -or (Test-Path (Join-Path $HOME '.agents'))) { $targets += (Join-Path $HOME '.agents\skills\rolecraft') }
if ($hasClaude -or (Test-Path $claudeDir)) { $targets += (Join-Path $claudeDir 'skills\rolecraft') }
$skill = Join-Path $root 'skill'

function Test-OurLink([string]$path) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    if (-not $item -or -not $item.LinkType) { return $false }
    $target = @($item.Target)[0]
    return ($target -and ([IO.Path]::GetFullPath($target.TrimEnd('\')) -eq [IO.Path]::GetFullPath($skill)))
}

foreach ($path in $targets) {
    if ((Test-Path -LiteralPath $path) -and -not (Test-OurLink $path)) {
        Stop-Install "Existing path needs to be moved before installation: $path"
    }
}
foreach ($name in @('ja.cmd', 'visaly.cmd')) {
    $wrapper = Join-Path $binDir $name
    if ((Test-Path -LiteralPath $wrapper) -and -not ((Get-Content -LiteralPath $wrapper -Raw) -match $marker)) {
        Stop-Install "Existing path needs to be moved before installation: $wrapper"
    }
}

# --- the virtual environment
$venv = Join-Path $root '.venv'
if (Test-Path -LiteralPath $venv) {
    $item = Get-Item -LiteralPath $venv -Force
    if ($item.LinkType -or -not (Test-Path (Join-Path $venv '.rolecraft-managed'))) {
        Stop-Install "Existing virtual environment is outside this installer's ownership: $venv"
    }
}
Write-Host 'Step 1 of 4: making the Python folder Visaly uses...'
# Ownership marker first: an interrupt during venv creation used to
# leave a markerless .venv the next run refused as foreign, for ever.
New-Item -ItemType Directory -Force $venv | Out-Null
New-Item -ItemType File -Force (Join-Path $venv '.rolecraft-managed') | Out-Null
& $python -m venv "$venv"
if ($LASTEXITCODE -ne 0) { Stop-Install 'Python could not create the virtual environment.' 1 }
New-Item -ItemType File -Force (Join-Path $venv '.rolecraft-managed') | Out-Null
$venvPython = Join-Path $venv 'Scripts\python.exe'
Write-Host 'Step 2 of 4: installing Visaly and its parts (a few minutes)...'
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { Write-Host 'pip could not be updated; continuing with the pip that is there.' -ForegroundColor Yellow }
& $venvPython -m pip install --require-hashes -r (Join-Path $root 'requirements.lock')
if ($LASTEXITCODE -ne 0) { Stop-Install 'Installing Visaly parts failed the pinned-download check (see above).' 1 }
& $venvPython -m pip install --no-deps -e "$root"
if ($LASTEXITCODE -ne 0) { Stop-Install 'Installing Visaly failed (see the messages above).' 1 }

# --- the browser that prints PDFs and opens filled forms
$chromiumFile = Join-Path $venv 'rolecraft-chromium'
if ($env:JA_CHROMIUM) {
    $foundChromium = Get-Command $env:JA_CHROMIUM -ErrorAction SilentlyContinue
    if (-not $foundChromium) {
        Stop-Install 'JA_CHROMIUM names a browser that is not on this computer. Fix it or unset it, then run this again.'
    }
    $env:JA_CHROMIUM = $foundChromium.Source
}
# Visaly's own form window needs Playwright's Chromium (Google Chrome no longer loads a helper
# from a folder), so it is installed even when JA_CHROMIUM names another browser for PDFs.
# It goes into Visaly's own folder, not %LOCALAPPDATA%: an install run by an app from the
# Microsoft Store (the Codex or Claude app) sees a private copy of %LOCALAPPDATA%, where the
# browser cannot be found by Visaly or started by Windows. Visaly looks here first.
if (-not $env:PLAYWRIGHT_BROWSERS_PATH) { $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $venv 'ms-playwright' }
Write-Host 'Step 3 of 4: installing the browser part Visaly fills forms with...'
& $venvPython -m playwright install chromium
if ($LASTEXITCODE -ne 0) { Stop-Install 'The browser part could not be downloaded. Check the internet connection and run this again.' 1 }

$env:PYTHONUTF8 = '1'
Write-Host 'Step 4 of 4: checking everything works...'
& (Join-Path $venv 'Scripts\ja.exe') doctor --render
if ($LASTEXITCODE -ne 0) { Stop-Install 'Visaly is installed but its check failed (see above).' 1 }
if ($env:JA_CHROMIUM) { Set-Content -LiteralPath $chromiumFile -Value $env:JA_CHROMIUM -Encoding UTF8 }

# --- the candidate data folder (private to this Windows user by default)
New-Item -ItemType Directory -Force (Join-Path $dataHome 'candidates') | Out-Null

# --- `ja` and `visaly` by name: small wrappers in the user's bin folder, in Python's UTF-8 mode
New-Item -ItemType Directory -Force $binDir | Out-Null
foreach ($name in @('ja', 'visaly')) {
    $exe = Join-Path $venv "Scripts\$name.exe"
    $text = "@echo off`r`n$marker`r`nsetlocal`r`nset PYTHONUTF8=1`r`n`"$exe`" %*`r`n"
    Set-Content -LiteralPath (Join-Path $binDir "$name.cmd") -Value $text -Encoding ASCII -NoNewline
}

# --- the skill for Codex and Claude Code: a directory junction (no administrator rights needed)
foreach ($path in $targets) {
    New-Item -ItemType Directory -Force (Split-Path -Parent $path) | Out-Null
    if (-not (Test-Path -LiteralPath $path)) {
        New-Item -ItemType Junction -Path $path -Target $skill | Out-Null
    }
}

# --- a "Visaly" shortcut on the desktop: starts the dashboard and opens it in
# Visaly's own app-mode window (Chrome/Edge --app), not a browser tab.
# The shortcut icon is Visaly's real icon: Visaly.ico embeds web\public\icon-512.png.
$iconPath = Join-Path $venv 'Visaly.ico'
try {
    & (Join-Path $venv 'Scripts\python.exe') -m ja.desktop_app windows-icon --out $iconPath --repo $root | Out-Host
    if ($LASTEXITCODE -ne 0) { $iconPath = $null }
} catch { $iconPath = $null }
$starter = Join-Path $venv 'Start Visaly.cmd'
$visaly = Join-Path $venv 'Scripts\visaly.exe'
$starterText = "@echo off`r`n$marker`r`ntitle Visaly - keep this window open while you use Visaly`r`n" +
    "set PYTHONUTF8=1`r`n`"$visaly`"`r`n"
Set-Content -LiteralPath $starter -Value $starterText -Encoding ASCII -NoNewline
$shortcutOk = $true
try {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $shell = New-Object -ComObject WScript.Shell
    $linkPath = Join-Path $desktop 'Visaly.lnk'
    if (Test-Path -LiteralPath $linkPath) {
        $existing = $shell.CreateShortcut($linkPath)
        $ours = ($existing.TargetPath -eq (Join-Path $venv 'Start Visaly.cmd')) -or
            ($existing.TargetPath -eq (Join-Path $venv 'Scripts\pythonw.exe') -and
             $existing.Arguments -like "*$(Join-Path $root 'scripts\launch_desktop.pyw')*")
        if (-not $ours) {
            Stop-Install "A desktop shortcut named Visaly already exists and does not start this copy of Visaly: $linkPath. Move it, then run this again."
        }
    }
    $link = $shell.CreateShortcut($linkPath)
    # Official launcher: starts the server once, records the launch,
    # opens the dashboard once in its own app-mode window in the
    # chosen Chrome profile (Edge only when Chrome is absent; no
    # profile chooser, never a bare browser launch). A hand-made
    # local launcher bypasses the launch record and is not supported.
    $pythonw = Join-Path $venv 'Scripts\pythonw.exe'
    $launcher = Join-Path $root 'scripts\launch_desktop.pyw'
    $official = $false
    if ((Test-Path -LiteralPath $pythonw) -and
        (Test-Path -LiteralPath $launcher)) {
        $link.TargetPath = $pythonw
        $link.Arguments = '"' + $launcher + '"'
        $official = $true
    } else {
        $link.TargetPath = $starter
    }
    $link.WorkingDirectory = $root
    $link.Description = 'Start Visaly'
    if ($iconPath -and (Test-Path -LiteralPath $iconPath)) {
        $link.IconLocation = "$iconPath,0"
    }
    $link.Save()
    # Read the shortcut back and prove it: pythonw target, official
    # launcher argument, Visaly folder as working directory. The
    # launcher itself also sets cwd/PYTHONPATH for the server child,
    # so the shortcut folder can never starve it of Visaly's code.
    $check = $shell.CreateShortcut((Join-Path $desktop 'Visaly.lnk'))
    if (-not $official) {
        Write-Host 'Desktop button uses the start file (no pythonw found).'
    } elseif ($check.Arguments -match 'scripts\\launch_desktop\.pyw' -and
        $check.WorkingDirectory -eq $root -and
        (Test-Path -LiteralPath $check.TargetPath)) {
        Write-Host 'PASS: desktop button points at the official launcher.'
        if ($iconPath -and $check.IconLocation -like "$iconPath*") {
            Write-Host 'PASS: desktop button uses the Visaly icon.'
        }
    } else {
        $shortcutOk = $false
        Write-Host 'The desktop button was made, but could not be proved right. Run Fix and Start Visaly.' -ForegroundColor Yellow
    }
} catch {
    if ($_.Exception.Message -like '*already exists and does not start*') { throw }
    $shortcutOk = $false
    Write-Host "No desktop shortcut was made. Start Visaly with: $starter" -ForegroundColor Yellow
}

# --- visaly:// wake address (Bit 80): the extension's "Open Visaly
# for me" when the server is down. Per-user registration only; it
# runs the same official launcher as the desktop button.
try {
    $pythonwExe = Join-Path $venv 'Scripts\pythonw.exe'
    $launcherPyw = Join-Path $root 'scripts\launch_desktop.pyw'
    if ((Test-Path -LiteralPath $pythonwExe) -and
        (Test-Path -LiteralPath $launcherPyw)) {
        $proto = 'HKCU:\Software\Classes\visaly'
        New-Item -Path $proto -Force | Out-Null
        Set-ItemProperty -Path $proto -Name '(Default)' -Value 'URL:Visaly'
        Set-ItemProperty -Path $proto -Name 'URL Protocol' -Value ''
        $cmdKey = Join-Path $proto 'shell\open\command'
        New-Item -Path $cmdKey -Force | Out-Null
        Set-ItemProperty -Path $cmdKey -Name '(Default)' -Value ('"' + $pythonwExe + '" "' + $launcherPyw + '"')
        Write-Host 'PASS: visaly:// wake address registered for this user.'
    }
} catch {
    Write-Host 'The visaly:// wake address could not be registered; the desktop button still starts Visaly.' -ForegroundColor Yellow
}

# --- PATH for the user (not the whole computer)
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not $userPath) { $userPath = '' }
if (-not (($userPath -split ';') -contains $binDir)) {
    [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $binDir).TrimStart(';'), 'User')
    Write-Host "Added $binDir to your PATH. Open a new PowerShell window to run ja by name."
}
# --- the writer: Claude Code or Codex on the candidate's own plan (installed and signed in once)
$venvPython = Join-Path $venv 'Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
# Windows PowerShell by its full path: some computers' PATH lacks its folder
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$asked = -not $env:CI -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected

function Get-Writers {
    try {
        $json = & $venvPython -m ja.writer_check --json | Out-String
        if ($LASTEXITCODE -ne 0 -or -not $json.Trim()) { throw 'writer check failed' }
        return ($json | ConvertFrom-Json)
    } catch {
        Write-Host 'The writing-helper check did not finish. The Writer step in Visaly will check again.' -ForegroundColor Yellow
        return [pscustomobject]@{ ready = @(); writers = [pscustomobject]@{
            codex = [pscustomobject]@{ found = $false; signed_in = $null; path = $null }
            claude = [pscustomobject]@{ found = $false; signed_in = $null; path = $null } } }
    }
}

function Install-Writer([string]$name) {
    if ($name -eq 'claude') {  # the official installer: no Node.js needed
        Write-Host 'Installing Claude Code (the official installer from claude.ai)...'
        # in a PowerShell of its own, so nothing it does can end this installer
        & $ps -NoProfile -ExecutionPolicy Bypass -Command 'irm https://claude.ai/install.ps1 | iex' | Out-Host
        if ($LASTEXITCODE -ne 0) { Write-Host 'Claude Code could not be installed (see above). The Writer step in Visaly shows how.' -ForegroundColor Yellow }
    } else {
        if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Install-WithWinget 'OpenJS.NodeJS.LTS' | Out-Null }
        if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
            Write-Host 'Codex needs Node.js, which could not be installed here: https://nodejs.org' -ForegroundColor Yellow
            return
        }
        Write-Host 'Installing Codex (npm install -g @openai/codex)...'
        & npm install -g '@openai/codex' | Out-Host
        if ($LASTEXITCODE -ne 0) { Write-Host 'Codex could not be installed (see above). The Writer step in Visaly shows how.' -ForegroundColor Yellow }
    }
    Update-SessionPath
}

# the agent running this installer is itself a writer on the candidate's plan: that one
function Get-AgentWriter {
    if ($env:CLAUDECODE) { return 'claude' }
    foreach ($name in @('CODEX_THREAD_ID', 'CODEX_SANDBOX', 'CODEX_SANDBOX_NETWORK_DISABLED', 'CODEX_CI')) {
        if ([Environment]::GetEnvironmentVariable($name)) { return 'codex' }
    }
    return ''
}

$pick = $Writer.ToLower()
if (-not $pick -and -not $asked) { $pick = Get-AgentWriter }
$writers = Get-Writers
if (-not @($writers.ready).Count) {
    if (-not $pick -and $asked) {
        Write-Host 'Visaly writes with your own Codex (ChatGPT plan) or Claude (Claude plan).'
        $pick = switch (Read-Host 'Which do you use? 1 = ChatGPT (Codex), 2 = Claude, 3 = both, Enter = skip') {
            '1' { 'codex' } '2' { 'claude' } '3' { 'both' } default { 'none' }
        }
    }
    if ($pick -and $pick -notin @('codex', 'claude', 'both', 'none')) { Stop-Install "-Writer must be codex, claude, both or none (got: $Writer)." }
    foreach ($name in @('codex', 'claude')) {
        if ($pick -in @($name, 'both') -and -not $writers.writers.$name.found) { Install-Writer $name }
    }
    $writers = Get-Writers
}

# sign-in: in a window of its own, where the candidate signs in in their browser. Nothing here
# reads, stores or types a password; Visaly's Writer step checks again once it is done.
$signIn = @{ claude = @('auth', 'login'); codex = @('login') }
if (-not @($writers.ready).Count -and -not $env:CI -and $pick -ne 'none') {
    foreach ($name in @('codex', 'claude')) {
        $item = $writers.writers.$name
        if (-not $item.found -or $item.signed_in -eq $true) { continue }
        if ($pick -and $pick -notin @($name, 'both')) { continue }
        $exe = $item.path -replace "'", "''"
        $line = "Write-Host 'Sign in to $name in the browser page that opens, then close this window.'; & '$exe' $($signIn[$name] -join ' ')"
        Start-Process $ps -ArgumentList @('-NoProfile', '-NoExit', '-Command', $line)
        Write-Host "A window opened to sign in to $name. Sign in there; Visaly sees it by itself."
    }
}
& $venvPython -m ja.writer_check | Out-Host

# --- start Visaly. Bit 51: a copy already running must be THIS build,
# proved by identity; an old own server is restarted for you, a
# foreign program on the port is never closed.
$port = 8765
if ($env:VISALY_PORT) {
    if ($env:VISALY_PORT -notmatch '^\d+$' -or
        [int]$env:VISALY_PORT -lt 1024 -or [int]$env:VISALY_PORT -gt 65535) {
        Stop-Install "VISALY_PORT must be a number between 1024 and 65535 (got: $env:VISALY_PORT)."
    }
    $port = [int]$env:VISALY_PORT
}
$env:PYTHONPATH = Join-Path $root 'src'
& $venvPython -m ja.desktop_launch --refresh-server | Out-Host
$refreshed = ($LASTEXITCODE -eq 0)
$running = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
$partial = -not $shortcutOk
if ($NoStart -or $env:CI) {
    Write-Host 'Visaly is installed. Double-click Visaly on your desktop to start it in its own window.' -ForegroundColor Green
} elseif ($running -and $refreshed) {
    Write-Host "Visaly is installed. Visaly is running at http://127.0.0.1:$port on this update." -ForegroundColor Green
} elseif ($running) {
    $partial = $true
    Write-Host "Visaly is installed, but the old Visaly still running could not be restarted for you. Close the Visaly window, then double-click Visaly on your desktop." -ForegroundColor Yellow
} else {
    # Proof, not a claim: the official launcher starts the server,
    # proves it answers, opens the window once, and exits nonzero
    # when any of that fails.
    & $venvPython -m ja.desktop_launch | Out-Host
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Visaly is installed and open in its own window (not a browser tab); next time double-click Visaly on your desktop." -ForegroundColor Green
    } else {
        $partial = $true
        Write-Host "Visaly is installed, but it did not start. Double-click Visaly on your desktop, or run Fix and Start Visaly." -ForegroundColor Yellow
    }
}
if ($partial) { exit 1 }
