<#
.SYNOPSIS
    Деплой сервиса Cloud VM Demo на удалённую Ubuntu ВМ по SSH.

.EXAMPLE
    .\deploy\deploy.ps1 -ServerIP "51.250.10.20"

.EXAMPLE
    .\deploy\deploy.ps1 -ServerIP "51.250.10.20" -User "yc-user" -CloudProvider "Yandex Cloud"
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, HelpMessage = "Публичный IPv4-адрес ВМ")]
    [ValidatePattern('^[a-zA-Z0-9.\-]+$')]
    [string]$ServerIP,

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-zA-Z0-9._\-]+$')]
    [string]$User = "yc-user",

    [Parameter(Mandatory = $false)]
    [string]$KeyPath = "",

    [Parameter(Mandatory = $false)]
    [string]$CloudProvider = "Yandex Cloud"
)

$ErrorActionPreference = "Stop"

# 1. Поиск SSH-ключа
if ([string]::IsNullOrWhiteSpace($KeyPath)) {
    $candidates = @(
        (Join-Path $HOME ".ssh\id_ed25519"),
        (Join-Path $HOME ".ssh\id_rsa")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            $KeyPath = $candidate
            break
        }
    }
}

if ([string]::IsNullOrWhiteSpace($KeyPath) -or -not (Test-Path -LiteralPath $KeyPath)) {
    Write-Error "Не найден приватный SSH-ключ. Укажите путь явно через параметр -KeyPath (например: -KeyPath `"$HOME\.ssh\id_ed25519`")."
    exit 1
}

# 2. Проверка наличия локальных утилит
foreach ($tool in @("ssh", "scp", "tar")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Error "Не найдена утилита '$tool'. Убедитесь, что OpenSSH Client и tar доступны в Windows."
        exit 1
    }
}

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ArchivePath = Join-Path $env:TEMP ("cloud-demo-deploy-" + [guid]::NewGuid().ToString("N") + ".tar.gz")
$SshOpts = @(
    "-4",
    "-i", $KeyPath,
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "ConnectTimeout=30",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=6"
)
$RemoteTarget = "${User}@${ServerIP}"
$SafeProvider = $CloudProvider.Replace("'", "")

function Invoke-WithRetry {
    param(
        [scriptblock]$Action,
        [string]$StepName,
        [int]$MaxAttempts = 3,
        [int]$DelaySeconds = 4
    )
    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        & $Action
        if ($LASTEXITCODE -eq 0) {
            return
        }
        if ($attempt -lt $MaxAttempts) {
            Write-Warning "${StepName}: попытка $attempt из $MaxAttempts не удалась (код $LASTEXITCODE). Повтор через ${DelaySeconds}с..."
            Start-Sleep -Seconds $DelaySeconds
        } else {
            throw "${StepName}: не удалось выполнить после $MaxAttempts попыток (exit code $LASTEXITCODE)."
        }
    }
}

Write-Host ""
Write-Host "=== Деплой Cloud VM Demo на ${RemoteTarget} (${CloudProvider}) ===" -ForegroundColor Cyan
Write-Host "Используется SSH-ключ: $KeyPath" -ForegroundColor DarkGray

try {
    # 3. Упаковка файлов проекта в архив (исключает проблемы с кириллицей и пробелами в пути)
    Write-Host "[1/4] Упаковка файлов проекта..." -ForegroundColor Yellow
    Push-Location -LiteralPath $ProjectRoot
    try {
        & tar --exclude="__pycache__" --exclude="*.pyc" -czf $ArchivePath app deploy
        if ($LASTEXITCODE -ne 0) {
            throw "Не удалось создать архив проекта (tar exit code $LASTEXITCODE)."
        }
    } finally {
        Pop-Location
    }

    # 4. Загрузка архива на ВМ
    Write-Host "[2/4] Загрузка архива на виртуальную машину..." -ForegroundColor Yellow
    Invoke-WithRetry -StepName "Загрузка архива по SCP" -Action {
        & scp @SshOpts $ArchivePath "${RemoteTarget}:/tmp/cloud-demo-deploy.tar.gz"
    }

    # 5. Распаковка и запуск install.sh на ВМ (Base64 защищает от проблем экранирования в Windows)
    Write-Host "[3/4] Установка и запуск сервиса на ВМ (может занять 30-60 секунд)..." -ForegroundColor Yellow
    $RemoteScript = @"
set -euo pipefail
rm -rf /tmp/cloud-demo-src
mkdir -p /tmp/cloud-demo-src
tar -xzf /tmp/cloud-demo-deploy.tar.gz -C /tmp/cloud-demo-src
sed -i 's/\r$//' /tmp/cloud-demo-src/deploy/install.sh /tmp/cloud-demo-src/deploy/nginx.conf /tmp/cloud-demo-src/deploy/cloud-demo.service
sudo CLOUD_PROVIDER='$SafeProvider' bash /tmp/cloud-demo-src/deploy/install.sh
rm -rf /tmp/cloud-demo-src /tmp/cloud-demo-deploy.tar.gz
"@
    $RemoteScriptLf = $RemoteScript -replace "`r`n", "`n"
    $EncodedCmd = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($RemoteScriptLf))

    Invoke-WithRetry -StepName "Установка сервиса по SSH" -Action {
        & ssh @SshOpts $RemoteTarget "echo $EncodedCmd | base64 -d | bash"
    }

    # 6. Внешняя проверка доступности по HTTP (порт 80)
    Write-Host "[4/4] Проверка доступности http://${ServerIP}/api/health ..." -ForegroundColor Yellow
    $Url = "http://${ServerIP}"
    try {
        $Health = Invoke-RestMethod -Uri "${Url}/api/health" -TimeoutSec 10
        Write-Host ""
        Write-Host "Деплой завершён успешно." -ForegroundColor Green
        Write-Host "URL:          $Url" -ForegroundColor Cyan
        Write-Host "Healthcheck:  ${Url}/api/health" -ForegroundColor Gray
        Write-Host "System info:  ${Url}/api/info" -ForegroundColor Gray
        Write-Host "Status:       $($Health.status) ($($Health.cloud_provider))" -ForegroundColor Gray
        Write-Host ""
    } catch {
        Write-Host ""
        Write-Warning "Сервис установлен, но внешний запрос к ${Url}/api/health не прошёл."
        Write-Host "Проверьте, что входящий TCP-порт 80 открыт в Security Group ВМ." -ForegroundColor Yellow
    }
} finally {
    if (Test-Path -LiteralPath $ArchivePath) {
        Remove-Item -LiteralPath $ArchivePath -Force -ErrorAction SilentlyContinue
    }
}
