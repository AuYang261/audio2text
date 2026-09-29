$ErrorActionPreference = 'Stop'
$root = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$taskUser = "$env:USERDOMAIN\$env:USERNAME"

$audioTask = 'Audio2Text'
$frpTask = 'Audio2Text-FRP'

$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
$autostart = Join-Path $root 'autostart.py'
$frpc = Join-Path $root 'frpc.exe'
$frpcConfig = Join-Path $root 'frpc_audio2text.toml'

$audioAction = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + $autostart + '"') -WorkingDirectory $root
$frpAction = New-ScheduledTaskAction -Execute $frpc -Argument ('-c "' + $frpcConfig + '"') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $taskUser
$settings = New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $audioTask -Action $audioAction -Trigger $trigger -Settings $settings -User $taskUser -RunLevel Limited -Force | Out-Null
Register-ScheduledTask -TaskName $frpTask -Action $frpAction -Trigger $trigger -Settings $settings -User $taskUser -RunLevel Limited -Force | Out-Null

# 不在安装时立即启动，避免与当前已经运行的服务/FRP 客户端重复。
# 两个任务会在下次登录时自动启动；当前实例保持不动。
Write-Host "已注册开机登录自启任务：$audioTask、$frpTask（当前实例未重启）"
foreach ($taskName in $audioTask, $frpTask) {
    Get-ScheduledTaskInfo -TaskName $taskName |
        Select-Object @{Name='TaskName'; Expression={$taskName}}, LastTaskResult, NextRunTime, LastRunTime
}
