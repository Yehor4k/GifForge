param([switch]$Installer)
$ErrorActionPreference = "Stop"
function Check { if ($LASTEXITCODE) { throw "Step failed, see the messages above" } }
Set-Location $PSScriptRoot
foreach ($t in "ffmpeg.exe", "ffprobe.exe") {
    if (-not (Test-Path "bin\$t")) { throw "Put $t into the bin folder first" }
}
py -m venv .venv; Check
.\.venv\Scripts\python -m pip install -r requirements.txt pyinstaller; Check
$common = "--noconfirm", "--clean", "--windowed", "--name", "GifForge", "--icon", "app.ico", "--add-data", "app.ico;."
if ($Installer) {
    .\.venv\Scripts\python -m PyInstaller @common --onedir gifforge.py; Check
    Copy-Item bin dist\GifForge -Recurse -Force
    $iscc = Get-ChildItem "C:\Program Files*\Inno Setup*\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup*\ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup is not installed" }
    & $iscc.FullName /DAppVer=1.0.0 installer.iss; Check
    Write-Host "Done: Output\GifForge-Setup.exe"
} else {
    .\.venv\Scripts\python -m PyInstaller @common --onefile --add-binary "bin\*.exe;bin" gifforge.py; Check
    Write-Host "Done: dist\GifForge.exe"
}
