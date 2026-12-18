$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$VenvPython = Join-Path $RootDir '.venv\Scripts\python.exe'
$VenvPip = Join-Path $RootDir '.venv\Scripts\pip.exe'
$PyInstallerExe = Join-Path $RootDir '.venv\Scripts\pyinstaller.exe'

if (-not (Test-Path $VenvPython)) {
    throw "Не найден .venv. Сначала создайте окружение и установите requirements.txt."
}

$ErrorActionPreference = 'Continue'
if (-not (Test-Path $PyInstallerExe)) {
    Write-Output "Устанавливаю PyInstaller в .venv..."
    & $VenvPip install pyinstaller
    if ($LASTEXITCODE -ne 0) {
        throw "Не удалось установить PyInstaller ($LASTEXITCODE)."
    }
}

if (-not (Test-Path (Join-Path $RootDir 'assets\app.ico'))) {
    & $VenvPython (Join-Path $RootDir 'icon_gen.py')
    if ($LASTEXITCODE -ne 0) { throw "Ошибка генерации иконки" }
}

Write-Output "Собираю VideoDownloader.exe..."
& $PyInstallerExe `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name VideoDownloader `
    --icon 'assets\app.ico' `
    --add-data 'assets\app.ico;assets' `
    --collect-all curl_cffi `
    --collect-submodules yt_dlp `
    --collect-data certifi `
    app.py

if ($LASTEXITCODE -ne 0) {
    throw "Сборка PyInstaller завершилась с ошибкой ($LASTEXITCODE)."
}
$ErrorActionPreference = 'Stop'

$ReleaseDir = Join-Path $RootDir 'release'
$StageDir = Join-Path $ReleaseDir 'VideoDownloader'
$ZipPath = Join-Path $ReleaseDir 'VideoDownloader-win64.zip'

if (Test-Path $StageDir) { Remove-Item $StageDir -Recurse -Force }
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }

New-Item -ItemType Directory -Force -Path (Join-Path $StageDir 'assets') | Out-Null
Copy-Item (Join-Path $RootDir 'dist\VideoDownloader.exe') $StageDir
Copy-Item (Join-Path $RootDir 'README.md') $StageDir
Copy-Item (Join-Path $RootDir 'create_shortcut.ps1') $StageDir
Copy-Item (Join-Path $RootDir 'assets\app.ico') (Join-Path $StageDir 'assets\app.ico')

Compress-Archive -Path "$StageDir\*" -DestinationPath $ZipPath -CompressionLevel Optimal

Write-Output "Готово:"
Write-Output "  EXE: $RootDir\dist\VideoDownloader.exe"
Write-Output "  ZIP: $ZipPath"
