# ClinicSafeAI: build and test the Windows installer on this computer.
#
# Started by scripts\local\windows\BUILD-WINDOWS-INSTALLER.cmd. It does what the Windows job of
# .github/workflows/installers.yml does, which cannot run while GitHub Actions is blocked:
# build the app and the installer, install it, test the installed app (its own window included),
# then run the lint, the tests, the accuracy release gate and every file type end to end.
#
# Synthetic data only: every test file comes from the repository's own generators.
# The vault self-tests use a temporary folder and an in-memory key store, so this computer's
# ClinicSafeAI records and key store entry are never touched.
# Progress: _local_build\logs\status.txt in the repository folder (one line per step) and one log file per step.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Here = $PSScriptRoot
$Repo = (Resolve-Path (Join-Path $Here "..\..\..")).Path
Set-Location $Repo
$Out = Join-Path $Repo "_local_build"          # git ignores this folder
$Logs = Join-Path $Out "logs"
$Release = Join-Path $Out "release"
New-Item -ItemType Directory -Force -Path $Logs, $Release | Out-Null
$Status = Join-Path $Logs "status.txt"
Set-Content -Path $Status -Value ("started " + (Get-Date -Format s)) -Encoding ascii
$Utf8 = New-Object System.Text.UTF8Encoding($false)
$TestHome = Join-Path $env:TEMP "csa-local-build"
$script:Step = 0
$script:Problems = @()
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"          # output only: files keep Windows' own default, as on a physician's computer
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$env:HF_HUB_DISABLE_TELEMETRY = "1"
Remove-Item Env:CI -ErrorAction SilentlyContinue

function Note([string]$Text) {
    Add-Content -Path $Status -Value ((Get-Date -Format "HH:mm:ss") + " | " + $Text) -Encoding ascii
    Write-Host ""
    Write-Host ("==== " + $Text) -ForegroundColor Cyan
}

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}

function Exec([string]$File, [string[]]$ArgList) {
    & $File @ArgList
    if ($LASTEXITCODE -ne 0) { throw ("'" + $File + " " + ($ArgList -join " ") + "' stopped with exit code " + $LASTEXITCODE) }
}

function Fresh([string]$Name) {
    $path = Join-Path $TestHome $Name
    if (Test-Path $path) { Remove-Item $path -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $path | Out-Null
    return $path
}

function Set-Env([hashtable]$Values) {
    foreach ($key in $Values.Keys) { Set-Item -Path ("Env:" + $key) -Value $Values[$key] }
}

function Clear-Env([string[]]$Names) {
    foreach ($name in $Names) { Remove-Item -Path ("Env:" + $name) -ErrorAction SilentlyContinue }
}

# One step: its output goes to the screen and to its own log file. A build step that fails stops
# the script; a check (-Check) that fails is recorded and the script goes on.
function Step([string]$Name, [scriptblock]$Body, [switch]$Check) {
    $script:Step++
    $id = "{0:D2} {1}" -f $script:Step, $Name
    $log = Join-Path $Logs (("{0:D2}-" -f $script:Step) + ($Name -replace "[^A-Za-z0-9]+", "-").Trim("-") + ".log")
    Note ($id + " | started")
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $writer = New-Object System.IO.StreamWriter($log, $false, $Utf8)
    $failed = $null
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Body *>&1 | ForEach-Object { $text = "$_"; Write-Host $text; $writer.WriteLine($text); $writer.Flush() }
    } catch {
        $failed = $_.Exception.Message
        $writer.WriteLine("FAILED: " + $failed)
    } finally {
        $ErrorActionPreference = $saved
        $writer.Close()
    }
    $secs = [int]$watch.Elapsed.TotalSeconds
    if ($failed) {
        Note ($id + " | FAILED after " + $secs + " s | " + $failed)
        if ($Check) { $script:Problems += $id; return }
        Note ("STOPPED: a build step failed. Log: " + $log)
        exit 1
    }
    Note ($id + " | ok | " + $secs + " s")
}

# ---------------------------------------------------------------- 1. build the installer

