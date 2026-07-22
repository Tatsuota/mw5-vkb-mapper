# ============================================================
#  MW5 VKB Mapper - Installer
#  Copies the prebuilt standalone exe into a per-user install
#  directory (no admin rights needed) and creates Desktop +
#  Start Menu shortcuts. No Python required on the target
#  machine -- this installs the compiled app, not the source.
# ============================================================

$root     = Split-Path $PSScriptRoot -Parent
$exeSrc   = Join-Path $root 'MW5-VKB-Mapper.exe'
$icoSrc   = Join-Path $root 'mw5_vkb_mapper\assets\icon.ico'
$installDir = Join-Path $env:LOCALAPPDATA 'Programs\MW5 VKB Mapper'
$exeDst   = Join-Path $installDir 'MW5-VKB-Mapper.exe'
$icoDst   = Join-Path $installDir 'icon.ico'

if (-not (Test-Path $exeSrc)) {
    Write-Host ""
    Write-Host "  MW5-VKB-Mapper.exe was not found." -ForegroundColor Red
    if ((Test-Path (Join-Path $root '.venv\Scripts\python.exe'))) {
        Write-Host "  Build it first, then run this installer again:" -ForegroundColor Yellow
        Write-Host "    .venv\Scripts\python.exe scripts\build.py"
        Write-Host "  (or double-click scripts\build_exe.bat)"
    } else {
        Write-Host "  Run scripts\build_exe.bat first (needs the .venv set up via scripts\run.bat)," -ForegroundColor Yellow
        Write-Host "  then run this installer again."
    }
    Write-Host ""
    return
}

# --- Copy the compiled app into the per-user install directory ---
New-Item -ItemType Directory -Force -Path $installDir | Out-Null
Copy-Item -Path $exeSrc -Destination $exeDst -Force
if (Test-Path $icoSrc) { Copy-Item -Path $icoSrc -Destination $icoDst -Force }

# --- Write the uninstaller into the install directory ---
$uninstallPath = Join-Path $installDir 'uninstall.ps1'
$uninstallScript = @"
# Uninstalls MW5 VKB Mapper: removes the install directory and its shortcuts.
`$installDir = '$installDir'
`$shell = New-Object -ComObject WScript.Shell
`$desktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop'))  'MW5 VKB Mapper.lnk'
`$startLnk   = Join-Path ([Environment]::GetFolderPath('Programs')) 'MW5 VKB Mapper.lnk'
`$uninstallLnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'Uninstall MW5 VKB Mapper.lnk'
Remove-Item -Force -ErrorAction SilentlyContinue `$desktopLnk
Remove-Item -Force -ErrorAction SilentlyContinue `$startLnk
Remove-Item -Force -ErrorAction SilentlyContinue `$uninstallLnk
Write-Host "MW5 VKB Mapper shortcuts removed." -ForegroundColor Green
# Remove the install directory last (this script itself lives inside it);
# schedule via cmd so the running PowerShell process can exit first.
`$cmd = "timeout /t 1 /nobreak >nul & rmdir /s /q `"`$installDir`""
Start-Process -WindowStyle Hidden cmd.exe -ArgumentList '/c', `$cmd
Write-Host "MW5 VKB Mapper uninstalled." -ForegroundColor Green
"@
Set-Content -Path $uninstallPath -Value $uninstallScript -Encoding UTF8

$uninstallBat = Join-Path $installDir 'Uninstall.bat'
Set-Content -Path $uninstallBat -Encoding ASCII -Value @"
@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1"
pause
"@

# --- Create the shortcuts ---
$shell = New-Object -ComObject WScript.Shell

function New-AppShortcut($path) {
    $s = $shell.CreateShortcut($path)
    $s.TargetPath       = $exeDst
    $s.WorkingDirectory = $installDir
    if (Test-Path $icoDst) { $s.IconLocation = $icoDst }
    $s.Description      = 'MechWarrior 5 VKB HOSAS keybind mapper'
    $s.WindowStyle      = 1
    $s.Save()
}

$desktopLnk   = Join-Path ([Environment]::GetFolderPath('Desktop'))  'MW5 VKB Mapper.lnk'
$startLnk     = Join-Path ([Environment]::GetFolderPath('Programs')) 'MW5 VKB Mapper.lnk'
$uninstallLnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'Uninstall MW5 VKB Mapper.lnk'
New-AppShortcut $desktopLnk
New-AppShortcut $startLnk

$u = $shell.CreateShortcut($uninstallLnk)
$u.TargetPath       = 'powershell.exe'
$u.Arguments        = "-NoProfile -ExecutionPolicy Bypass -File `"$uninstallPath`""
$u.WorkingDirectory = $installDir
if (Test-Path $icoDst) { $u.IconLocation = $icoDst }
$u.Description      = 'Uninstall MW5 VKB Mapper'
$u.WindowStyle      = 1
$u.Save()

Write-Host ""
Write-Host "  MW5 VKB Mapper installed!" -ForegroundColor Green
Write-Host "  Installed app       : $exeDst"
Write-Host "  Desktop shortcut     : $desktopLnk"
Write-Host "  Start Menu shortcut  : $startLnk"
Write-Host "  Uninstall shortcut   : $uninstallLnk"
Write-Host ""
Write-Host "  No Python needed -- this is the standalone compiled app." -ForegroundColor Cyan
Write-Host "  To pin it to your taskbar: open it, then right-click its taskbar icon > Pin to taskbar."
Write-Host "  To remove it later: use the 'Uninstall MW5 VKB Mapper' Start Menu entry."
Write-Host ""
