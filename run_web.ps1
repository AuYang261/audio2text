[CmdletBinding(DefaultParameterSetName = "Start")]
param(
    [Parameter(Mandatory = $true, ParameterSetName = "Stop")]
    [switch]$Stop,

    [Parameter(Mandatory = $true, ParameterSetName = "Start")]
    [string]$Username,

    [Parameter(Mandatory = $true, ParameterSetName = "Start")]
    [string]$Password,

    [Parameter(ParameterSetName = "Start")]
    [string]$HostAddress = "0.0.0.0",

    [Parameter(ParameterSetName = "Start")]
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,

    [Parameter(ParameterSetName = "Start")]
    [ValidateSet("auto", "mlx", "faster-whisper")]
    [string]$Backend = "auto",

    [Parameter(ParameterSetName = "Start")]
    [string]$Model = "large-v3",

    [Parameter(ParameterSetName = "Start")]
    [ValidateSet("auto", "cuda", "cpu")]
    [string]$Device = "auto",

    [Parameter(ParameterSetName = "Start")]
    [string]$ComputeType = "auto"
)

$ErrorActionPreference = "Stop"
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $projectDir "audio2text.pid"
$logFile = Join-Path $projectDir "audio2text.log"
$errorLogFile = Join-Path $projectDir "audio2text.error.log"
$configFile = Join-Path $projectDir "audio2text.local.json"
$serverScript = Join-Path $projectDir "local_server.py"

function Get-Audio2TextProcess([int]$ProcessId) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
    if ($null -eq $process -or $process.Name -ne "python.exe") {
        return $null
    }
    if ($process.CommandLine -notlike "*$projectDir\local_server.py serve*") {
        return $null
    }
    return $process
}

if ($Stop) {
    if (-not (Test-Path -LiteralPath $pidFile)) {
        Remove-Item -LiteralPath $configFile -Force -ErrorAction SilentlyContinue
        Write-Host "服务未运行。"
        exit 0
    }

    $serverProcessId = 0
    if (-not [int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$serverProcessId)) {
        Remove-Item -LiteralPath $pidFile, $configFile -Force -ErrorAction SilentlyContinue
        Write-Host "PID 文件无效，服务未运行。"
        exit 0
    }

    $serverProcess = Get-Audio2TextProcess $serverProcessId
    if ($null -eq $serverProcess) {
        Remove-Item -LiteralPath $pidFile, $configFile -Force -ErrorAction SilentlyContinue
        Write-Host "服务未运行。"
        exit 0
    }

    Stop-Process -Id $serverProcessId -Force
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if ($null -eq (Get-Process -Id $serverProcessId -ErrorAction SilentlyContinue)) {
            Remove-Item -LiteralPath $pidFile, $configFile -Force -ErrorAction SilentlyContinue
            Write-Host "服务已停止。"
            exit 0
        }
        Start-Sleep -Milliseconds 500
    }
    throw "服务未能在 10 秒内停止（PID: $serverProcessId）。"
}

$pythonCandidates = @(
    (Join-Path $projectDir ".venv\Scripts\python.exe"),
    (Join-Path $projectDir "env\Scripts\python.exe")
)
$python = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($null -eq $python) {
    throw "未找到 Windows Python 环境。请先在项目目录创建 .venv 或 env 并安装 requirements.txt。"
}

if (Test-Path -LiteralPath $pidFile) {
    $existingProcessId = 0
    if ([int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$existingProcessId)) {
        if ($null -ne (Get-Audio2TextProcess $existingProcessId)) {
            throw "服务已在运行（PID: $existingProcessId）。"
        }
    }
    Remove-Item -LiteralPath $pidFile -Force
}

& $python $serverScript write-config `
    --config $configFile `
    --username $Username `
    --password $Password `
    --host $HostAddress `
    --port $Port `
    --backend $Backend `
    --model $Model `
    --device $Device `
    --compute-type $ComputeType
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$wrapper = Start-Process `
    -FilePath $python `
    -ArgumentList @($serverScript, "serve", "--config", $configFile) `
    -WorkingDirectory $projectDir `
    -WindowStyle Hidden `
    -RedirectStandardOutput $logFile `
    -RedirectStandardError $errorLogFile `
    -PassThru

$serverProcessId = 0
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    if ($wrapper.HasExited) {
        break
    }
    $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -ne $listener) {
        try {
            $response = Invoke-WebRequest `
                -Uri "http://127.0.0.1:$Port/audio2text/login" `
                -UseBasicParsing `
                -TimeoutSec 2
            if ($response.StatusCode -eq 200) {
                $serverProcessId = $listener.OwningProcess
                break
            }
        }
        catch {
        }
    }
    Start-Sleep -Milliseconds 500
}

if ($serverProcessId -eq 0) {
    Stop-Process -Id $wrapper.Id -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $configFile -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $errorLogFile) {
        Get-Content -LiteralPath $errorLogFile
    }
    throw "服务启动失败。"
}

Set-Content -LiteralPath $pidFile -Value $serverProcessId -NoNewline
Write-Host "服务已在后台运行（PID: $serverProcessId）。"
Write-Host "监听地址：${HostAddress}:$Port"
Write-Host "本机访问：http://127.0.0.1:$Port/audio2text/"
Write-Host "设备参数：$Device；计算精度：$ComputeType"
Write-Host "日志文件：$logFile"
