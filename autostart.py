#!/usr/bin/env python3
"""登录自启：`autostart.py` 作为登录入口启动服务；`autostart.py install` 注册自启任务。"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import start as launcher

ROOT = Path(__file__).resolve().parent
AUDIO_TASK = "Audio2Text"
FRP_TASK = "Audio2Text-FRP"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def install_windows() -> int:
    python = launcher.venv_python()
    pythonw = python.with_name("pythonw.exe") if python is not None else None
    if pythonw is None or not pythonw.is_file():
        print("找不到虚拟环境中的 pythonw.exe，请先创建 .venv", file=sys.stderr)
        return 1

    script = f"""$ErrorActionPreference = 'Stop'
$root = {_ps_quote(str(ROOT))}
$taskUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$pythonw = {_ps_quote(str(pythonw))}
$audioTask = {_ps_quote(AUDIO_TASK)}
$frpTask = {_ps_quote(FRP_TASK)}
$audioAction = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + (Join-Path $root 'autostart.py') + '"') -WorkingDirectory $root
$frpAction = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + (Join-Path $root 'frp_launcher.py') + '"') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $taskUser
$settings = New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $audioTask -Action $audioAction -Trigger $trigger -Settings $settings -User $taskUser -RunLevel Limited -Force | Out-Null
Register-ScheduledTask -TaskName $frpTask -Action $frpAction -Trigger $trigger -Settings $settings -User $taskUser -RunLevel Limited -Force | Out-Null
foreach ($name in $audioTask, $frpTask) {{
    Get-ScheduledTask -TaskName $name | Select-Object TaskName, State
}}
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        return result.returncode
    # 只注册任务，不重启当前实例，避免与正在运行的服务/FRP 客户端重复。
    print(f"已注册登录自启任务：{AUDIO_TASK}、{FRP_TASK}（当前实例未重启；下次登录生效）")
    return 0


def install() -> int:
    if os.name != "nt":
        print("当前平台不支持 install 子命令（仅 Windows 计划任务自启）", file=sys.stderr)
        return 1
    return install_windows()


def start_service() -> int:
    try:
        credentials = json.loads(launcher.CRED_FILE.read_text(encoding="utf-8-sig"))
        username = str(credentials["username"])
        password = str(credentials["password"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"无法读取自启凭据：{exc}", file=sys.stderr)
        return 1

    args = argparse.Namespace(
        action="start",
        username=username,
        password=password,
        host_address=None,
        port=None,
        backend=None,
        model=None,
        device=None,
        compute_type=None,
        no_input=True,
    )
    return launcher.start(args)


def main() -> int:
    parser = argparse.ArgumentParser(description="登录自启入口")
    parser.add_argument("action", nargs="?", default="start", choices=("start", "install"),
                        help="start（默认，登录时启动服务）或 install（注册自启任务）")
    args = parser.parse_args()
    if args.action == "install":
        return install()
    return start_service()


if __name__ == "__main__":
    launcher.reexec_in_venv()
    sys.exit(main())
