# Локальний запуск Code Review Bot (Windows PowerShell)
# Використання:  .\run_local.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Find-Python {
    foreach ($candidate in @("python", "py -3")) {
        try {
            $cmd, $args = $candidate -split " ", 2
            & $cmd $args --version *> $null
            return $candidate
        } catch { }
    }
    throw "Python 3.11+ не знайдено. Встановіть Python і повторіть."
}

$python = Find-Python
Write-Host "Python: $python"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host ""
    Write-Host "Створено .env. Заповніть BOT_TOKEN, ADMIN_TELEGRAM_IDS і REVIEWER_INVITE_CODE," -ForegroundColor Yellow
    Write-Host "потім запустіть скрипт ще раз." -ForegroundColor Yellow
    exit 0
}

Write-Host "Перевірка конфігурації ..."
Invoke-Expression "$python -m app.main --check"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Виправте .env і повторіть запуск." -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "Запускаю бота (Ctrl+C — зупинити) ..." -ForegroundColor Green
Invoke-Expression "$python -m app.main"
