$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Desktop = [Environment]::GetFolderPath('Desktop')
$ShortcutPath = Join-Path $Desktop 'Загрузчик видео.lnk'
$IconPath = Join-Path $RootDir 'assets\app.ico'

$ExeCandidate = Join-Path $RootDir 'VideoDownloader.exe'
$DistExeCandidate = Join-Path $RootDir 'dist\VideoDownloader\VideoDownloader.exe'
$VenvPythonW = Join-Path $RootDir '.venv\Scripts\pythonw.exe'
$AppScript = Join-Path $RootDir 'app.py'

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)

if (Test-Path $ExeCandidate) {
    $Shortcut.TargetPath = $ExeCandidate
    $Shortcut.Arguments = ''
    $Shortcut.WorkingDirectory = $RootDir
    if (Test-Path $IconPath) {
        $Shortcut.IconLocation = "$IconPath,0"
    } else {
        $Shortcut.IconLocation = "$ExeCandidate,0"
    }
} elseif (Test-Path $DistExeCandidate) {
    $Shortcut.TargetPath = $DistExeCandidate
    $Shortcut.Arguments = ''
    $Shortcut.WorkingDirectory = Split-Path -Parent $DistExeCandidate
    $Shortcut.IconLocation = "$DistExeCandidate,0"
} elseif (Test-Path $VenvPythonW) {
    $Shortcut.TargetPath = $VenvPythonW
    $Shortcut.Arguments = "`"$AppScript`""
    $Shortcut.WorkingDirectory = $RootDir
    if (Test-Path $IconPath) {
        $Shortcut.IconLocation = "$IconPath,0"
    }
} else {
    throw "Не найден ни VideoDownloader.exe, ни .venv\Scripts\pythonw.exe. Сначала соберите приложение или установите зависимости."
}

$Shortcut.Description = 'Загрузчик видео (Instagram, YouTube, TikTok и др.)'
$Shortcut.Save()

Write-Output "Ярлык создан: $ShortcutPath"