Step "prerequisites" {
    Refresh-Path
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "Git is not installed (https://git-scm.com/download/win)." }
    Exec "git" @("--version")
    $hasPy = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.12 -c "import sys; print('Python', sys.version)"
        $hasPy = ($LASTEXITCODE -eq 0)
    }
    if (-not $hasPy) {
        Write-Output "Installing Python 3.12 (winget Python.Python.3.12)"
        & winget install --id Python.Python.3.12 -e --scope user --silent --accept-source-agreements --accept-package-agreements
        Refresh-Path
        Exec "py" @("-3.12", "-c", "import sys; print('Python', sys.version)")
    }
    $nodeOk = $false
    if (Get-Command node -ErrorAction SilentlyContinue) {
        $parts = (& node --version).Trim().TrimStart("v").Split(".")
        $nodeOk = ([int]$parts[0] -gt 22) -or (([int]$parts[0] -eq 22) -and ([int]$parts[1] -ge 6))
        Write-Output ("Node " + ($parts -join "."))
    }
    if (-not $nodeOk) {
        Write-Output "Installing Node.js LTS (winget OpenJS.NodeJS.LTS): the screen needs Node 22.6 or later"
        & winget install --id OpenJS.NodeJS.LTS -e --silent --accept-source-agreements --accept-package-agreements
        Refresh-Path
        Exec "node" @("--version")
    }
}

