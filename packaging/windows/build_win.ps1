$ErrorActionPreference = "Stop"
$env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1"

Write-Host "[1/3] Generating icons..."
uv run python packaging/generate_icons.py

Write-Host "[2/3] Building with PyInstaller..."
uv run pyinstaller --noconfirm --clean packaging/olligi.spec

Write-Host "[3/3] Building installer with Inno Setup..."
$iscc = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
if (-not $iscc) {
    $cand = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if (Test-Path $cand) { $iscc = $cand }
}
if (-not $iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found."
}
& $iscc "packaging\windows\olligi.iss"
Get-Item "dist\Olligi-Setup-win-x64.exe"
