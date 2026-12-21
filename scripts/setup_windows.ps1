# Windows x64 development setup. Run from a normal PowerShell session.
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Run this script in 64-bit PowerShell on Windows x64.'
}
$root = Split-Path -Parent $PSScriptRoot
$winget = (Get-Command winget.exe -CommandType Application -ErrorAction Stop).Source

function Update-TrackerPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user;$env:USERPROFILE\.cargo\bin;$env:Path"
}

function Invoke-TrackerTool {
    param([string]$File, [string[]]$Arguments)
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$File failed with exit code $LASTEXITCODE." }
}

function Install-TrackerPackage {
    param([string]$Id, [string]$Options)
    Write-Host "Installing $Id"
    $optionsList = @('install','--id',$Id,'--exact','--source','winget','--silent')
    if ($Options) { $optionsList += @('--override',$Options) }
    & $winget @optionsList
    if ($LASTEXITCODE -ne 0) {
        throw "WinGet could not install $Id (exit $LASTEXITCODE). Check the installer output and rerun setup."
    }
    Update-TrackerPath
}

function Find-TrackerPython {
    foreach ($key in @('HKCU:\Software\Python\PythonCore\3.13\InstallPath','HKLM:\Software\Python\PythonCore\3.13\InstallPath')) {
        if (Test-Path $key) {
            $candidate = Join-Path ((Get-Item $key).GetValue('')) 'python.exe'
            if (Test-Path $candidate) { return $candidate }
        }
    }
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        try { $candidate = & py.exe -3.13 -c 'import sys; print(sys.executable)' 2>$null } catch { return }
        if ($LASTEXITCODE -eq 0 -and $candidate) { return $candidate }
    }
}

function Find-TrackerMSVC {
    $vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (Test-Path $vswhere) {
        & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    }
}

function Test-TrackerSDK {
    $kits = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' -ErrorAction SilentlyContinue
    if (!$kits.KitsRoot10) { return $false }
    $libs = Join-Path $kits.KitsRoot10 'Lib\*\um\x64\kernel32.lib'
    return (Test-Path $libs)
}

function Test-TrackerNode {
    if (!(Get-Command node.exe -ErrorAction SilentlyContinue) -or !(Get-Command npm.cmd -ErrorAction SilentlyContinue)) { return $false }
    $version = [version]((& node.exe --version).TrimStart('v'))
    return $version -ge [version]'22.12.0'
}

Push-Location -LiteralPath $root
try {
    Update-TrackerPath
    if (!(Get-Command git.exe -ErrorAction SilentlyContinue)) { Install-TrackerPackage 'Git.Git' }
    $python = Find-TrackerPython
    if (!$python) {
        Install-TrackerPackage 'Python.Python.3.13'
        $python = Find-TrackerPython
    }
    if (!$python) { throw 'Could not locate Python 3.13. Reopen PowerShell and rerun setup.' }
    if (!(Test-TrackerNode)) { Install-TrackerPackage 'OpenJS.NodeJS.22' }
    if (!(Test-TrackerNode)) { throw 'Node.js 22.12+ and npm must be on PATH. Check for an older Node.js installation.' }

    $edgeKeys = @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\*','HKCU:\Software\Microsoft\EdgeUpdate\Clients\*')
    $webview = Get-ItemProperty -Path $edgeKeys -ErrorAction SilentlyContinue |
        Where-Object { $_.name -like '*WebView2*' -and $_.pv -and $_.pv -ne '0.0.0.0' }
    if (!$webview) { Install-TrackerPackage 'Microsoft.EdgeWebView2Runtime' }

    if (!(Find-TrackerMSVC) -or !(Test-TrackerSDK)) {
        $installer = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer'
        $locator = Join-Path $installer 'vswhere.exe'
        $existing = $null
        if (Test-Path $locator) {
            $existing = & $locator -latest -products Microsoft.VisualStudio.Product.BuildTools -version '[17.0,18.0)' -property installationPath
        }
        $workload = '--passive --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended'
        if ($existing) {
            $setup = Join-Path $installer 'setup.exe'
            $params = 'modify --installPath "' + $existing + '" ' + $workload
            $result = Start-Process -FilePath $setup -ArgumentList $params -Verb RunAs -Wait -PassThru
            if ($result.ExitCode -eq 3010) { throw 'Restart Windows and run setup again.' }
            if ($result.ExitCode -ne 0) { throw "Visual Studio setup failed with exit code $($result.ExitCode)." }
        } else {
            Install-TrackerPackage 'Microsoft.VisualStudio.2022.BuildTools' ("--wait " + $workload)
        }
    }
    if (!(Find-TrackerMSVC) -or !(Test-TrackerSDK)) { throw 'In Visual Studio Installer, add Desktop development with C++ and the Windows SDK. Rerun setup after installation.' }
    if (!(Get-Command rustup.exe -ErrorAction SilentlyContinue)) { Install-TrackerPackage 'Rustlang.Rustup' }
    $toolchain = 'stable-x86_64-pc-windows-msvc'
    Invoke-TrackerTool 'rustup.exe' @('toolchain','install',$toolchain,'--profile','minimal')
    $env:RUSTUP_TOOLCHAIN = $toolchain

    $venv = Join-Path $root '.venv\Scripts\python.exe'
    if (!(Test-Path $venv)) { Invoke-TrackerTool $python @('-m','venv','.venv') }
    Invoke-TrackerTool $venv @('-c','import sys; assert sys.version_info[:2] == (3,13) and sys.maxsize > 2**32')
    Invoke-TrackerTool $venv @('-m','pip','install','Pillow==12.2.0')
    Invoke-TrackerTool 'npm.cmd' @('--prefix','frontend','install','--include=dev','--no-audit','--no-fund')
    Invoke-TrackerTool $venv @('scripts/prepare_desktop_engines.py')
    Invoke-TrackerTool 'cargo.exe' @('fetch','--manifest-path','frontend/src-tauri/Cargo.toml')
    Write-Host 'Setup complete. Open a new PowerShell window at the repository root and run .\.venv\Scripts\python.exe scripts\desktop_dev.py'
} finally {
    Pop-Location
}