Step "get the code from main" {
    $dirty = & git status --porcelain --untracked-files=no
    if ($dirty) {
        Write-Host "Local edits found: saving a copy in _local_build and setting them aside."
        & git diff | Out-File -Encoding utf8 ("_local_build\local-edits-set-aside-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".patch")
        Exec "git" @("stash", "push", "-m", "set aside by build_windows.ps1")
    }
    Exec "git" @("fetch", "origin", "+refs/heads/main:refs/remotes/origin/main")
    Exec "git" @("checkout", "-B", "main", "origin/main")
    Exec "git" @("log", "-1", "--oneline")
    $version = (Select-String -Path "deid\__init__.py" -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
    $script:Version = $version
}

Step "Python environment" {
    if (-not (Test-Path ".venv\Scripts\python.exe")) { Exec "py" @("-3.12", "-m", "venv", ".venv") }
    $script:Py = (Resolve-Path ".venv\Scripts\python.exe").Path
    Exec $script:Py @("-c", "import sys; assert sys.version_info[:2] == (3, 12), sys.version; print(sys.version)")
    Exec $script:Py @("-m", "pip", "install", "--disable-pip-version-check", "--require-hashes", "-r", "requirements.lock")
}

Step "text recognition (Tesseract 5)" {
    $roots = @((Join-Path $env:ProgramFiles "Tesseract-OCR"), (Join-Path $env:LOCALAPPDATA "Programs\Tesseract-OCR"))
    $found = $roots | Where-Object { Test-Path (Join-Path $_ "tesseract.exe") } | Select-Object -First 1
    if (-not $found) {
        Write-Output "Installing Tesseract 5 (winget UB-Mannheim.TesseractOCR). If Windows asks for permission, click Yes."
        & winget install --id UB-Mannheim.TesseractOCR -e --silent --accept-source-agreements --accept-package-agreements
        $found = $roots | Where-Object { Test-Path (Join-Path $_ "tesseract.exe") } | Select-Object -First 1
    }
    if (-not $found) { throw "Tesseract 5 is not installed. Install it from https://github.com/UB-Mannheim/tesseract/wiki, then run this again." }
    if (-not (Test-Path (Join-Path $found "tessdata\eng.traineddata"))) { throw "Tesseract has no English data (tessdata\eng.traineddata)." }
    $script:TessDir = $found
    & (Join-Path $found "tesseract.exe") --version
    Write-Output ("Tesseract: " + $found)
}

Step "Inno Setup 6" {
    $paths = @((Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"), (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
               (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"))
    $found = $paths | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $found) {
        Write-Output "Installing Inno Setup 6 (winget JRSoftware.InnoSetup). If Windows asks for permission, click Yes."
        & winget install --id JRSoftware.InnoSetup -e --silent --accept-source-agreements --accept-package-agreements
        $found = $paths | Where-Object { Test-Path $_ } | Select-Object -First 1
    }
    if (-not $found) { throw "Inno Setup 6 is not installed. Install it from https://jrsoftware.org/isdl.php, then run this again." }
    $script:Iscc = $found
    Write-Output ("Inno Setup: " + $found)
}

Step "review screen: install and build" {
    Push-Location "app\ui"
    try {
        Exec "npm.cmd" @("ci", "--no-audit", "--no-fund")
        Exec "npm.cmd" @("run", "build")
    } finally { Pop-Location }
}

Step "models (pinned, checked against MANIFEST.json)" {
    if (Test-Path "models\MANIFEST.json") { Write-Output "The models are already here." }
    else { Exec $script:Py @("scripts\fetch_models.py", "--out", "models") }
}

Step "build the app (PyInstaller, models, text recognition inside)" {
    Exec $script:Py @("scripts\build_launcher.py", "--models", "models", "--tesseract", $script:TessDir)
}
$env:DEID_BUILD_KEY = Get-Content "build\dev-switch.key" -ErrorAction SilentlyContinue   # the development switches, for the checks below (F-29)

Step "build the installer (Inno Setup)" {
    Exec $script:Py @("scripts\build_installer.py", "--iscc", $script:Iscc)
    Get-ChildItem "dist\installer" | ForEach-Object { "{0}  {1:N0} MB" -f $_.Name, ($_.Length / 1MB) }
    Get-ChildItem $Release -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
    Copy-Item "dist\installer\*" $Release -ErrorAction Stop
    Copy-Item "docs\install\INSTALL.md" $Release -ErrorAction Stop
    Copy-Item ("docs\release\v" + $script:Version + ".md") (Join-Path $Release "RELEASE-NOTES.md") -ErrorAction Stop
    $lines = Get-ChildItem $Release -Filter "ClinicSafeAI-*" | Sort-Object Name |
        ForEach-Object { (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower() + "  " + $_.Name }
    [IO.File]::WriteAllLines((Join-Path $Release "SHA256SUMS.txt"), [string[]]$lines, $Utf8)
    Get-Content (Join-Path $Release "SHA256SUMS.txt")
    $big = Get-ChildItem $Release | Where-Object { $_.Length -gt 2000000000 }
    if ($big) { throw ("over 2 GB, too large for one upload: " + (($big | ForEach-Object { $_.Name }) -join ", ")) }
}

Step "pack the one file to send: ClinicSafeAI-<version>-Windows.zip (installer and guide)" {
    $zip = Join-Path $Release ("ClinicSafeAI-" + $script:Version + "-Windows.zip")
    $stage = Join-Path $Out "zip-stage"
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    Copy-Item (Get-ChildItem "dist\installer\ClinicSafeAI-Setup-*.exe" | Select-Object -First 1).FullName $stage -ErrorAction Stop
    Copy-Item "docs\install\INSTALL.md" (Join-Path $stage "HOW-TO-INSTALL.txt") -ErrorAction Stop
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $false)
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
    "{0}  {1:N0} MB" -f (Split-Path $zip -Leaf), ((Get-Item $zip).Length / 1MB)
}

$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\ClinicSafeAI"
$script:App = (Resolve-Path "dist\ClinicSafeAI\ClinicSafeAI.exe").Path      # until it is installed

# Another app with the same name (for example a colleague's prototype) may already be installed in
# that folder or own the desktop icon "ClinicSafeAI". Ours is recognised by its Inno Setup AppId.
$Ours = Test-Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E0B9C1A-4F3D-4E8B-9A57-2C8D1F0B7A31}_is1"
$Other = @()
if ((Test-Path $InstallDir) -and -not $Ours) { $Other += $InstallDir }
$Icon = Join-Path ([Environment]::GetFolderPath("Desktop")) "ClinicSafeAI.lnk"
if (Test-Path $Icon) {
    $target = (New-Object -ComObject WScript.Shell).CreateShortcut($Icon).TargetPath
    if ($target -and -not $target.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase)) { $Other += ("desktop icon -> " + $target) }
}

if ($Other.Count -gt 0) {
    Note ("NOT INSTALLED here: another ClinicSafeAI is on this computer (" + ($Other -join "; ") + "). The tests below use the built app in dist\ClinicSafeAI instead.")
    $script:Problems += "install skipped: another ClinicSafeAI is installed"
} else {
Step "install it on this computer" {
    $setup = Get-ChildItem "dist\installer\ClinicSafeAI-Setup-*.exe" | Select-Object -First 1
    $run = Start-Process -FilePath $setup.FullName -Wait -PassThru -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
    if ($run.ExitCode -ne 0) { throw ("setup exit code " + $run.ExitCode) }
    $dir = $InstallDir
    $script:App = Join-Path $dir "ClinicSafeAI.exe"
    foreach ($need in @("ClinicSafeAI.exe", "models\MANIFEST.json", "tesseract\tesseract.exe", "tesseract\tessdata\eng.traineddata")) {
        if (-not (Test-Path (Join-Path $dir $need))) { throw ("not installed: " + $need) }
    }
    $menu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\ClinicSafeAI.lnk"
    if (-not (Test-Path $menu)) { throw "no Start-menu shortcut" }
    Write-Output ("Installed in " + $dir + ", with its own text recognition and the models.")
}
}
Note ("tests use: " + $script:App)

# ---------------------------------------------------------------- 2. test the installed app

Step "installed app: self-test with this computer's real checks (disk encryption, key store)" -Check {
    Exec $script:Py @(".github\scripts\run_built_app.py", "--home", (Fresh "home-real"), "--app", $script:App, "--", "--self-test", "--require-text-recognition")
}

$TestEnv = @{ CI = "true"; DEID_DEV_MEMORY_KEYSTORE = "1"; DEID_DEV_ALLOW_UNENCRYPTED_DISK = "1" }

Step "app window from source (WebView2), every window script logged" -Check {
    Exec $script:Py @("-X", "faulthandler", (Join-Path $Here "window_diag.py"))
    Get-Content (Join-Path $Logs "window-diag-report.txt") -ErrorAction SilentlyContinue
}

Step "installed app: vault, models, text recognition (temporary folder, in-memory key store)" -Check {
    Set-Env $TestEnv
    try { Exec $script:Py @(".github\scripts\run_built_app.py", "--home", (Fresh "home-vault"), "--app", $script:App, "--", "--self-test-vault", "--require-text-recognition") }
    finally { Clear-Env @($TestEnv.Keys) }
}

Step "installed app in its own window (WebView2): set-up, approve, download saved on disk" -Check {
    Set-Env $TestEnv
    try { Exec $script:Py @(".github\scripts\run_built_app.py", "--home", (Fresh "home-window"), "--app", $script:App, "--", "--self-test-window") }
    finally { Clear-Env @($TestEnv.Keys) }
}

# ---------------------------------------------------------------- 3. the checks of the build workflow

$Offline = @{ HF_HUB_OFFLINE = "1"; TRANSFORMERS_OFFLINE = "1"; OPENMED_OFFLINE = "1" }

Step "this computer: key store probe and disk encryption" -Check {
    Exec $script:Py @("-c", "from deid.vault.keys import KeyringKeyStore; s = KeyringKeyStore(); s.set('local-build-probe', 'synthetic'); assert s.get('local-build-probe') == 'synthetic'; s.delete('local-build-probe'); print('key store ok:', type(s).__name__)")
    Exec $script:Py @("-c", "import os; from pathlib import Path; from app.engine import disk; r = disk.check(Path(os.environ['LOCALAPPDATA'])); print('disk encryption where ClinicSafeAI keeps its records:', r.state)")
}

Step "lint" -Check { Exec $script:Py @("-m", "ruff", "check", ".") }

Step "Python tests (rules only)" -Check {
    Set-Env $Offline
    try { Exec $script:Py @("-m", "pytest", "-q", "-p", "no:cacheprovider") }
    finally { Clear-Env @($Offline.Keys) }
}

Step "review screen unit tests" -Check {
    Push-Location "app\ui"
    try { Exec "npm.cmd" @("test") } finally { Pop-Location }
}

Step "accuracy release gate (verified models, 1,380 synthetic identifiers)" -Check {
    Set-Env ($Offline + @{ DEID_DEV_UNVERIFIED_MODELS = "0"; DEID_MODELS_DIR = "models" })
    try { Exec $script:Py @("-m", "pytest", "-q", "-m", "models", "tests\test_release_gate.py", "-p", "no:cacheprovider") }
    finally { Clear-Env (@($Offline.Keys) + @("DEID_DEV_UNVERIFIED_MODELS", "DEID_MODELS_DIR")) }
}

$Pw = Join-Path $Out "playwright"

Step "browser test driver (Playwright 1.63.0, Chromium)" -Check {
    New-Item -ItemType Directory -Force -Path $Pw | Out-Null
    if (-not (Test-Path (Join-Path $Pw "node_modules\playwright"))) {
        Exec "npm.cmd" @("install", "--no-save", "--no-audit", "--no-fund", "--prefix", $Pw, "playwright@1.63.0")
    }
    Exec (Join-Path $Pw "node_modules\.bin\playwright.cmd") @("install", "chromium")
}

Step "every screen feature (from source, rules only)" -Check {
    Set-Env @{ NODE_PATH = (Join-Path $Pw "node_modules"); PYTHON = $script:Py; DEID_TESSERACT = (Join-Path $script:TessDir "tesseract.exe") }
    Push-Location "app\ui"
    try { Exec "node.exe" @("e2e\flow.mjs") } finally { Pop-Location; Clear-Env @("NODE_PATH", "PYTHON", "DEID_TESSERACT") }
}

Step "every file type through the installed app with the verified models" -Check {
    Set-Env @{ NODE_PATH = (Join-Path $Pw "node_modules"); PYTHON = $script:Py; E2E_APP = $script:App; E2E_MODELS = "1"; CI = "true" }
    Push-Location "app\ui"
    try { Exec "node.exe" @("e2e\formats.mjs") } finally { Pop-Location; Clear-Env @("NODE_PATH", "PYTHON", "E2E_APP", "E2E_MODELS", "CI") }
}

if ($script:Problems.Count -eq 0) {
    Note ("DONE: every check passed. Files to send: " + $Release)
} else {
    Note ("DONE WITH PROBLEMS in: " + ($script:Problems -join "; ") + ". Files: " + $Release)
}
