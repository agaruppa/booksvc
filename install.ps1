# Books Online — установка на Windows.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Port 8095 -Dir "$env:LOCALAPPDATA\booksvc" -NoService
#
# Что делает: клонирует код с GitHub, создаёт venv, ставит зависимости,
# заводит ~\.booksvc\config.toml, инициализирует индекс, проверяет себя
# и регистрирует автозапуск при входе в систему (Task Scheduler).

param(
    [int]$Port = 8095,
    [string]$Dir = "",
    [string]$Repo = "https://github.com/agaruppa/booksvc",
    [string]$Branch = "main",
    [switch]$NoService
)

$ErrorActionPreference = "Stop"

function Say($m) { Write-Host "  $m" }
function Die($m) { Write-Host "  ошибка: $m" -ForegroundColor Red; exit 1 }

$Os = [System.Environment]::OSVersion.VersionString
Say "платформа: Windows $Os"

# --- python 3.11+ -----------------------------------------------------------
$Py = $null
foreach ($cand in @("py -3.13", "py -3.12", "py -3.11", "py -3", "python")) {
    $parts = $cand.Split(" ")
    $exe = $parts[0]
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $argline = if ($parts.Length -gt 1) { $parts[1..($parts.Length - 1)] } else { @() }
    $code = @'
import sys
v = sys.version_info
print("%d.%d.%d" % (v.major, v.minor, v.micro))
sys.exit(0 if v >= (3, 11) else 1)
'@
    $tmp = [System.IO.Path]::GetTempFileName() + ".py"
    Set-Content -Path $tmp -Value $code -Encoding UTF8
    try {
        $out = & $exe @argline $tmp 2>$null
        if ($LASTEXITCODE -eq 0) { $PyExe = $exe; $PyArgs = $argline; $PyVer = $out; break }
    } catch { }
    finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}
if (-not $PyExe) { Die "нужен Python 3.11 или новее: https://www.python.org/downloads/windows/" }
Say "python: $PyVer"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Die "нужен git: https://git-scm.com/download/win (или скачайте репозиторий zip-архивом и запустите с -Dir <папка>)"
}

if (-not $Dir) { $Dir = Join-Path $env:LOCALAPPDATA "booksvc" }
$App = Join-Path $Dir "app"
Say "каталог: $Dir"

# --- код --------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
if (Test-Path (Join-Path $App ".git")) {
    Say "обновляю код"
    git -C $App fetch --depth 1 origin $Branch
    if ($LASTEXITCODE -ne 0) { Die "git fetch не удался" }
    git -C $App reset --hard "origin/$Branch"
    if ($LASTEXITCODE -ne 0) { Die "git reset не удался" }
} else {
    Say "клонирую $Repo"
    git clone --depth 1 --branch $Branch $Repo $App
    if ($LASTEXITCODE -ne 0) { Die "git clone не удался" }
}

# --- venv -------------------------------------------------------------------
$Venv = Join-Path $Dir "venv"
$VenvPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Say "создаю venv"
    & $PyExe @PyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Die "venv не создался" }
}

Say "ставлю зависимости"
& $VenvPy -m pip install --quiet --upgrade pip
& $VenvPy -m pip install --quiet -e $App
if ($LASTEXITCODE -ne 0) { Die "pip install не удался" }

# --- конфиг -----------------------------------------------------------------
$StateDir = Join-Path $env:USERPROFILE ".booksvc"
$Config = Join-Path $StateDir "config.toml"
if (-not (Test-Path $Config)) {
    Say "создаю конфиг $Config"
    New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
    $Example = Get-Content (Join-Path $App "config.example.toml") -Raw -Encoding UTF8
    # в TOML пути с обратными слэшами пришлось бы экранировать — пишем прямые, Python их понимает
    $HomeFwd = $env:USERPROFILE.Replace("\", "/")
    $Example = $Example.Replace("~/.booksvc", "$HomeFwd/.booksvc")
    $Example = $Example -replace '(?m)^port = \d+', "port = $Port"
    Set-Content -Path $Config -Value $Example -Encoding UTF8
} else {
    Say "конфиг уже есть: $Config"
}

# --- инициализация и самопроверка -------------------------------------------
Say "инициализация состояния"
& $VenvPy -m booksvc.cli -c $Config init
if ($LASTEXITCODE -ne 0) { Die "init не удался" }

& $VenvPy -m booksvc.cli -c $Config doctor
if ($LASTEXITCODE -ne 0) { Die "самопроверка нашла неисправности; исправьте и запустите установку снова" }

if ($NoService) {
    Say "готово. Запуск вручную:"
    Write-Host "  `"$VenvPy`" -m booksvc.cli -c `"$Config`" serve"
    exit 0
}

# --- автозапуск при входе (Task Scheduler) ----------------------------------
$Pythonw = Join-Path $Venv "Scripts\pythonw.exe"
if (-not (Test-Path $Pythonw)) { $Pythonw = $VenvPy }
$TaskName = "booksvc"
$Action = "`"$Pythonw`" -m booksvc.cli -c `"$Config`" serve"
Say "регистрирую автозапуск: задача $TaskName"
schtasks /Create /TN $TaskName /TR $Action /SC ONLOGON /RL LIMITED /F | Out-Null
if ($LASTEXITCODE -ne 0) { Die "schtasks не смог создать задачу (можно поставить вручную или запускать с -NoService)" }
schtasks /Run /TN $TaskName | Out-Null

Start-Sleep -Seconds 3
Say "готово. Сервис слушает http://127.0.0.1:$Port/"
Write-Host ""
Write-Host "  остановить:  schtasks /End /TN $TaskName"
Write-Host "  запустить:   schtasks /Run /TN $TaskName"
Write-Host "  удалить:     schtasks /Delete /TN $TaskName /F"
